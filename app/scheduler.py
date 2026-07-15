"""
Pipeline orchestrator
---------------------
run_full_pipeline() is called by:
  - GitHub Actions (via app/pipeline.py) every 6 hours
  - Locally via: python -m app.pipeline
"""
import logging

logger = logging.getLogger(__name__)


def run_full_pipeline(app):
    """Execute the full pipeline inside a Flask app context."""
    with app.app_context():
        from app.models import get_db_direct
        from app.collector import fetch_all_feeds
        from app.embedder  import embed_new_articles
        from app.clusterer import run_clustering
        from app.coverage  import run_coverage_analysis

        conn = get_db_direct()
        try:
            logger.info("Pipeline: collect")
            ins, skip, fail = fetch_all_feeds(conn)
            logger.info("Collect done: +%d new, %d dup, %d failed", ins, skip, fail)

            logger.info("Pipeline: embed")
            embedded = embed_new_articles(conn)
            logger.info("Embed done: %d articles", embedded)

            logger.info("Pipeline: cluster")
            clusters, assigned = run_clustering(conn)
            logger.info("Cluster done: %d clusters, %d articles", clusters, assigned)

            logger.info("Pipeline: coverage analysis")
            analysed = run_coverage_analysis(conn)
            logger.info("Coverage done: %d clusters analysed", analysed)

            logger.info("Pipeline complete.")
        finally:
            conn.close()
