"""
admin.py – Staff accounts and business settings (administrator only).
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from extensions import db
from models import BusinessSetting, User
from utils import ValidationError, clean_name, normalize_name, role_required

bp = Blueprint("admin", __name__)


def _admin_count(exclude_id=None):
    query = User.query.filter_by(role=User.ROLE_ADMIN, is_active=True)
    if exclude_id is not None:
        query = query.filter(User.id != exclude_id)
    return query.count()


@bp.route("/users")
@role_required("admin")
def users():
    return render_template(
        "users.html",
        users=User.query.order_by(User.full_name, User.username).all(),
        roles=User.ROLE_LABELS,
    )


@bp.route("/users/create", methods=["POST"])
@role_required("admin")
def create_user():
    username = clean_name(request.form.get("username"))
    normalized = normalize_name(username)
    password = request.form.get("password") or ""
    full_name = clean_name(request.form.get("full_name"))
    role = request.form.get("role", User.ROLE_CASHIER)
    is_active = request.form.get("is_active") == "on"

    try:
        if not username:
            raise ValidationError("Username is required.")
        if User.query.filter_by(normalized_username=normalized).first():
            raise ValidationError("That username is already taken.")
        if len(password) < 6:
            raise ValidationError("Password must be at least 6 characters.")
        if role not in User.ROLES:
            raise ValidationError("Invalid role.")

        user = User(
            username=username,
            normalized_username=normalized,
            full_name=full_name,
            role=role,
            is_active=is_active,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"User '{user.username}' created.", "success")
    except ValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")

    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/update", methods=["POST"])
@role_required("admin")
def update_user(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)

    username = clean_name(request.form.get("username"))
    normalized = normalize_name(username)
    full_name = clean_name(request.form.get("full_name"))
    role = request.form.get("role", user.role)
    is_active = request.form.get("is_active") == "on"
    new_password = request.form.get("password") or ""

    try:
        if not username:
            raise ValidationError("Username is required.")
        clash = User.query.filter(
            User.normalized_username == normalized, User.id != user.id
        ).first()
        if clash:
            raise ValidationError("That username is already taken.")
        if role not in User.ROLES:
            raise ValidationError("Invalid role.")

        if user.id == current_user.id:
            if not is_active:
                raise ValidationError("You cannot deactivate your own account.")
            if role != User.ROLE_ADMIN:
                raise ValidationError("You cannot remove your own administrator role.")

        removing_admin = (
            user.role == User.ROLE_ADMIN
            and (role != User.ROLE_ADMIN or not is_active)
        )
        if removing_admin and _admin_count(exclude_id=user.id) == 0:
            raise ValidationError("At least one active administrator is required.")

        if new_password and len(new_password) < 6:
            raise ValidationError("The new password must be at least 6 characters.")

        user.username = username
        user.normalized_username = normalized
        user.full_name = full_name
        user.role = role
        user.is_active = is_active
        if new_password:
            user.set_password(new_password)
        db.session.commit()
        flash(f"User '{user.username}' updated.", "success")
    except ValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")

    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/delete", methods=["POST"])
@role_required("admin")
def delete_user(user_id):
    user = db.session.get(User, user_id)
    if user is None:
        abort(404)
    if user.id == current_user.id:
        flash("You cannot delete your own account.", "danger")
        return redirect(url_for("admin.users"))
    if user.orders:
        flash(
            "This user has orders. Deactivate the account instead of deleting it.",
            "warning",
        )
        return redirect(url_for("admin.users"))
    if user.role == User.ROLE_ADMIN and _admin_count(exclude_id=user.id) == 0:
        flash("At least one active administrator is required.", "danger")
        return redirect(url_for("admin.users"))

    db.session.delete(user)
    db.session.commit()
    flash(f"User '{user.username}' deleted.", "info")
    return redirect(url_for("admin.users"))


@bp.route("/settings", methods=["GET", "POST"])
@role_required("admin")
def settings():
    setting = BusinessSetting.get()

    if request.method == "POST":
        name = clean_name(request.form.get("business_name"))
        if not name:
            flash("Business name is required.", "danger")
        else:
            setting.business_name = name
            setting.payment_instructions = (request.form.get("payment_instructions") or "").strip()
            db.session.commit()
            flash("Business settings saved.", "success")
            return redirect(url_for("admin.settings"))

    return render_template("settings.html", setting=setting)
