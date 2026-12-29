"""
app.py – Flask application factory + entry point.
"""
import mimetypes
import os
import socket

from dotenv import load_dotenv
from flask import Flask, render_template

from extensions import db, login_manager, migrate

load_dotenv()
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")


def create_app(config: dict = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    # ── Configuration ────────────────────────────────────────
    app.config.setdefault(
        "SQLALCHEMY_DATABASE_URI",
        os.environ.get(
            "DATABASE_URL",
            f"sqlite:///{os.path.join(app.instance_path, 'simpos.db')}",
        ),
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-me-in-production")
    app.config["CURRENCY_SYMBOL"] = os.environ.get("CURRENCY_SYMBOL", "KSh")
    app.config["DOCUMENTS_DIR"] = os.environ.get(
        "DOCUMENTS_DIR", os.path.join(app.instance_path, "documents")
    )
    app.config["BRANDING_DIR"] = os.environ.get(
        "BRANDING_DIR", os.path.join(app.instance_path, "branding")
    )

    if config:
        app.config.update(config)

    os.makedirs(app.config["DOCUMENTS_DIR"], exist_ok=True)
    os.makedirs(app.config["BRANDING_DIR"], exist_ok=True)

    # ── Extensions ───────────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)

    # ── Blueprints ───────────────────────────────────────────
    from admin import bp as admin_bp
    from auth import bp as auth_bp
    from catalog import bp as catalog_bp
    from orders import bp as orders_bp
    from reports import bp as reports_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(catalog_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(admin_bp)

    # ── Jinja helpers ────────────────────────────────────────
    from utils import line_status_meta, money, quantity, status_meta

    app.jinja_env.filters["money"] = money
    app.jinja_env.filters["quantity"] = quantity
    app.jinja_env.globals["status_meta"] = status_meta
    app.jinja_env.globals["line_status_meta"] = line_status_meta

    @app.context_processor
    def inject_globals():
        from models import BusinessSetting

        setting = db.session.get(BusinessSetting, 1)
        return {
            "business_name": setting.business_name if setting else "SimPOS",
            "business_tagline": setting.tagline if setting else "",
            "currency_symbol": app.config["CURRENCY_SYMBOL"],
        }

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="The page or record you requested was not found."), 404

    # ── Database + seed ──────────────────────────────────────
    with app.app_context():
        db.create_all()
        _ensure_schema()
        _seed_defaults(app)

    return app


def _ensure_schema() -> None:
    """
    Add columns introduced after the first release.

    The app intentionally keeps a tiny, dependency-free upgrade path for
    SQLite/Termux instead of requiring a migration command on the phone.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    additions = {
        "business_setting": {
            "address": "TEXT NOT NULL DEFAULT ''",
            "phone": "VARCHAR(50) NOT NULL DEFAULT ''",
            "email": "VARCHAR(120) NOT NULL DEFAULT ''",
            "website": "VARCHAR(120) NOT NULL DEFAULT ''",
            "kra_pin": "VARCHAR(50) NOT NULL DEFAULT ''",
            "vat_number": "VARCHAR(50) NOT NULL DEFAULT ''",
            "logo_filename": "VARCHAR(255) NOT NULL DEFAULT ''",
            "receipt_footer": "TEXT NOT NULL DEFAULT ''",
            "tagline": "VARCHAR(200) NOT NULL DEFAULT ''",
        },
        "supplier": {
            "category": "VARCHAR(150) NOT NULL DEFAULT ''",
            "contact_person": "VARCHAR(120) NOT NULL DEFAULT ''",
            "phone": "VARCHAR(50) NOT NULL DEFAULT ''",
            "email": "VARCHAR(120) NOT NULL DEFAULT ''",
            "payment_methods": "VARCHAR(200) NOT NULL DEFAULT ''",
        },
    }
    for table, columns in additions.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column, ddl in columns.items():
            if column in existing:
                continue
            db.session.execute(
                text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            )
    db.session.commit()


def _seed_defaults(app: Flask) -> None:
    """Create the business settings row and the first admin account."""
    from models import BusinessSetting, User
    from utils import normalize_name

    setting = db.session.get(BusinessSetting, 1)
    if setting is None:
        db.session.add(
            BusinessSetting(
                id=1,
                business_name="My Business",
                payment_instructions=(
                    "Pay by bank transfer or mobile money. "
                    "Please use the order number as the payment reference."
                ),
            )
        )
        db.session.commit()

    if User.query.count() == 0:
        username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
        password = os.environ.get("ADMIN_PASSWORD", "admin123")
        admin = User(
            username=username,
            normalized_username=normalize_name(username),
            full_name="Administrator",
            role=User.ROLE_ADMIN,
            is_active=True,
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        app.logger.warning(
            "Created the first administrator '%s'. Change its password after signing in.",
            username,
        )


@login_manager.user_loader
def load_user(user_id):
    from models import User

    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


# ── Dev server entry point ───────────────────────────────
app = create_app()

def _lan_ip():
    """Best-effort local network address, useful on Termux."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


if __name__ == "__main__":
    debug = os.environ.get("FLASK_ENV", "development") != "production"
    lan_ip = _lan_ip()
    print("SimPOS is running at:")
    print("  Local:   http://127.0.0.1:5000")
    if lan_ip:
        print(f"  Network: http://{lan_ip}:5000")
    if debug:
        print("  Warning: debug mode is on. Set FLASK_ENV=production before sharing on a network.")
    app.run(debug=debug, host="0.0.0.0", port=5000)
