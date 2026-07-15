"""
PALLADIUM — Flask application factory
"""
import os
from flask import Flask
from config import Config


def create_app(config=None):
    app = Flask(
        __name__,
        template_folder='../templates',
        static_folder='../static',
    )

    app.config.from_object(Config)

    if config:
        app.config.update(config)

    # Initialise database schema
    from app.models import init_db
    init_db(app)

    # Register routes blueprint
    from app.routes import bp
    app.register_blueprint(bp)

    # Make Python builtins available in templates
    app.jinja_env.globals.update(zip=zip)

    # Start scheduler only in production (not during dev reloader child or tests)
    if app.config.get('FLASK_ENV') == 'production':
        if os.environ.get('WERKZEUG_RUN_MAIN') != 'true':
            from app.scheduler import create_scheduler
            scheduler = create_scheduler(app)
            if scheduler:
                scheduler.start()

    return app
