"""
Pipeline scheduler
------------------
Runs the full data pipeline automatically at a configurable interval.

Pipeline order:
  1. collector  — fetch new articles from RSS feeds
  2. embedder   — generate embeddings for new articles
  3. clusterer  — re-cluster all embedded articles
  4. coverage   — run coverage analysis on new/updated clusters

APScheduler runs inside the Flask process (BackgroundScheduler).
This means it runs whenever the web server is up — which on Render's
free tier is whenever the service is active.

The scheduler is only started in production (FLASK_ENV=production).
In local development, run the pipeline manually:

    python -m app.pipeline

"""
import logging

logger = logging.getLogger(__name__)


def run_full_pipeline(app):
    """
    Execute the full pipeline inside a Flask app context.
    Safe to call manually or from the scheduler.
    """
    with app.app_context():
        from app.models import get_db
        from app.collector import fetch_all_feeds
        from app.embedder  import embed_new_articles
        from app.clusterer import run_clustering
        from app.coverage  import run_coverage_analysis

        conn = get_db()

        logger.info("Pipeline starting: collect")
        inserted, skipped, failed = fetch_all_feeds(conn)
        logger.info("Collect done: +%d new, %d dup, %d failed", inserted, skipped, failed)

        logger.info("Pipeline: embed")
        embedded = embed_new_articles(conn)
        logger.info("Embed done: %d articles embedded", embedded)

        logger.info("Pipeline: cluster")
        clusters, assigned = run_clustering(conn)
        logger.info("Cluster done: %d clusters, %d articles assigned", clusters, assigned)

        logger.info("Pipeline: coverage analysis")
        analysed = run_coverage_analysis(conn)
        logger.info("Coverage done: %d clusters analysed", analysed)

        logger.info("Pipeline complete.")


def create_scheduler(app):
    """
    Create and start a BackgroundScheduler that runs the pipeline
    every PIPELINE_INTERVAL_HOURS hours.

    Returns the scheduler instance (already started).
    """
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError:
        logger.error("APScheduler not installed. pip install apscheduler")
        return None

    interval_hours = app.config.get('PIPELINE_INTERVAL_HOURS', 6)

    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(
        func=run_full_pipeline,
        args=[app],
        trigger=IntervalTrigger(hours=interval_hours),
        id='palladium_pipeline',
        name='News pipeline',
        replace_existing=True,
        misfire_grace_time=300,   # allow up to 5 min late start
    )

    logger.info(
        "Scheduler created: pipeline will run every %d hours.", interval_hours
    )
    return scheduler
