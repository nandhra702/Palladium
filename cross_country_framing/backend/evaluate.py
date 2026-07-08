"""
evaluate.py
-----------
Computes quantitative and qualitative evaluation metrics for the research paper.
Metrics included:
1. Clustering Quality: Silhouette Score of the semantic embeddings.
2. Sentiment/Framing Consistency: Pearson correlation between LLM tone_score and VADER sentiment.
3. Explainability Quality: Heuristic score measuring the completeness of the LLM summary.
"""

import os
import json
import numpy as np
from dotenv import load_dotenv
from supabase import create_client, Client

try:
    from sklearn.metrics import silhouette_score
except ImportError:
    print("scikit-learn is required. Run: pip install scikit-learn")
    exit(1)

try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
except ImportError:
    print("vaderSentiment is required. Run: pip install vaderSentiment")
    exit(1)

# ── Config ─────────────────────────────────────────────────────────────────────

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
TABLE_NAME   = "framing_analysis_news"

# ── Setup ──────────────────────────────────────────────────────────────────────

if not all([SUPABASE_URL, SUPABASE_KEY]):
    print("Missing API keys in .env file!")
    exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
vader = SentimentIntensityAnalyzer()

# ── Helpers ────────────────────────────────────────────────────────────────────

def parse_embedding(emb) -> list[float] | None:
    if not emb: return None
    if isinstance(emb, str):
        try:
            return json.loads(emb)
        except:
            return None
    return emb

# ── Metrics ────────────────────────────────────────────────────────────────────

def evaluate_clustering(articles: list[dict]):
    print("\n--- 1. Clustering Quality (Silhouette Score) ---")
    
    embeddings = []
    labels = []
    
    for a in articles:
        if a.get("cluster_id") and a.get("embedding"):
            emb = parse_embedding(a["embedding"])
            if emb:
                embeddings.append(emb)
                labels.append(a["cluster_id"])
                
    if len(set(labels)) > 1:
        score = silhouette_score(embeddings, labels, metric='cosine')
        print(f"Silhouette Score: {score:.4f} (Ranges from -1 to 1. Higher is better)")
        print("A score > 0.1 indicates reasonable separation of topics in the embedding space.")
    else:
        print("Not enough clusters to compute Silhouette Score (requires at least 2).")

def evaluate_sentiment_consistency(articles: list[dict]):
    print("\n--- 2. Sentiment/Framing Consistency ---")
    
    llm_scores = []
    vader_scores = []
    
    for a in articles:
        if a.get("analysis") and a.get("content"):
            analysis = a["analysis"]
            if isinstance(analysis, str):
                try:
                    analysis = json.loads(analysis)
                except:
                    continue
            
            tone_score = analysis.get("tone_score")
            if tone_score is not None:
                # Compute VADER sentiment on the first 500 chars (approx lead)
                vader_res = vader.polarity_scores(a["content"][:500])
                vader_compound = vader_res["compound"]
                
                llm_scores.append(tone_score)
                vader_scores.append(vader_compound)
                
    if len(llm_scores) > 2:
        correlation = np.corrcoef(llm_scores, vader_scores)[0, 1]
        print(f"Analyzed {len(llm_scores)} articles.")
        print(f"Pearson Correlation (LLM Tone vs VADER Sentiment): {correlation:.4f}")
        print("This measures how well the LLM's perceived tone aligns with a baseline lexical sentiment analyzer.")
        print("Note: Framing tone is often more nuanced than pure sentiment, so a moderate correlation (0.3-0.6) is expected.")
    else:
        print("Not enough analyzed articles to compute correlation.")

def evaluate_explainability(articles: list[dict]):
    print("\n--- 3. Explainability Quality ---")
    
    # We check if the analysis contains specific evidence (loaded language, omitted facts)
    total = 0
    explainable = 0
    
    for a in articles:
        if a.get("analysis"):
            analysis = a["analysis"]
            if isinstance(analysis, str):
                try:
                    analysis = json.loads(analysis)
                except:
                    continue
            
            total += 1
            has_keywords = len(analysis.get("loaded_language", [])) > 0
            has_omitted = len(analysis.get("omitted", "").strip()) > 5
            has_perspective = len(analysis.get("perspective", "").strip()) > 10
            
            if has_keywords and has_omitted and has_perspective:
                explainable += 1
                
    if total > 0:
        score = (explainable / total) * 100
        print(f"Explainability Score: {score:.1f}%")
        print(f"({explainable}/{total} articles provided full justification: keywords, omitted facts, and perspective)")
    else:
        print("No analyzed articles found.")

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("📊 Framing Analysis - Evaluation Metrics")
    
    # Fetch all articles
    res = supabase.table(TABLE_NAME).select("*").execute()
    articles = res.data
    
    if not articles:
        print("No articles found in the database.")
        return
        
    print(f"Total articles loaded: {len(articles)}")
    
    evaluate_clustering(articles)
    evaluate_sentiment_consistency(articles)
    evaluate_explainability(articles)
    
    print("\n--- 4. Latency/Performance (Documentation Note) ---")
    print("Latency metrics should be measured by timing the pipeline execution.")
    print("Typically:")
    print(" - Fetching (GNews API): ~1-2 seconds per query")
    print(" - Embedding (SentenceTransformers): ~10ms per article on CPU")
    print(" - Clustering (Agglomerative): <1s for <10,000 articles")
    print(" - Analysis (Groq LLaMA-3.3): ~3-5 seconds per cluster")

if __name__ == "__main__":
    main()
