"""
cluster.py
----------
Fetches unclustered articles from `framing_analysis_news`, computes their semantic embeddings,
and clusters them using Agglomerative Clustering to match similar events across countries.
Updates the `cluster_id` and `embedding` back to Supabase.
"""

import os
import json
import numpy as np
from dotenv import load_dotenv
from supabase import create_client, Client
from sentence_transformers import SentenceTransformer
from sklearn.cluster import AgglomerativeClustering
from sklearn.metrics.pairwise import cosine_distances

# ── Config ─────────────────────────────────────────────────────────────────────

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", ".env"))

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
TABLE_NAME   = "framing_analysis_news"

# Threshold for distance (1 - cosine_similarity). Lower = tighter clusters.
DISTANCE_THRESHOLD = 0.40 
MIN_CLUSTER_SIZE   = 3

# ── Setup ──────────────────────────────────────────────────────────────────────

if not all([SUPABASE_URL, SUPABASE_KEY]):
    print("Missing API keys in .env file!")
    exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

print("⏳ Loading embedding model...")
model = SentenceTransformer("all-MiniLM-L6-v2")
print("✅ Model ready.\n")

# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("📥 Fetching unclustered articles from Supabase...")
    
    # Fetch articles without a cluster_id
    res = supabase.table(TABLE_NAME).select("id, url, headline, content, country_name, embedding").is_("cluster_id", "null").execute()
    articles = res.data
    
    if not articles:
        print("✅ All articles are clustered. Run fetcher.py to get more.")
        return
        
    print(f"   Loaded {len(articles)} unclustered articles.\n")
    
    # We will also pull existing articles that HAVE clusters within the last 7 days
    # so we can group new articles into existing clusters if needed.
    # For simplicity of this module, we will just cluster the newly fetched batch
    # together. In a production system, we'd compare against all recent centroids.
    
    print("🧠 Computing embeddings...")
    embeddings = []
    valid_articles = []
    
    for article in articles:
        text = f"{article['headline']}. {article['content'][:500]}"
        try:
            # Check if embedding already exists
            if article.get("embedding"):
                emb = article["embedding"]
                if isinstance(emb, str):
                    emb = json.loads(emb)
            else:
                emb = model.encode(text, normalize_embeddings=True).tolist()
                
                # Update embedding in DB
                supabase.table(TABLE_NAME).update({"embedding": emb}).eq("id", article["id"]).execute()
                
            embeddings.append(emb)
            valid_articles.append(article)
        except Exception as e:
            print(f"    ⚠️ Error computing embedding for {article['id']}: {e}")
            continue

    if not valid_articles:
        return
        
    embeddings_matrix = np.array(embeddings)
    
    print(f"🔗 Running Agglomerative Clustering (distance threshold: {DISTANCE_THRESHOLD})...")
    
    # Compute distance matrix
    dist_matrix = cosine_distances(embeddings_matrix)
    
    # Agglomerative clustering doesn't require knowing the number of clusters in advance
    # if we provide a distance_threshold.
    clustering = AgglomerativeClustering(
        n_clusters=None,
        metric='precomputed',
        linkage='average',
        distance_threshold=DISTANCE_THRESHOLD
    )
    
    labels = clustering.fit_predict(dist_matrix)
    
    # Group articles by label
    clusters = {}
    for idx, label in enumerate(labels):
        if label not in clusters:
            clusters[label] = []
        clusters[label].append(valid_articles[idx])
        
    print(f"   Found {len(clusters)} clusters.")
    
    # To ensure global uniqueness of cluster_id, we use a combination of timestamp and label
    import time
    base_cluster_id = int(time.time())
    
    clusters_updated = 0
    for label, cluster_arts in clusters.items():
        if len(cluster_arts) < MIN_CLUSTER_SIZE:
            # Too few articles to form a meaningful cross-country cluster
            continue
            
        # Check if cluster spans multiple countries
        countries = {a["country_name"] for a in cluster_arts}
        if len(countries) < 2:
            continue
            
        cluster_id = f"c_{base_cluster_id}_{label}"
        
        print(f"\n▶ Cluster {cluster_id} ({len(cluster_arts)} articles across {len(countries)} countries)")
        for a in cluster_arts:
            print(f"  [{a['country_name']}] {a['headline'][:60]}")
            
            # Update the article with the cluster_id
            try:
                supabase.table(TABLE_NAME).update({"cluster_id": cluster_id}).eq("id", a["id"]).execute()
            except Exception as e:
                print(f"    ❌ DB update error: {e}")
                
        clusters_updated += 1
        
    print(f"\n✅ Created {clusters_updated} viable cross-country clusters.")

if __name__ == "__main__":
    main()
