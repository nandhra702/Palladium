"""
Gunicorn configuration for Render deployment.
"""
import os

bind      = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers   = 1
timeout   = 300    # 5 min — pipeline can take ~15 min but requests need less
loglevel  = "info"
accesslog = "-"
errorlog  = "-"
wsgi_app  = "run:app"
