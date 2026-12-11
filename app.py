"""
app.py – Flask application factory + entry point.

Usage:
    # Development
    python app.py

    # Production / flask CLI
    flask --app app run
"""

import os
from flask import Flask
from extensions import db, migrate
from routes import bp


def create_app(config: dict = None) -> Flask:
    """
    Application factory.  Pass a dict to override default config
    (useful for testing).
    """
    app = Flask(__name__)

    # ── Configuration ────────────────────────────────────────
    base_dir = os.path.abspath(os.path.dirname(__file__))
    app.config.setdefault(
        "SQLALCHEMY_DATABASE_URI",
        os.environ.get(
            "DATABASE_URL",
            f"sqlite:///{os.path.join(base_dir, 'pos.db')}",
        ),
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")

    if config:
        app.config.update(config)

    # ── Extensions ───────────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)

    # ── Blueprints ───────────────────────────────────────────
    app.register_blueprint(bp)

    # ── Auto-create tables + seed data on first run ──────────
    with app.app_context():
        db.create_all()
        _seed_defaults()

    return app


def _seed_defaults():
    """Insert the singleton ShopSetting row if the DB is brand-new."""
    from models import ShopSetting
    if ShopSetting.query.count() == 0:
        db.session.add(ShopSetting(default_shop_name="My Main Store"))
        db.session.commit()


# ── Dev server entry point ───────────────────────────────
app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
