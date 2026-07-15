"""
Gunicorn configuration for Render deployment.

The `on_starting` hook runs once in the master process before any workers
are forked. This is the correct place to run a startup pipeline — it
executes exactly once per deploy, is not subject to worker timeouts, and
completes before the app starts serving traffic.
"""
import os

# ── Server config ──────────────────────────────────────────────────────────────
bind    = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = 1
timeout = 120
loglevel = "info"
accesslog = "-"
errorlog  = "-"

# Explicit wsgi app reference — avoids ambiguity with the app/ package folder
wsgi_app = "run:app"


# ── Startup pipeline ───────────────────────────────────────────────────────────

def on_starting(server):
    """
    Runs once in the gunicorn master process when the server starts.
    Populates the database before any worker begins serving requests.
    """
    if os.environ.get('FLASK_ENV') != 'production':
        return

    server.log.info("=== Running startup pipeline ===")

    try:
        # Import here so gunicorn doesn't need the full app at config-parse time
        from app import create_app
        from app.scheduler import run_full_pipeline

        app = create_app()
        run_full_pipeline(app)
        server.log.info("=== Startup pipeline complete ===")

    except Exception as e:
        # Don't crash the server if pipeline fails — app still starts,
        # dashboard shows empty state, scheduler will retry in 6 hours
        server.log.error("=== Startup pipeline failed: %s ===", e)
