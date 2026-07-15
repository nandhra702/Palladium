"""
Clusterer
---------
Groups articles about the same real-world event using semantic similarity.

Algorithm:
  1. Load all articles that have embeddings from SQLite.
  2. Build a numpy embedding matrix.
  3. Compute pairwise cosine distance  (1 - cosine_similarity).
  4. Run AgglomerativeClustering with average linkage and a distance threshold.
  5. For each resulting group keep only those with:
       - >= MIN_ARTICLES_PER_CLUSTER articles
       - >= MIN_PUBLISHERS_PER_CLUSTER distinct publishers
  6. For every kept group:
       - Create (or reuse) a row in the clusters table.
       - Assign cluster_id back to each article.
       - Set clusters.summary  = first sentence of the earliest article.
       - Update article_count, publisher_count, updated_at.

The function is idempotent: re-running reclusters everything from scratch
and reassigns cluster IDs so stale assignments are always corrected.

Can be run standalone:
    python -m app.clusterer
"""
import json
import logging
import re
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)


# ── Summary helper ─────────────────────────────────────────────────────────────

def _first_sentence(text):
    """Extract the first meaningful sentence from article content."""
    if not text:
        return ''
    # Split on sentence-ending punctuation followed by whitespace
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    for part in parts:
        part = part.strip()
        if len(part) > 30:          # skip very short fragments
            return part[:200]       # cap at 200 chars
    return text[:200]


# ── Main function ──────────────────────────────────────────────────────────────

def run_clustering(conn=None):
    """
    Cluster all embedded articles and write results to the database.
    Returns (clusters_created, articles_assigned).
    """
    if conn is None:
        from app.models import get_db
        conn = get_db()

    from app.models import (
        get_all_embedded_articles,
        assign_cluster,
        create_cluster,
        update_cluster_meta,
    )
    from config import Config

    # ── 1. Load articles ───────────────────────────────────────────────────────
    rows = get_all_embedded_articles(conn)
    if len(rows) < 2:
        logger.info("Not enough articles to cluster (%d).", len(rows))
        return 0, 0

    logger.info("Clustering %d articles...", len(rows))

    # ── 2. Build embedding matrix ──────────────────────────────────────────────
    ids        = []
    publishers = []
    pub_dates  = []
    contents   = []
    emb_list   = []

    for r in rows:
        try:
            emb = json.loads(r['embedding'])
        except (json.JSONDecodeError, TypeError):
            continue
        ids.append(r['id'])
        publishers.append(r['publisher'] or 'Unknown')
        pub_dates.append(r['published_at'] or '')
        contents.append(r['content'] or '')
        emb_list.append(emb)

    if len(emb_list) < 2:
        logger.info("Not enough valid embeddings.")
        return 0, 0

    X = np.array(emb_list, dtype=np.float32)   # shape: (n_articles, 384)

    # ── 3. Cosine distance matrix ──────────────────────────────────────────────
    # Embeddings are already L2-normalised, so:
    #   cosine_similarity(a, b) = dot(a, b)
    #   cosine_distance(a, b)   = 1 - dot(a, b)
    similarity = X @ X.T                        # (n, n)
    distance   = np.clip(1.0 - similarity, 0.0, 2.0).astype(np.float64)

    # ── 4. Agglomerative clustering ────────────────────────────────────────────
    from sklearn.cluster import AgglomerativeClustering

    model = AgglomerativeClustering(
        n_clusters=None,
        metric='precomputed',
        linkage='average',
        distance_threshold=Config.CLUSTER_DISTANCE_THRESHOLD,
    )
    labels = model.fit_predict(distance)

    # ── 5. Group articles by label ─────────────────────────────────────────────
    groups = {}
    for idx, label in enumerate(labels):
        groups.setdefault(label, []).append(idx)

    logger.info(
        "Raw groups: %d  (threshold=%.2f)",
        len(groups), Config.CLUSTER_DISTANCE_THRESHOLD
    )

    # ── 6. Clear old cluster assignments so we start fresh ────────────────────
    cur = conn.cursor()
    cur.execute('UPDATE articles SET cluster_id = NULL')
    cur.execute('DELETE FROM clusters')
    conn.commit()
    cur.close()

    # ── 7. Filter, persist, assign ────────────────────────────────────────────
    clusters_created   = 0
    articles_assigned  = 0
    min_arts  = Config.MIN_ARTICLES_PER_CLUSTER
    min_pubs  = Config.MIN_PUBLISHERS_PER_CLUSTER

    for label, indices in groups.items():
        if len(indices) < min_arts:
            continue

        group_publishers = [publishers[i] for i in indices]
        unique_publishers = set(group_publishers)

        if len(unique_publishers) < min_pubs:
            continue

        # Find the earliest article for the summary
        dated = [
            (pub_dates[i], contents[i])
            for i in indices
            if pub_dates[i]
        ]
        if dated:
            dated.sort(key=lambda x: x[0])
            summary_text = dated[0][1]
        else:
            summary_text = contents[indices[0]]

        summary = _first_sentence(summary_text)

        # Create cluster row
        cluster_id = create_cluster(conn)

        # Assign articles
        for i in indices:
            assign_cluster(conn, ids[i], cluster_id)

        conn.commit()

        update_cluster_meta(
            conn,
            cluster_id,
            summary,
            len(indices),
            len(unique_publishers),
        )

        clusters_created  += 1
        articles_assigned += len(indices)

    logger.info(
        "Clusters created: %d  |  Articles assigned: %d",
        clusters_created, articles_assigned
    )
    return clusters_created, articles_assigned


# ── Standalone runner ──────────────────────────────────────────────────────────

if __name__ == '__main__':
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s  %(levelname)-7s  %(message)s',
        datefmt='%H:%M:%S',
    )

    sys.path.insert(0, str(Path(__file__).parent.parent))
    from app import create_app
    app = create_app()

    with app.app_context():
        from app.models import get_db, get_cluster_count
        conn = get_db()

        # Make sure all articles have embeddings first
        from app.embedder import embed_new_articles
        embedded = embed_new_articles(conn)
        if embedded:
            print(f"  Embedded {embedded} new articles first.")

        clusters, assigned = run_clustering(conn)

        total_clusters = get_cluster_count(conn)
        print(f"\n{'='*50}")
        print(f"  Clusters created  : {clusters}")
        print(f"  Articles assigned : {assigned}")
        print(f"  Total clusters    : {total_clusters}")
        print(f"{'='*50}\n")

        # Print a sample of clusters
        from app.models import get_all_clusters
        sample = get_all_clusters(conn)
        print(f"  Sample clusters (first 10):\n")
        for c in list(sample)[:10]:
            summary = (c['summary'] or '')[:80]
            print(
                f"  [{c['id']:>3}] {c['publisher_count']} publishers "
                f"/ {c['article_count']:>2} articles  —  {summary}"
            )
        print()
