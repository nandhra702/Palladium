"""
analyzer.py
-----------
1. Pulls all embedded articles from Supabase.
2. Clusters them by cosine similarity (same event = same cluster).
3. For each cluster with 2+ different sources, uses Groq (free, cloud)
   to compare tone & framing.
4. Writes results back to Supabase.
5. Prints a human-readable report.

Requirements:
  - GROQ_API_KEY in .env  (free at console.groq.com)
"""

import os
import json
import time
import re
import numpy as np
from groq import Groq
from dotenv import load_dotenv
from supabase import create_client, Client

# ── Config ─────────────────────────────────────────────────────────────────────

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
TABLE_NAME   = "world_news"

# Groq settings
GROQ_MODEL = "llama-3.3-70b-versatile"  # fast, free, high quality


# To these:
SIMILARITY_THRESHOLD = 0.60   # looser matching = more articles per cluster
MIN_CLUSTER_SIZE     = 4      # at least 4 articles
MIN_SOURCES          = 2

# ── Setup ──────────────────────────────────────────────────────────────────────

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
groq_client      = Groq(api_key=os.environ["GROQ_API_KEY"])

# ── Step 1: Load articles ──────────────────────────────────────────────────────

def load_articles() -> list[dict]:
    print("📥 Loading articles from Supabase...")
    res = (
        supabase.table(TABLE_NAME)
        .select("id, headline, country, country_code, url, content, embedding, source_name, published_at, tags")
        .not_.is_("embedding", "null")
        .execute()
    )
    articles = res.data
    print(f"   Loaded {len(articles)} articles.\n")
    return articles

# ── Step 2: Cluster ────────────────────────────────────────────────────────────

def parse_embedding(emb) -> list[float] | None:
    """Supabase sometimes returns vectors as a string '[0.1, 0.2, ...]'."""
    if emb is None:
        return None
    if isinstance(emb, list):
        return [float(x) for x in emb]
    if isinstance(emb, str):
        emb = emb.strip().lstrip("[").rstrip("]")
        return [float(x) for x in emb.split(",")]
    return None


def cosine_similarity(a: list, b: list) -> float:
    a, b  = np.array(a, dtype=float), np.array(b, dtype=float)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / denom) if denom else 0.0


def cluster_articles(articles: list[dict]) -> dict[int, list[dict]]:
    """Greedy single-linkage clustering on embeddings."""
    print("🔗 Clustering by cosine similarity...")
    clusters:  dict[int, list[dict]]   = {}
    centroids: dict[int, list[float]]  = {}
    next_id = 0

    for article in articles:
        emb = parse_embedding(article.get("embedding"))
        if not emb:
            continue

        best_cid = None
        best_sim = SIMILARITY_THRESHOLD

        for cid, centroid in centroids.items():
            sim = cosine_similarity(emb, centroid)
            if sim > best_sim:
                best_sim = sim
                best_cid = cid

        if best_cid is not None:
            clusters[best_cid].append(article)
            # Running mean centroid
            n = len(clusters[best_cid])
            centroids[best_cid] = (
                (np.array(centroids[best_cid]) * (n - 1) + np.array(emb)) / n
            ).tolist()
        else:
            clusters[next_id] = [article]
            centroids[next_id] = emb
            next_id += 1

    print(f"   {len(clusters)} total clusters found.")
    return clusters


def filter_clusters(clusters: dict) -> dict:
    filtered = {}
    for cid, arts in clusters.items():
        sources = {a.get("source_name", "") for a in arts}
        if len(arts) >= MIN_CLUSTER_SIZE and len(sources) >= MIN_SOURCES:
            filtered[cid] = arts
    print(f"   {len(filtered)} clusters span {MIN_SOURCES}+ sources — will analyze.\n")
    return filtered

# ── Step 3: Ollama tone analysis ───────────────────────────────────────────────

TONE_PROMPT = """You are a media analyst. Below are {n} news articles covering the same event, from different outlets.

{articles_block}

Analyze each article's framing:
1. tone_score: a float from -1.0 (very negative toward the subject) to +1.0 (very positive)
2. loaded_language: list of emotive or biased words/phrases used
3. emphasized: what facts or angles are highlighted
4. omitted: what is notably absent or downplayed
5. narrative: the implied ideological slant in one sentence

Then write a cross_country_comparison paragraph summarizing how framing differs across outlets.

Respond ONLY in this exact JSON format, no extra text:
{{
  "event_summary": "one sentence describing the shared event",
  "analyses": [
    {{
      "source": "...",
      "tone_score": 0.0,
      "loaded_language": ["word1", "word2"],
      "emphasized": "...",
      "omitted": "...",
      "narrative": "..."
    }}
  ],
  "cross_country_comparison": "..."
}}"""


def build_articles_block(articles: list[dict]) -> str:
    parts = []
    for i, a in enumerate(articles, 1):
        preview = (a.get("content") or "")[:600].strip()
        parts.append(
            f"--- Article {i} ---\n"
            f"Source  : {a.get('source_name', 'Unknown')}\n"
            f"Headline: {a.get('headline', '')}\n"
            f"Content : {preview}\n"
        )
    return "\n".join(parts)


def call_groq(prompt: str) -> str | None:
    """Send a prompt to Groq cloud API and return the response text."""
    try:
        response = groq_client.chat.completions.create(
            model    = GROQ_MODEL,
            messages = [{"role": "user", "content": prompt}],
            max_tokens      = 1500,
            temperature     = 0.2,   # low temp = more consistent JSON output
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"    ❌ Groq error: {e}")
        return None


def extract_json(text: str) -> dict | None:
    """Extract JSON from LLM output, stripping markdown fences if present."""
    # Strip ```json ... ``` fences
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text)
    text = text.strip()

    # Find the first { ... } block
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return None


def analyze_cluster(articles: list[dict]) -> dict | None:
    block  = build_articles_block(articles)
    prompt = TONE_PROMPT.format(n=len(articles), articles_block=block)

    raw = call_groq(prompt)
    if not raw:
        return None

    result = extract_json(raw)
    if not result:
        print(f"    ⚠️  Could not parse JSON from LLM output.")
        print(f"    Raw output (first 300 chars): {raw[:300]}")
    return result

# ── Step 4: Save results to Supabase ──────────────────────────────────────────

def save_results(cluster_id: int, articles: list[dict], analysis: dict):
    analyses_by_source = {a["source"]: a for a in analysis.get("analyses", [])}
    comparison         = analysis.get("cross_country_comparison", "")
    event_summary      = analysis.get("event_summary", "")

    for article in articles:
        source = article.get("source_name", "")
        a_data = analyses_by_source.get(source, {})

        framing = json.dumps({
            "event_summary":   event_summary,
            "loaded_language": a_data.get("loaded_language", []),
            "emphasized":      a_data.get("emphasized", ""),
            "omitted":         a_data.get("omitted", ""),
            "narrative":       a_data.get("narrative", ""),
            "cross_comparison": comparison,
        }, ensure_ascii=False)

        try:
            supabase.table(TABLE_NAME).update({
                "topic_cluster": cluster_id,
                "tone_score":    a_data.get("tone_score", 0.0),
                "framing_notes": framing,
            }).eq("id", article["id"]).execute()
        except Exception as e:
            print(f"    ❌ Supabase update error (id={article['id']}): {e}")

# ── Step 5: Print report ───────────────────────────────────────────────────────

def print_report(cluster_id: int, articles: list[dict], analysis: dict):
    print(f"\n{'═'*70}")
    print(f"  CLUSTER {cluster_id}  —  {analysis.get('event_summary', '')}")
    print(f"{'═'*70}")

    sources = ", ".join(a.get("source_name", "?") for a in articles)
    print(f"  {len(articles)} articles  |  Sources: {sources}\n")

    for a in analysis.get("analyses", []):
        score    = a.get("tone_score", 0.0)
        bar      = "▓" * max(1, int(abs(score) * 10))
        sign     = "+" if score >= 0 else "-"
        print(f"  [{a.get('source', '?')}]  tone: {sign}{abs(score):.2f} {bar}")
        print(f"    Narrative : {a.get('narrative', '')}")
        print(f"    Emphasized: {a.get('emphasized', '')}")
        print(f"    Omitted   : {a.get('omitted', '')}")
        kw = a.get("loaded_language", [])
        if kw:
            print(f"    Keywords  : {', '.join(kw)}")
        print()

    comparison = analysis.get("cross_country_comparison", "")
    print(f"  📊 Cross-outlet comparison:")
    # Word-wrap at 68 chars
    line = "     "
    for word in comparison.split():
        if len(line) + len(word) > 70:
            print(line)
            line = "     " + word + " "
        else:
            line += word + " "
    if line.strip():
        print(line)

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("🔍 News Analyzer — Clustering + Tone Comparison (via Groq)")
    print(f"   Model : {GROQ_MODEL}  |  Threshold : {SIMILARITY_THRESHOLD}")
    print("=" * 70 + "\n")

    articles = load_articles()
    if not articles:
        print("No articles found. Run fetcher.py first.")
        return

    all_clusters      = cluster_articles(articles)
    analysis_clusters = filter_clusters(all_clusters)

    if not analysis_clusters:
        print("No multi-source clusters found. Try lowering SIMILARITY_THRESHOLD.")
        return

    print(f"🤖 Sending {len(analysis_clusters)} clusters to Groq ({GROQ_MODEL})...\n")

    for cluster_id, cluster_arts in analysis_clusters.items():
        sources  = {a.get("source_name", "") for a in cluster_arts}
        headline = cluster_arts[0].get("headline", "")[:60]
        print(f"\n▶ Cluster {cluster_id}  ({len(cluster_arts)} articles, {len(sources)} sources)")
        print(f"  Lead: {headline}...")
    
        # Print all articles in the cluster
        print(f"\n  {'─'*60}")
        print(f"  Articles in this cluster:")
        for i, a in enumerate(cluster_arts, 1):
            print(f"    {i}. [{a.get('source_name', '?')}]  {a.get('headline', '')[:70]}")
            print(f"       Published: {a.get('published_at', 'unknown')}")
            print(f"       URL: {a.get('url', '')[:70]}")
        print(f"  {'─'*60}\n")

        analysis = analyze_cluster(cluster_arts)
        if not analysis:
            print("  ⚠️  Analysis failed, skipping.")
            continue

        save_results(cluster_id, cluster_arts, analysis)
        print_report(cluster_id, cluster_arts, analysis)

        time.sleep(0.5)

    print(f"\n\n✅ Analysis complete. Results saved to Supabase.\n")


if __name__ == "__main__":
    main()