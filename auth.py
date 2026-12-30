"""
auth.py – Staff authentication (Flask-Login).
"""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from extensions import db
from models import User
from utils import get_lan_ip, normalize_name, safe_next_url

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("orders.index"))

    if request.method == "POST":
        username = normalize_name(request.form.get("username", ""))
        password = request.form.get("password", "")
        remember = request.form.get("remember") == "on"

        user = User.query.filter_by(normalized_username=username).first()
        if user and user.is_active and user.check_password(password):
            login_user(user, remember=remember)
            return redirect(safe_next_url(request.args.get("next")))
        flash("Invalid username or password.", "danger")

    lan_ip = get_lan_ip()
    lan_url = ""
    if lan_ip:
        port = str(request.environ.get("SERVER_PORT") or "5000")
        lan_url = (
            f"http://{lan_ip}" if port == "80" else f"http://{lan_ip}:{port}"
        )
    return render_template("login.html", lan_url=lan_url)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))
