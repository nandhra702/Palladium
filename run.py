"""
Entry point for local development and production server.
In production, kicks off the pipeline in a background thread on startup.
"""
import os
import threading
import logging
from app import create_app

logger = logging.getLogger(__name__)

app = create_app()


def _run_pipeline_once():
    """Run the full pipeline in a background thread on startup."""
    import time
    # Small delay to let gunicorn fully start before the heavy work begins
    time.sleep(5)
    try:
        from app.scheduler import run_full_pipeline
        logger.info("Startup pipeline: beginning...")
        run_full_pipeline(app)
        logger.info("Startup pipeline: complete.")
    except Exception as e:
        logger.error("Startup pipeline failed: %s", e, exc_info=True)


if os.environ.get('FLASK_ENV') == 'production':
    t = threading.Thread(target=_run_pipeline_once, daemon=True, name='startup-pipeline')
    t.start()


if __name__ == '__main__':
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=app.config.get('DEBUG', False)
    )
