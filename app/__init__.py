"""
PALLADIUM — Flask application factory
"""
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

    # Jinja2 globals and filters
    app.jinja_env.globals.update(zip=zip)

    @app.template_filter('datefmt')
    def datefmt_filter(value):
        """Format a datetime object or ISO string to 'YYYY-MM-DD HH:MM'."""
        if not value:
            return ''
        if hasattr(value, 'strftime'):
            return value.strftime('%Y-%m-%d %H:%M')
        # String — slice and clean
        return str(value)[:16].replace('T', ' ')

    return app
