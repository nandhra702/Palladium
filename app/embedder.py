"""
Embedder
--------
Generates sentence-transformer embeddings for articles that don't have one yet.
Input  : headline + first 500 chars of content  (matches what clustering needs)
Output : normalised 384-dim float list stored as JSON in articles.embedding

Can be run standalone:
    python -m app.embedder
"""
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

BATCH_SIZE = 64   # articles encoded per forward pass


def embed_new_articles(conn=None):
    """
    Embed all articles where embedding IS NULL.
    Returns the number of articles embedded.
    """
    if conn is None:
        from app.models import get_db
        conn = get_db()

    from app.models import get_unembedded_articles, update_article_embedding

    rows = get_unembedded_articles(conn)
    if not rows:
        logger.info("No unembedded articles found.")
        return 0

    logger.info("Embedding %d articles...", len(rows))

    # Lazy-load the model — only pays the cost when actually needed
    import logging
    logging.getLogger("transformers").setLevel(logging.WARNING)
    logging.getLogger("huggingface_hub").setLevel(logging.WARNING)

    from sentence_transformers import SentenceTransformer
    from config import Config
    model = SentenceTransformer(Config.EMBEDDING_MODEL)

    # Build input texts: headline + first 500 chars of content
    ids   = [r['id'] for r in rows]
    texts = [
        f"{r['headline']}. {(r['content'] or '')[:500]}"
        for r in rows
    ]

    # Encode in batches, normalize so cosine similarity = dot product
    embeddings = model.encode(
        texts,
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,
        show_progress_bar=False,
    )

    # Persist each embedding
    for article_id, emb in zip(ids, embeddings):
        update_article_embedding(conn, article_id, emb.tolist())

    logger.info("Embedded %d articles.", len(ids))
    return len(ids)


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
        from app.models import get_db
        conn = get_db()
        n = embed_new_articles(conn)
        print(f"\n  Embedded: {n} articles\n")
