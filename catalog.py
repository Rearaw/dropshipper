"""
catalog.py – Item catalog + supplier directory (pages, forms and JSON APIs).

Suppliers drive the dropshipping flow: every catalog item can carry a default
supplier, and while typing a new item the UI asks /api/suppliers/suggest which
recorded suppliers have supplied similar items.
"""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from flask import (
    Blueprint, Response, abort, flash, jsonify, redirect, render_template, request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import or_

from extensions import db
from models import Approval, Item, Order, OrderLine, Supplier
from utils import (
    ValidationError, clean_name, normalize_name, role_required, to_decimal,
    to_optional_decimal,
)

bp = Blueprint("catalog", __name__)


# ══════════════════════════════════════════════════════════════
# Serialisers
# ══════════════════════════════════════════════════════════════

def _item_json(item: Item) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "supplier_id": item.supplier_id,
        "supplier_name": item.supplier.name if item.supplier else None,
        "cost_price": str(item.cost_price or 0),
        "last_sale_price": str(item.last_sale_price) if item.last_sale_price is not None else None,
        "is_loss": item.is_loss,
    }


def _supplier_json(supplier: Supplier) -> dict:
    return {
        "id": supplier.id,
        "name": supplier.name,
        "category": supplier.category,
        "contact_person": supplier.contact_person,
        "phone": supplier.phone,
        "email": supplier.email,
        "payment_methods": supplier.payment_methods,
        "payment_instructions": supplier.payment_instructions,
    }


# ══════════════════════════════════════════════════════════════
# Service functions (shared by forms + JSON APIs)
# ══════════════════════════════════════════════════════════════

def save_item(item, *, name, supplier_id, cost_price, last_sale_price) -> Item:
    display_name = clean_name(name)
    if not display_name:
        raise ValidationError("Item name is required.")
    normalized = normalize_name(display_name)

    clash = Item.query.filter(
        Item.normalized_name == normalized,
        Item.id != (item.id if item else 0),
    ).first()
    if clash:
        raise ValidationError(f"An item named '{clash.name}' already exists.")

    supplier = None
    if supplier_id not in (None, "", "0"):
        try:
            supplier = db.session.get(Supplier, int(supplier_id))
        except (TypeError, ValueError):
            supplier = None
        if supplier is None:
            raise ValidationError("The selected supplier no longer exists.")

    cost = to_decimal(cost_price, "Cost price")
    if cost < 0:
        raise ValidationError("Cost price cannot be negative.")
    sale = to_optional_decimal(last_sale_price, "Last sale price")

    if item is None:
        item = Item(normalized_name=normalized)
        db.session.add(item)
    item.name = display_name
    item.normalized_name = normalized
    item.supplier = supplier
    item.cost_price = cost
    item.last_sale_price = sale
    db.session.commit()
    return item


def save_supplier(
    supplier,
    *,
    name,
    payment_instructions,
    category="",
    contact_person="",
    phone="",
    email="",
    payment_methods="",
) -> Supplier:
    display_name = clean_name(name)
    if not display_name:
        raise ValidationError("Supplier name is required.")
    normalized = normalize_name(display_name)

    clash = Supplier.query.filter(
        Supplier.normalized_name == normalized,
        Supplier.id != (supplier.id if supplier else 0),
    ).first()
    if clash:
        raise ValidationError(f"A supplier named '{clash.name}' already exists.")

    if supplier is None:
        supplier = Supplier(normalized_name=normalized)
        db.session.add(supplier)
    supplier.name = display_name
    supplier.normalized_name = normalized
    supplier.category = clean_name(category)
    supplier.contact_person = clean_name(contact_person)
    supplier.phone = clean_name(phone)
    supplier.email = clean_name(email)
    supplier.payment_methods = clean_name(payment_methods)
    supplier.payment_instructions = (payment_instructions or "").strip()
    db.session.commit()
    return supplier


# ══════════════════════════════════════════════════════════════
# Catalog page + forms
# ══════════════════════════════════════════════════════════════

@bp.route("/catalog")
@login_required
def items_page():
    items = Item.query.order_by(Item.name).all()
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return render_template("items.html", items=items, suppliers=suppliers)


@bp.route("/catalog/items/<int:item_id>/records")
@login_required
def item_records(item_id):
    item = db.session.get(Item, item_id)
    if item is None:
        abort(404)

    view = request.args.get("view", "sold")
    if view not in ("sold", "pending", "all"):
        view = "sold"

    base_query = (
        OrderLine.query
        .join(Order, OrderLine.order_id == Order.id)
        .filter(OrderLine.item_id == item.id)
    )
    if not current_user.is_admin:
        base_query = base_query.filter(Order.created_by_id == current_user.id)

    sold_query = (
        base_query
        .join(Approval, OrderLine.approval_id == Approval.id)
        .filter(
            OrderLine.status == OrderLine.STATUS_APPROVED,
            Approval.status == Approval.STATUS_ACTIVE,
        )
    )
    sold_lines = (
        sold_query
        .order_by(Approval.approved_at.desc(), OrderLine.id.desc())
        .all()
    )

    units_sold = sum(
        (Decimal(str(line.quantity or 0)) for line in sold_lines),
        Decimal("0"),
    )
    revenue = sum((line.line_total for line in sold_lines), Decimal("0.00"))
    cost = sum((line.line_cost for line in sold_lines), Decimal("0.00"))
    profit = sum((line.line_profit for line in sold_lines), Decimal("0.00"))
    average_sale = (
        (revenue / units_sold).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if units_sold
        else Decimal("0.00")
    )
    order_count = len({line.order_id for line in sold_lines})
    last_sold = max(
        (line.approval.approved_at for line in sold_lines if line.approval),
        default=None,
    )

    pending_filter = (
        OrderLine.status == OrderLine.STATUS_PENDING,
        Order.status != Order.STATUS_CANCELLED,
    )
    if view == "sold":
        list_query = sold_query
    elif view == "pending":
        list_query = base_query.filter(*pending_filter)
    else:
        list_query = base_query.filter(OrderLine.status != OrderLine.STATUS_CANCELLED)

    page = request.args.get("page", 1, type=int)
    pagination = list_query.order_by(OrderLine.id.desc()).paginate(
        page=page, per_page=25, error_out=False
    )
    pending_count = base_query.filter(*pending_filter).count()
    views = {
        "sold": {"label": "Sold", "count": len(sold_lines)},
        "pending": {"label": "Pending", "count": pending_count},
        "all": {"label": "All records", "count": len(sold_lines) + pending_count},
    }
    return render_template(
        "item_records.html",
        item=item,
        records=pagination.items,
        pagination=pagination,
        view=view,
        views=views,
        units_sold=units_sold,
        revenue=revenue,
        cost=cost,
        profit=profit,
        average_sale=average_sale,
        order_count=order_count,
        last_sold=last_sold,
    )


# ── CSV export ──────────────────────────────────────────────

@bp.route("/catalog/export.csv")
@login_required
def export_items_csv():
    items = Item.query.order_by(Item.name).all()
    output = io.StringIO()
    output.write("\ufeff")  # BOM so Excel opens the file as UTF-8.
    writer = csv.writer(output)
    writer.writerow(["name", "supplier", "cost_price", "last_sale_price"])
    for item in items:
        writer.writerow(
            [
                item.name,
                item.supplier.name if item.supplier else "",
                f"{item.cost_price:.2f}",
                f"{item.last_sale_price:.2f}" if item.last_sale_price is not None else "",
            ]
        )
    filename = f"catalog-items-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@bp.route("/catalog/items/save", methods=["POST"])
@login_required
def save_item_form():
    item_id = request.form.get("item_id")
    item = None
    if item_id:
        item = db.session.get(Item, _safe_int(item_id))
        if item is None:
            abort(404)
    try:
        saved = save_item(
            item,
            name=request.form.get("name"),
            supplier_id=request.form.get("supplier_id"),
            cost_price=request.form.get("cost_price"),
            last_sale_price=request.form.get("last_sale_price"),
        )
        flash(f"Item '{saved.name}' saved.", "success")
    except ValidationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("catalog.items_page"))


@bp.route("/catalog/items/<int:item_id>/delete", methods=["POST"])
@role_required("admin")
def delete_item(item_id):
    item = db.session.get(Item, item_id)
    if item is None:
        abort(404)

    pending_uses = OrderLine.query.filter_by(
        item_id=item.id, status=OrderLine.STATUS_PENDING
    ).count()
    if pending_uses:
        flash(
            f"Cannot delete '{item.name}': it is on {pending_uses} pending order line(s). "
            "Remove it from those drafts first.",
            "warning",
        )
        return redirect(url_for("catalog.items_page"))

    # Historical order lines keep their name/cost snapshots.
    OrderLine.query.filter_by(item_id=item.id).update({OrderLine.item_id: None})
    db.session.delete(item)
    db.session.commit()
    flash(f"Item '{item.name}' deleted. Historical order lines were preserved.", "info")
    return redirect(url_for("catalog.items_page"))


# ══════════════════════════════════════════════════════════════
# Supplier pages + forms
# ══════════════════════════════════════════════════════════════

@bp.route("/suppliers")
@login_required
def suppliers_page():
    suppliers = Supplier.query.order_by(Supplier.name).all()
    return render_template("suppliers.html", suppliers=suppliers)


@bp.route("/suppliers/save", methods=["POST"])
@login_required
def save_supplier_form():
    supplier_id = request.form.get("supplier_id")
    supplier = None
    if supplier_id:
        supplier = db.session.get(Supplier, _safe_int(supplier_id))
        if supplier is None:
            abort(404)
    try:
        saved = save_supplier(
            supplier,
            name=request.form.get("name"),
            category=request.form.get("category"),
            contact_person=request.form.get("contact_person"),
            phone=request.form.get("phone"),
            email=request.form.get("email"),
            payment_methods=request.form.get("payment_methods"),
            payment_instructions=request.form.get("payment_instructions"),
        )
        flash(f"Supplier '{saved.name}' saved.", "success")
    except ValidationError as exc:
        flash(str(exc), "danger")
    return redirect(url_for("catalog.suppliers_page"))


@bp.route("/suppliers/<int:supplier_id>/delete", methods=["POST"])
@role_required("admin")
def delete_supplier(supplier_id):
    supplier = db.session.get(Supplier, supplier_id)
    if supplier is None:
        abort(404)
    Item.query.filter_by(supplier_id=supplier.id).update({Item.supplier_id: None})
    OrderLine.query.filter_by(supplier_id=supplier.id).update({OrderLine.supplier_id: None})
    db.session.delete(supplier)
    db.session.commit()
    flash(
        f"Supplier '{supplier.name}' deleted. Historical lines keep the supplier name snapshot.",
        "info",
    )
    return redirect(url_for("catalog.suppliers_page"))


# ══════════════════════════════════════════════════════════════
# JSON APIs – used by the order builder
# ══════════════════════════════════════════════════════════════

@bp.route("/api/items", methods=["GET"])
@login_required
def api_search_items():
    term = normalize_name(request.args.get("q", ""))
    query = Item.query
    if term:
        query = query.filter(Item.normalized_name.contains(term))
    items = query.order_by(Item.name).limit(12).all()
    return jsonify({"success": True, "items": [_item_json(i) for i in items]})


@bp.route("/api/items", methods=["POST"])
@login_required
def api_create_item():
    data = request.get_json(silent=True) or {}
    try:
        item = save_item(
            None,
            name=data.get("name"),
            supplier_id=data.get("supplier_id"),
            cost_price=data.get("cost_price"),
            last_sale_price=data.get("last_sale_price"),
        )
    except ValidationError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "item": _item_json(item)}), 201


@bp.route("/api/suppliers", methods=["GET"])
@login_required
def api_search_suppliers():
    term = normalize_name(request.args.get("q", ""))
    query = Supplier.query
    if term:
        query = query.filter(Supplier.normalized_name.contains(term))
    suppliers = query.order_by(Supplier.name).limit(50).all()
    return jsonify({"success": True, "suppliers": [_supplier_json(s) for s in suppliers]})


@bp.route("/api/suppliers", methods=["POST"])
@login_required
def api_create_supplier():
    data = request.get_json(silent=True) or {}
    try:
        supplier = save_supplier(
            None,
            name=data.get("name"),
            category=data.get("category"),
            contact_person=data.get("contact_person"),
            phone=data.get("phone"),
            email=data.get("email"),
            payment_methods=data.get("payment_methods"),
            payment_instructions=data.get("payment_instructions"),
        )
    except ValidationError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "supplier": _supplier_json(supplier)}), 201


@bp.route("/api/suppliers/suggest")
@login_required
def api_supplier_suggestions():
    """
    Suggest recorded suppliers (and similar catalog items) for a typed item
    name, based on item names that already exist in the catalog.
    """
    raw = clean_name(request.args.get("item_name", ""))
    words = [w for w in re.findall(r"[a-z0-9]+", raw.lower()) if len(w) >= 3][:4]

    items = []
    if words:
        items = (
            Item.query.filter(or_(*[Item.normalized_name.contains(w) for w in words]))
            .order_by(Item.name)
            .limit(40)
            .all()
        )
    elif raw:
        items = (
            Item.query.filter(Item.normalized_name.contains(raw.lower()))
            .order_by(Item.name)
            .limit(40)
            .all()
        )

    suppliers = {}
    for item in items:
        if item.supplier is None:
            continue
        entry = suppliers.setdefault(
            item.supplier.id,
            {
                "id": item.supplier.id,
                "name": item.supplier.name,
                "payment_instructions": item.supplier.payment_instructions,
                "matched_items": [],
            },
        )
        if item.name not in entry["matched_items"] and len(entry["matched_items"]) < 5:
            entry["matched_items"].append(item.name)

    return jsonify(
        {
            "success": True,
            "suppliers": list(suppliers.values()),
            "items": [_item_json(i) for i in items[:8]],
        }
    )


def _safe_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        abort(404)
