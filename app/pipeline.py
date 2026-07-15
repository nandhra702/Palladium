"""
Manual pipeline runner
----------------------
Run the full pipeline once:

    python -m app.pipeline

Used by GitHub Actions and local development.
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
