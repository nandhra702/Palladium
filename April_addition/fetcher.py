"""
fetcher.py
----------
Fetches English-language international news using broad, evergreen
geopolitical query terms. No hardcoded topics — queries are designed
to always catch major world events regardless of what's happening.

Extracts full content, generates embeddings, stores in Supabase.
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
from sentence_transformers import SentenceTransformer
from supabase import create_client, Client

# ── Config ─────────────────────────────────────────────────────────────────────

load_dotenv()

NEWS_API_KEY  = os.environ["GNEWS_API_KEY"]
SUPABASE_URL  = os.environ["SUPABASE_URL"]
SUPABASE_KEY  = os.environ["SUPABASE_KEY"]
TABLE_NAME    = "world_news"

MAX_ARTICLES  = 10     # per query
CONTENT_LIMIT = 3_000  # max words kept per article

# ── Evergreen global query buckets ─────────────────────────────────────────────
#
# These are intentionally BROAD. They don't name specific wars, leaders,
# or crises — they describe the *type* of event that always makes world news.
# GNews returns the freshest matching articles, so whatever is currently
# happening in the world will surface naturally.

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

    "nuclear_and_weapons": [
        "nuclear weapons test",
        "missile launch ballistic",
        "arms deal military",
    ],

    "politics_and_elections": [
        "election results government",
        "coup protest regime",
        "prime minister president policy",
    ],

    "economy_and_trade": [
        "trade war tariffs",
        "global economy recession",
        "oil price OPEC",
        "IMF World Bank crisis",
    ],

    "climate_and_disaster": [
        "climate summit agreement",
        "natural disaster earthquake flood",
        "humanitarian crisis refugees",
    ],

    "terrorism_and_security": [
        "terrorist attack security",
        "border clash troops",
        "intelligence spy espionage",
    ],
}

# Flatten into (query, category) pairs
QUERIES: list[tuple[str, str]] = [
    (query, category)
    for category, queries in QUERY_BUCKETS.items()
    for query in queries
]

# ── Setup ──────────────────────────────────────────────────────────────────────

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

print("⏳ Loading embedding model (downloads ~90 MB on first run)...")
model = SentenceTransformer("all-MiniLM-L6-v2")
print("✅ Model ready.\n")

# ── Helpers ────────────────────────────────────────────────────────────────────

def build_url(query: str) -> str:
    q = urllib.parse.quote(query)
    return (
        f"https://gnews.io/api/v4/search"
        f"?q={q}&lang=en&max={MAX_ARTICLES}&sortby=publishedAt"
        f"&apikey={NEWS_API_KEY}"
    )


def fetch_gnews(query: str) -> list[dict]:
    try:
        with urllib.request.urlopen(build_url(query), timeout=15) as r:
            return json.loads(r.read().decode())["articles"]
    except Exception as e:
        print(f"    ❌ GNews error for '{query}': {e}")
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


def embed(text: str) -> list[float]:
    return model.encode(text, normalize_embeddings=True).tolist()


def store_article(article: dict, category: str, seen_urls: set) -> bool:
    url = article.get("url", "").strip()
    if not url or url in seen_urls:
        return False
    seen_urls.add(url)

    print(f"    🔍 {url[:80]}")

    content = extract_content(url, article.get("description", ""))
    if not content:
        print("    ⚠️  No usable content, skipping.")
        return False

    headline    = article.get("title", "")
    embed_input = f"{headline}. {content[:500]}"
    embedding   = embed(embed_input)

    source      = article.get("source", {})
    source_name = source.get("name") if isinstance(source, dict) else str(source)

    row = {
        "country":      source_name,   # outlet name — enriched later by analyzer
        "country_code": "XX",
        "headline":     headline,
        "description":  article.get("description"),
        "content":      content,
        "url":          url,
        "source_name":  source_name,
        "published_at": article.get("publishedAt"),
        "tags":         [category],
        "embedding":    embedding,
    }

    try:
        supabase.table(TABLE_NAME).upsert(row, on_conflict="url").execute()
        print(f"    ✅ Stored ({len(content)} chars)")
        return True
    except Exception as e:
        print(f"    ❌ Supabase error: {e}")
        return False


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("🚀 News Fetcher + Embedder  (evergreen global queries)")
    print(f"📅 {datetime.now(timezone.utc).isoformat()}\n")
    print(f"   {len(QUERIES)} queries across {len(QUERY_BUCKETS)} categories\n")

    seen_urls: set = set()
    total_inserted = total_skipped = total_failed = 0

    for query, category in QUERIES:
        print(f"\n{'─'*65}")
        print(f"  📌 [{category}]  \"{query}\"")

        articles = fetch_gnews(query)
        print(f"     {len(articles)} articles returned")

        for article in articles:
            title = article.get("title", "")[:80]
            url   = article.get("url", "").strip()
            print(f"\n  ▸ {title}")

            if url in seen_urls:
                print("    ⏭️  Duplicate, skipping.")
                total_skipped += 1
                continue

            ok = store_article(article, category, seen_urls)
            if ok:
                total_inserted += 1
            else:
                total_failed += 1

            time.sleep(0.3)

        time.sleep(1)  # respect GNews rate limit between queries

    print(f"\n{'='*65}")
    print(f"✅  Done!")
    print(f"    Inserted : {total_inserted}")
    print(f"    Skipped  : {total_skipped}")
    print(f"    Failed   : {total_failed}")
    print(f"{'='*65}\n")


if __name__ == "__main__":
    main()