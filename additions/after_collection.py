import json
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import AgglomerativeClustering

# ---------- LOAD ----------
with open("articles.json", "r", encoding="utf-8") as f:
    articles = json.load(f)

# ---------- CLEAN ----------
clean_articles = []
descriptions = []

for a in articles:
    desc = a.get("description")
    if desc and desc.strip():
        clean_articles.append(a)
        descriptions.append(desc)

articles = clean_articles

# ---------- TF-IDF ----------
vectorizer = TfidfVectorizer(
    stop_words="english",
    max_features=5000
)

X = vectorizer.fit_transform(descriptions)

# ---------- COSINE ----------
similarity_matrix = cosine_similarity(X)

# ---------- CLUSTER ----------
clustering = AgglomerativeClustering(
    n_clusters=None,
    distance_threshold=0.7,
    metric="cosine",
    linkage="average"
)

labels = clustering.fit_predict(X.toarray())

# ---------- GROUP ----------
clusters = {}

for label, article in zip(labels, articles):
    clusters.setdefault(label, []).append(article)

# ---------- PRINT ----------
for cluster_id, cluster_articles in clusters.items():
    print(f"\n🧩 Cluster {cluster_id} ({len(cluster_articles)} articles)")
    for a in cluster_articles:
        print(f"- [{a['country']}] {a['title']}")
