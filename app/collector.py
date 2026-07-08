"""
Article collector
-----------------
Reads feeds.json, fetches each RSS feed with feedparser, extracts full
article text via trafilatura (BeautifulSoup fallback), and stores new
articles in SQLite.

Can be run standalone:
    python -m app.collector
"""
import json
import time
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import feedparser
import requests
import trafilatura
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ── Constants ──────────────────────────────────────────────────────────────────

FEEDS_PATH      = Path(__file__).parent.parent / 'feeds.json'
MIN_CONTENT_LEN = 150    # characters — skip articles with less
MAX_CONTENT_WORDS = 2000 # words kept per article (avoids huge embeddings)
REQUEST_TIMEOUT = 12     # seconds per HTTP request
DELAY_BETWEEN   = 0.5    # seconds between article fetches (be polite)

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0 Safari/537.36'
    ),
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
}

# ── Feed loading ───────────────────────────────────────────────────────────────

def load_feeds():
    """Load publisher feed list from feeds.json."""
    with open(FEEDS_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)


# ── HTTP helpers ───────────────────────────────────────────────────────────────

def fetch_html(url):
    """Download a URL and return the HTML string, or None on failure."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 200:
            return resp.text
        logger.debug("HTTP %s for %s", resp.status_code, url)
    except Exception as e:
        logger.debug("fetch_html failed for %s: %s", url, e)
    return None


# ── Content extraction ─────────────────────────────────────────────────────────

def extract_content(url, rss_description=''):
    """
    Extract the main article text from a URL.
    Strategy:
      1. trafilatura on the downloaded HTML  (best quality)
      2. BeautifulSoup <p> extraction        (fallback)
      3. RSS description snippet             (last resort)
    Returns a clean text string, or None if nothing usable was found.
    """
    html = fetch_html(url)

    if html:
        # trafilatura: prefer recall, include tables, no comments
        text = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            no_fallback=False,
            favor_recall=True,
        )

        if not text or len(text) < MIN_CONTENT_LEN:
            # BeautifulSoup fallback
            try:
                soup = BeautifulSoup(html, 'lxml')
                paragraphs = soup.find_all('p')
                text = ' '.join(p.get_text(separator=' ') for p in paragraphs)
                text = ' '.join(text.split())  # normalise whitespace
            except Exception as e:
                logger.debug("BeautifulSoup fallback failed for %s: %s", url, e)
                text = None

    else:
        text = None

    # Last resort: RSS description
    if not text or len(text) < MIN_CONTENT_LEN:
        if rss_description and len(rss_description.strip()) >= MIN_CONTENT_LEN:
            return rss_description.strip()
        return None

    # Truncate to MAX_CONTENT_WORDS
    words = text.split()
    if len(words) > MAX_CONTENT_WORDS:
        text = ' '.join(words[:MAX_CONTENT_WORDS])

    return text.strip()


# ── Date parsing ───────────────────────────────────────────────────────────────

def parse_date(entry):
    """
    Return an ISO-8601 date string from a feedparser entry, or None.
    feedparser gives us 'published_parsed' as a time.struct_time in UTC.
    """
    t = entry.get('published_parsed') or entry.get('updated_parsed')
    if t:
        try:
            dt = datetime(*t[:6], tzinfo=timezone.utc)
            return dt.isoformat()
        except Exception:
            pass
    return None


# ── Per-feed fetcher ───────────────────────────────────────────────────────────

def fetch_feed(feed_config, conn):
    """
    Parse one RSS feed and store new articles.
    Returns (inserted, skipped, failed) counts.
    """
    from app.models import save_article

    name    = feed_config['name']
    country = feed_config['country']
    url     = feed_config['rss_url']

    logger.info("  Fetching: %s (%s)", name, url)

    try:
        parsed = feedparser.parse(url)
    except Exception as e:
        logger.warning("feedparser error for %s: %s", name, e)
        return 0, 0, 0

    entries = parsed.get('entries', [])
    if not entries:
        logger.info("    No entries found.")
        return 0, 0, 0

    inserted = skipped = failed = 0

    for entry in entries:
        article_url = entry.get('link', '').strip()
        headline    = (entry.get('title') or '').strip()

        if not article_url or not headline:
            failed += 1
            continue

        # RSS description — used as fallback content
        description = (
            entry.get('summary') or
            entry.get('description') or
            ''
        )
        # Strip HTML tags from description
        try:
            description = BeautifulSoup(description, 'lxml').get_text(separator=' ').strip()
        except Exception:
            pass

        published_at = parse_date(entry)

        logger.debug("    -> %s", headline[:70])

        content = extract_content(article_url, description)
        if not content:
            logger.debug("       No content, skipping.")
            failed += 1
            time.sleep(DELAY_BETWEEN)
            continue

        ok = save_article(conn, article_url, headline, content, name, country, published_at)
        if ok:
            inserted += 1
            logger.debug("       Stored (%d chars)", len(content))
        else:
            skipped += 1  # duplicate URL

        time.sleep(DELAY_BETWEEN)

    return inserted, skipped, failed


# ── Main entry point ───────────────────────────────────────────────────────────

def fetch_all_feeds(conn=None):
    """
    Fetch all feeds and store articles.
    If conn is None, resolves it from the Flask app context.
    Returns total (inserted, skipped, failed).
    """
    # Allow calling from both Flask context and standalone script
    if conn is None:
        from app.models import get_db
        conn = get_db()

    feeds = load_feeds()
    total_inserted = total_skipped = total_failed = 0

    logger.info("Starting collection from %d feeds...", len(feeds))

    for feed in feeds:
        ins, skip, fail = fetch_feed(feed, conn)
        total_inserted += ins
        total_skipped  += skip
        total_failed   += fail
        logger.info(
            "  %-30s  +%d new  |  %d dup  |  %d failed",
            feed['name'], ins, skip, fail
        )

    logger.info(
        "Collection complete. Inserted: %d  Skipped: %d  Failed: %d",
        total_inserted, total_skipped, total_failed
    )
    return total_inserted, total_skipped, total_failed


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s  %(levelname)-7s  %(message)s',
        datefmt='%H:%M:%S',
    )

    # Bootstrap a minimal Flask app context so models work
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from app import create_app
    app = create_app()

    with app.app_context():
        from app.models import get_db, get_article_count
        conn = get_db()
        before = get_article_count(conn)

        ins, skip, fail = fetch_all_feeds(conn)

        after = get_article_count(conn)
        print(f"\n{'='*50}")
        print(f"  Articles before : {before}")
        print(f"  Articles after  : {after}")
        print(f"  New             : +{ins}")
        print(f"  Duplicates      : {skip}")
        print(f"  Failed          : {fail}")
        print(f"{'='*50}\n")
