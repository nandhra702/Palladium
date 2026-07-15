"""
Manual pipeline runner
----------------------
Run the full pipeline once from the command line:

    python -m app.pipeline

Useful for:
  - Local development (populate the DB before starting the server)
  - Debugging on Render via the Shell tab
  - Testing after adding new RSS feeds
"""
import logging
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s  %(levelname)-7s  %(message)s',
    datefmt='%H:%M:%S',
)

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import create_app
from app.scheduler import run_full_pipeline

if __name__ == '__main__':
    app = create_app()
    print("\nRunning full pipeline...\n")
    run_full_pipeline(app)
    print("\nDone.\n")
