"""
analyzer.py
-----------
Fetches clustered articles that haven't been analyzed yet.
Uses Groq (LLM) to perform a cross-country framing analysis, comparing tone, 
bias, emphasized facts, and omitted facts.
Stores the analysis back to the database.
"""

import os
import json
import re
import time
from groq import Groq
from dotenv import load_dotenv
from supabase import create_client, Client

# ── Config ─────────────────────────────────────────────────────────────────────

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
TABLE_NAME   = "framing_analysis_news"

GROQ_MODEL = "llama-3.3-70b-versatile"

# ── Setup ──────────────────────────────────────────────────────────────────────

if not all([SUPABASE_URL, SUPABASE_KEY, GROQ_API_KEY]):
    print("Missing API keys in .env file!")
    exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
groq_client = Groq(api_key=GROQ_API_KEY)

# ── Prompt ─────────────────────────────────────────────────────────────────────

FRAMING_PROMPT = """You are an expert media analyst studying global news framing.
Below are {n} news articles covering the exact same event, but from different countries.

{articles_block}

Analyze the framing differences across these countries. Focus on explainability and concrete examples from the text.
For each article, determine:
1. tone_score: a float from -1.0 (very negative/critical) to +1.0 (very positive/supportive). 0.0 is neutral.
2. loaded_language: list of specific emotive or biased words/phrases used.
3. emphasized: what facts or angles are highlighted.
4. omitted: what is notably absent or downplayed compared to the others.
5. perspective: a brief summary of the ideological or national slant.

Then write a cohesive 'cross_country_summary' paragraph summarizing the main differences in how this event is portrayed globally.

Respond ONLY in this exact JSON format, no markdown formatting or extra text outside the JSON:
{{
  "event_summary": "one sentence describing the shared event",
  "analyses": [
    {{
      "url": "the_url_of_the_article",
      "country_name": "the country name provided",
      "tone_score": 0.0,
      "loaded_language": ["word1", "word2"],
      "emphasized": "...",
      "omitted": "...",
      "perspective": "..."
    }}
  ],
  "cross_country_summary": "..."
}}
"""

# ── Helpers ────────────────────────────────────────────────────────────────────

def build_articles_block(articles: list[dict]) -> str:
    parts = []
    for i, a in enumerate(articles, 1):
        preview = (a.get("content") or "")[:800].strip()
        parts.append(
            f"--- Article {i} ---\n"
            f"Country : {a.get('country_name', 'Unknown')}\n"
            f"Source  : {a.get('source_name', 'Unknown')}\n"
            f"URL     : {a.get('url', '')}\n"
            f"Headline: {a.get('headline', '')}\n"
            f"Content : {preview}\n"
        )
    return "\n".join(parts)

def call_groq(prompt: str) -> str | None:
    try:
        response = groq_client.chat.completions.create(
            model    = GROQ_MODEL,
            messages = [{"role": "user", "content": prompt}],
            max_tokens      = 1500,
            temperature     = 0.2,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"    ❌ Groq error: {e}")
        return None

def extract_json(text: str) -> dict | None:
    text = re.sub(r"```json\s*", "", text)
    text = re.sub(r"```\s*", "", text)
    text = text.strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return None

def analyze_cluster(articles: list[dict]) -> dict | None:
    block  = build_articles_block(articles)
    prompt = FRAMING_PROMPT.format(n=len(articles), articles_block=block)

    raw = call_groq(prompt)
    if not raw:
        return None

    result = extract_json(raw)
    if not result:
        print(f"    ⚠️  Could not parse JSON from LLM output.")
    return result

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("🔍 Framing Analyzer (LLM Cross-Country Comparison)")
    
    # Fetch articles that have a cluster_id but no analysis yet
    res = supabase.table(TABLE_NAME).select("*").not_.is_("cluster_id", "null").is_("analysis", "null").execute()
    unanalyzed = res.data
    
    if not unanalyzed:
        print("✅ No unanalyzed clusters found.")
        return
        
    print(f"📥 Found {len(unanalyzed)} unanalyzed articles in clusters.")
    
    # Group by cluster_id
    clusters = {}
    for a in unanalyzed:
        cid = a["cluster_id"]
        if cid not in clusters:
            clusters[cid] = []
        clusters[cid].append(a)
        
    print(f"   Grouped into {len(clusters)} clusters to analyze.\n")
    
    for cluster_id, arts in clusters.items():
        if len(arts) < 2:
            print(f"▶ Skipping Cluster {cluster_id} - only 1 unanalyzed article, can't compare.")
            continue
            
        countries = {a["country_name"] for a in arts}
        print(f"\n▶ Analyzing Cluster {cluster_id} ({len(arts)} articles, {len(countries)} countries)")
        
        analysis = analyze_cluster(arts)
        if not analysis:
            print("  ⚠️ Analysis failed.")
            continue
            
        print(f"  ✅ Analysis successful. Summary: {analysis.get('event_summary', '')}")
        
        # Save results back to DB
        analyses_by_url = {a.get("url"): a for a in analysis.get("analyses", [])}
        cross_summary = analysis.get("cross_country_summary", "")
        event_summary = analysis.get("event_summary", "")
        
        for a in arts:
            url = a["url"]
            a_data = analyses_by_url.get(url, {})
            
            # Pack the framing data into a JSON object to store in the 'analysis' column
            framing_data = {
                "event_summary": event_summary,
                "cross_country_summary": cross_summary,
                "tone_score": a_data.get("tone_score", 0.0),
                "loaded_language": a_data.get("loaded_language", []),
                "emphasized": a_data.get("emphasized", ""),
                "omitted": a_data.get("omitted", ""),
                "perspective": a_data.get("perspective", "")
            }
            
            try:
                supabase.table(TABLE_NAME).update({"analysis": framing_data}).eq("id", a["id"]).execute()
            except Exception as e:
                print(f"    ❌ DB update error for {url}: {e}")
                
        time.sleep(1) # Rate limiting

    print(f"\n✅ All clusters analyzed.")

if __name__ == "__main__":
    main()
