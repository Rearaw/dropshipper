"""
utils.py – Shared helpers: validation, money handling, permissions, Jinja helpers.
"""
import re
import socket
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps
from ipaddress import ip_address

from flask import abort, current_app, flash, url_for
from flask_login import current_user, login_required

CENTS = Decimal("0.01")
QUANTITY_STEP = Decimal("0.001")


class ValidationError(Exception):
    """Raised for user-facing validation problems."""


# ── Text helpers ────────────────────────────────────────────

def clean_name(value) -> str:
    """Trim and collapse internal whitespace."""
    return re.sub(r"\s+", " ", (value or "").strip())


def normalize_name(value) -> str:
    """Case-insensitive key used for unique names and search."""
    return clean_name(value).lower()


# ── Network helper ──────────────────────────────────────────

def get_lan_ip():
    """Best-effort non-loopback IPv4 address for sharing the app on a LAN."""
    candidates = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(0.25)
        sock.connect(("8.8.8.8", 80))
        candidates.append(sock.getsockname()[0])
    except OSError:
        pass
    finally:
        sock.close()

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            candidates.append(info[4][0])
        candidates.append(socket.gethostbyname(hostname))
    except OSError:
        pass

    for candidate in candidates:
        try:
            address = ip_address(candidate)
        except ValueError:
            continue
        if (
            address.version == 4
            and not address.is_loopback
            and not address.is_unspecified
            and not address.is_link_local
        ):
            return candidate
    return None


# ── Numeric helpers ─────────────────────────────────────────

def to_decimal(value, field: str = "Amount", default=None) -> Decimal:
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is None:
            raise ValidationError(f"{field} is required.")
        value = default
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} must be a number.")
    if not number.is_finite():
        raise ValidationError(f"{field} must be a number.")
    return number.quantize(CENTS, rounding=ROUND_HALF_UP)


def to_optional_decimal(value, field: str = "Amount"):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    number = to_decimal(value, field)
    if number < 0:
        raise ValidationError(f"{field} cannot be negative.")
    return number


def to_int(value, field: str = "Value", minimum: int = 0) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a whole number.")
    if number < minimum:
        raise ValidationError(f"{field} must be at least {minimum}.")
    return number


def to_quantity(value, field: str = "Quantity", default=None) -> float:
    """Parse a positive quantity, allowing fractional amounts such as 0.5."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is None:
            raise ValidationError(f"{field} is required.")
        value = default
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError(f"{field} must be a number.")
    if not number.is_finite():
        raise ValidationError(f"{field} must be a number.")
    number = number.quantize(QUANTITY_STEP, rounding=ROUND_HALF_UP)
    if number <= 0:
        raise ValidationError(f"{field} must be greater than 0.")
    return float(number)


# ── Permanent record identifiers ────────────────────────────

def new_number(prefix: str) -> str:
    """Human-readable unique document number, e.g. ORD-20260101-A1B2C3."""
    import secrets
    from datetime import datetime

    stamp = datetime.now().strftime("%Y%m%d")
    return f"{prefix}-{stamp}-{secrets.token_hex(3).upper()}"


# ── Permissions ─────────────────────────────────────────────

def can_manage_order(order) -> bool:
    return bool(
        current_user.is_authenticated
        and (current_user.is_admin or order.created_by_id == current_user.id)
    )


def require_order_access(order) -> None:
    if not can_manage_order(order):
        abort(403)


def role_required(*roles):
    """Restrict a view to the given roles (also requires login)."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles:
                flash("You do not have permission to do that.", "danger")
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def safe_next_url(target: str, fallback_endpoint: str = "orders.index") -> str:
    """Only allow same-site relative redirects."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for(fallback_endpoint)


# ── Presentation helpers ────────────────────────────────────

def money(value, symbol: str = None) -> str:
    symbol = symbol if symbol is not None else current_app.config.get("CURRENCY_SYMBOL", "KSh")
    symbol = (symbol or "").strip()
    prefix = f"{symbol} " if symbol else ""
    try:
        number = Decimal(str(value or 0)).quantize(CENTS)
    except (InvalidOperation, ValueError):
        number = Decimal("0.00")
    return f"{prefix}{number:,.2f}"


def quantity(value) -> str:
    """Display a quantity without unnecessary trailing zeros (1, 0.5, 1.25)."""
    try:
        number = Decimal(str(value if value is not None else 0)).quantize(
            QUANTITY_STEP, rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, ValueError):
        return "0"
    if not number.is_finite():
        return "0"
    if number == number.to_integral_value():
        return str(int(number))
    return format(number.normalize(), "f")


ORDER_STATUS_META = {
    "draft": {"label": "Draft / quote", "css": "secondary"},
    "partial": {"label": "Partially paid", "css": "warning"},
    "approved": {"label": "Approved / paid", "css": "success"},
    "cancelled": {"label": "Cancelled", "css": "dark"},
}

LINE_STATUS_META = {
    "pending": {"label": "Pending", "css": "secondary"},
    "approved": {"label": "Approved", "css": "success"},
    "cancelled": {"label": "Cancelled", "css": "dark"},
}


def status_meta(status: str) -> dict:
    return ORDER_STATUS_META.get(status, {"label": status.title(), "css": "secondary"})


def line_status_meta(status: str) -> dict:
    return LINE_STATUS_META.get(status, {"label": status.title(), "css": "secondary"})
