"""
fetcher.py
----------
Enhanced fetcher for Framing Analysis.
Fetches English-language news across different country endpoints (US, GB, IN, AU, CA, etc.)
for specific global query buckets. This ensures we get varied perspectives on the SAME events.
Stores the results in a new Supabase table `framing_analysis_news`.
"""

import os
import json
import time
import urllib.request
import urllib.parse
import requests
import trafilatura
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from dotenv import load_dotenv
from supabase import create_client, Client

# ── Config ─────────────────────────────────────────────────────────────────────

# Ensure we load from the root .env
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

NEWS_API_KEY  = os.environ.get("GNEWS_API_KEY")
SUPABASE_URL  = os.environ.get("SUPABASE_URL")
SUPABASE_KEY  = os.environ.get("SUPABASE_KEY")
TABLE_NAME    = "framing_analysis_news"

MAX_ARTICLES  = 10     # per query per country
CONTENT_LIMIT = 3_000  # max words kept per article

# We query English news from various country domains to see how they frame it.
# Note: GNews supports these country codes among others.
TARGET_COUNTRIES = {
    "us": "United States",
    "gb": "United Kingdom",
    "in": "India",
    "au": "Australia",
    "ca": "Canada",
    "sg": "Singapore", # Good for Asian perspective in English
}

# Evergreen global query buckets
QUERY_BUCKETS = {
    "conflict_and_war": [
        "war ceasefire",
        "military offensive airstrike",
        "troops invasion",
        "peace talks negotiations",
    ],
    "diplomacy_and_geopolitics": [
        "UN Security Council resolution",
        "bilateral talks summit",
        "sanctions imposed",
        "diplomatic crisis expelled ambassador",
    ],
    "economy_and_trade": [
        "trade war tariffs",
        "global economy recession",
        "oil price OPEC",
    ],
}

# Flatten into (query, category) pairs
QUERIES: list[tuple[str, str]] = [
    (query, category)
    for category, queries in QUERY_BUCKETS.items()
    for query in queries
]

# ── Setup ──────────────────────────────────────────────────────────────────────

if not all([NEWS_API_KEY, SUPABASE_URL, SUPABASE_KEY]):
    print("Missing API keys in .env file!")
    exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# ── Helpers ────────────────────────────────────────────────────────────────────

def build_url(query: str, country_code: str) -> str:
    q = urllib.parse.quote(query)
    # lang=en ensures we only get english articles
    # country=xx biases the sources towards that country
    return (
        f"https://gnews.io/api/v4/search"
        f"?q={q}&lang=en&country={country_code}&max={MAX_ARTICLES}&sortby=publishedAt"
        f"&apikey={NEWS_API_KEY}"
    )

def fetch_gnews(query: str, country_code: str) -> list[dict]:
    url = build_url(query, country_code)
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            return json.loads(r.read().decode())["articles"]
    except Exception as e:
        print(f"    ❌ GNews error for '{query}' in {country_code}: {e}")
        return []

def fetch_html(url: str) -> str | None:
    try:
        r = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"},
            timeout=10,
        )
        return r.text if r.status_code == 200 else None
    except Exception as e:
        print(f"    ⚠️  fetch_html: {e}")
        return None

def extract_content(url: str, fallback: str = "") -> str | None:
    html = fetch_html(url)
    if not html:
        return fallback or None

    content = trafilatura.extract(
        html, include_comments=False, include_tables=True,
        no_fallback=False, favor_recall=True,
    )

    if not content:
        try:
            soup = BeautifulSoup(html, "html.parser")
            content = " ".join(p.get_text() for p in soup.find_all("p")).strip()
        except Exception:
            pass

    if not content or len(content) < 150:
        return fallback or None

    return " ".join(content.split()[:CONTENT_LIMIT])

def store_article(article: dict, category: str, query: str, country_code: str, country_name: str, seen_urls: set) -> bool:
    url = article.get("url", "").strip()
    if not url or url in seen_urls:
        return False
    seen_urls.add(url)

    print(f"    🔍 [{country_code.upper()}] {url[:80]}")

    content = extract_content(url, article.get("description", ""))
    if not content:
        print("    ⚠️  No usable content, skipping.")
        return False

    headline = article.get("title", "")
    source = article.get("source", {})
    source_name = source.get("name") if isinstance(source, dict) else str(source)

    row = {
        "url":          url,
        "headline":     headline,
        "description":  article.get("description"),
        "content":      content,
        "source_name":  source_name,
        "country_code": country_code,
        "country_name": country_name,
        "published_at": article.get("publishedAt"),
        "tags":         [category],
        "search_query": query,
        "cluster_id":   None, # To be filled by cluster.py
        "analysis":     None, # To be filled by analyzer.py
    }

    try:
        supabase.table(TABLE_NAME).upsert(row, on_conflict="url").execute()
        print(f"    ✅ Stored ({len(content)} chars) from {source_name}")
        return True
    except Exception as e:
        print(f"    ❌ Supabase error: {e}")
        return False

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("🚀 Framing Analysis Fetcher  (Cross-Country English News)")
    print(f"📅 {datetime.now(timezone.utc).isoformat()}\n")
    
    seen_urls: set = set()
    total_inserted = total_skipped = total_failed = 0

    for query, category in QUERIES:
        print(f"\n{'─'*65}")
        print(f"  📌 [{category}]  \"{query}\"")

        for country_code, country_name in TARGET_COUNTRIES.items():
            print(f"\n  🌍 Fetching from {country_name} ({country_code})...")
            articles = fetch_gnews(query, country_code)
            print(f"     {len(articles)} articles returned")

            for article in articles:
                title = article.get("title", "")[:80]
                url   = article.get("url", "").strip()
                print(f"\n  ▸ {title}")

                if url in seen_urls:
                    print("    ⏭️  Duplicate, skipping.")
                    total_skipped += 1
                    continue

                ok = store_article(article, category, query, country_code, country_name, seen_urls)
                if ok:
                    total_inserted += 1
                else:
                    total_failed += 1

                time.sleep(0.3)
            
            time.sleep(1)  # respect GNews rate limit

    print(f"\n{'='*65}")
    print(f"✅  Done!")
    print(f"    Inserted : {total_inserted}")
    print(f"    Skipped  : {total_skipped}")
    print(f"    Failed   : {total_failed}")
    print(f"{'='*65}\n")

if __name__ == "__main__":
    main()
