"""
WSGI entry point.
The web process only serves HTTP — the pipeline runs as a separate cron job.
"""
from app import create_app

app = create_app()

if __name__ == '__main__':
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=app.config.get('DEBUG', False)
    )
