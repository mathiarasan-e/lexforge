"""LexForge — regulatory conflict intelligence.

The Flask application lives in a package so the engine, corpus, AI layer,
amendment simulator and HTTP layer can be tested and reasoned about separately.
"""

from __future__ import annotations

from flask import Flask

from .config import MAX_CONTENT_LENGTH
from .routes import bp
from .security import install_security


def create_app(test_config: dict | None = None) -> Flask:
    """Build the Flask app.

    ``test_config`` is merged last so tests can override limits without
    touching environment variables.
    """
    app = Flask(__name__)
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_CONTENT_LENGTH,
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)

    app.register_blueprint(bp)
    install_security(app)
    return app


__all__ = ["create_app"]
