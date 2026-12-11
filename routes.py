"""
routes.py – All Flask routes (page views + JSON API endpoints).

API contract
────────────
GET  /                          → POS main page (Jinja template)
GET  /history                   → Transaction history page (Jinja template)

GET  /api/items                 → list all inventory items
POST /api/item                  → add a new item          { name, purchase_price, stock }
PUT  /api/item/<id>             → edit name / purchase_price
DELETE /api/item/<id>           → delete (only if stock == 0)

POST /api/checkout              → process cart, update stock, create sale record
                                  body: { shop_name, cart: [{item_id, quantity, selling_price}] }

GET  /api/sales                 → paginated list of past sales
GET  /api/sale/<id>             → full sale + line items (for receipt regeneration)

GET  /api/shop/default          → { default_shop_name }
POST /api/shop/default          → update default shop name  { default_shop_name }
"""

import uuid
from datetime import datetime

from flask import Blueprint, jsonify, render_template, request

from extensions import db
from models import Item, Sale, SaleItem, ShopSetting

bp = Blueprint("main", __name__)

# ──────────────────────────────────────────────────────────
# Helper
# ──────────────────────────────────────────────────────────

def _get_or_create_shop() -> ShopSetting:
    """Return the singleton ShopSetting row, creating it if absent."""
    setting = ShopSetting.query.first()
    if not setting:
        setting = ShopSetting(default_shop_name="My Main Store")
        db.session.add(setting)
        db.session.commit()
    return setting


def _error(message: str, status: int = 400):
    return jsonify({"success": False, "error": message}), status


def _ok(data: dict, status: int = 200):
    return jsonify({"success": True, **data}), status


# ──────────────────────────────────────────────────────────
# Page routes
# ──────────────────────────────────────────────────────────

@bp.route("/")
def index():
    """Main POS page."""
    setting = _get_or_create_shop()
    return render_template("index.html", default_shop_name=setting.default_shop_name)


@bp.route("/history")
def history():
    """Transaction history page."""
    return render_template("history.html")


# ──────────────────────────────────────────────────────────
# Inventory API
# ──────────────────────────────────────────────────────────

@bp.route("/api/items", methods=["GET"])
def list_items():
    """Return all inventory items as JSON."""
    items = Item.query.order_by(Item.name).all()
    return _ok({"items": [i.to_dict() for i in items]})


@bp.route("/api/item", methods=["POST"])
def add_item():
    """
    Add a new inventory item.
    Body: { "name": str, "purchase_price": float, "stock": int }
    """
    data = request.get_json(silent=True) or {}

    name = (data.get("name") or "").strip()
    if not name:
        return _error("Item name is required.")

    try:
        purchase_price = float(data["purchase_price"])
        if purchase_price < 0:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return _error("purchase_price must be a non-negative number.")

    try:
        stock = int(data.get("stock", 0))
        if stock < 0:
            raise ValueError
    except (ValueError, TypeError):
        return _error("stock must be a non-negative integer.")

    item = Item(name=name, purchase_price=purchase_price, stock=stock)
    db.session.add(item)
    db.session.commit()
    return _ok({"item": item.to_dict()}, status=201)


@bp.route("/api/item/<int:item_id>", methods=["PUT"])
def edit_item(item_id):
    """
    Edit an item's name and/or purchase_price.
    Stock is intentionally NOT editable here – it changes via sales/purchases.
    Body: { "name"?: str, "purchase_price"?: float, "stock_adjust"?: int }
    """
    item = Item.query.get(item_id)
    if not item:
        return _error("Item not found.", 404)

    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = data["name"].strip()
        if not name:
            return _error("Name cannot be empty.")
        item.name = name

    if "purchase_price" in data:
        try:
            pp = float(data["purchase_price"])
            if pp < 0:
                raise ValueError
            item.purchase_price = pp
        except (ValueError, TypeError):
            return _error("purchase_price must be a non-negative number.")

    # Optional: manual stock adjustment (e.g., restocking)
    if "stock_adjust" in data:
        try:
            adj = int(data["stock_adjust"])
        except (ValueError, TypeError):
            return _error("stock_adjust must be an integer.")
        new_stock = item.stock + adj
        if new_stock < 0:
            return _error(f"Cannot reduce stock below 0 (current: {item.stock}).")
        item.stock = new_stock

    db.session.commit()
    return _ok({"item": item.to_dict()})


@bp.route("/api/item/<int:item_id>", methods=["DELETE"])
def delete_item(item_id):
    """
    Delete an item. Rejected if stock > 0 to prevent data loss.
    """
    item = Item.query.get(item_id)
    if not item:
        return _error("Item not found.", 404)
    if item.stock > 0:
        return _error(
            f"Cannot delete '{item.name}': stock is {item.stock}. "
            "Sell or manually adjust stock to 0 first."
        )
    db.session.delete(item)
    db.session.commit()
    return _ok({"message": f"Item '{item.name}' deleted."})


# ──────────────────────────────────────────────────────────
# Checkout API
# ──────────────────────────────────────────────────────────

@bp.route("/api/checkout", methods=["POST"])
def checkout():
    """
    Process a sale.

    Body:
    {
        "shop_name": "Store Name",
        "cart": [
            { "item_id": 1, "quantity": 2, "selling_price": 9.99 },
            ...
        ]
    }

    Returns: { sale_id, transaction_id, total_amount, timestamp, shop_name, items }
    """
    data = request.get_json(silent=True) or {}
    cart = data.get("cart", [])
    shop_name = (data.get("shop_name") or "").strip()

    if not cart:
        return _error("Cart is empty.")
    if not shop_name:
        return _error("Shop name is required.")

    # Validate all cart lines BEFORE touching stock (all-or-nothing)
    validated = []
    for line in cart:
        try:
            item_id = int(line["item_id"])
            qty = int(line["quantity"])
            sell_price = float(line["selling_price"])
        except (KeyError, ValueError, TypeError):
            return _error("Each cart line needs item_id (int), quantity (int), selling_price (float).")

        if qty <= 0:
            return _error("Quantity must be at least 1.")
        if sell_price < 0:
            return _error("Selling price cannot be negative.")

        item = Item.query.with_for_update().get(item_id)   # row-level lock
        if not item:
            return _error(f"Item id={item_id} not found.")
        if item.stock < qty:
            return _error(
                f"Insufficient stock for '{item.name}': "
                f"requested {qty}, available {item.stock}."
            )
        validated.append((item, qty, sell_price))

    # All good – apply changes inside a single transaction
    total = 0.0
    sale_items_data = []

    # Generate a short human-readable transaction ID
    tx_id = "TXN-" + datetime.utcnow().strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:4].upper()

    sale = Sale(
        transaction_id=tx_id,
        shop_name=shop_name,
        total_amount=0.0,   # updated below
    )
    db.session.add(sale)
    db.session.flush()  # get sale.id without committing

    for item, qty, sell_price in validated:
        line_total = round(qty * sell_price, 2)
        total += line_total
        item.stock -= qty

        si = SaleItem(
            sale_id=sale.id,
            item_name=item.name,
            quantity=qty,
            selling_price=sell_price,
            line_total=line_total,
        )
        db.session.add(si)
        sale_items_data.append(si)

    sale.total_amount = round(total, 2)
    db.session.commit()

    # Refresh to get all relationships populated
    db.session.refresh(sale)
    return _ok({"sale": sale.to_dict(include_items=True)}, status=201)


# ──────────────────────────────────────────────────────────
# Sales history API
# ──────────────────────────────────────────────────────────

@bp.route("/api/sales", methods=["GET"])
def list_sales():
    """Return all past sales, newest first. Supports ?limit=N&offset=M."""
    try:
        limit = min(int(request.args.get("limit", 100)), 500)
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return _error("limit and offset must be integers.")

    total_count = Sale.query.count()
    sales = (
        Sale.query.order_by(Sale.timestamp.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return _ok({
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "sales": [s.to_dict() for s in sales],
    })


@bp.route("/api/sale/<int:sale_id>", methods=["GET"])
def get_sale(sale_id):
    """Return a single sale with all its line items."""
    sale = Sale.query.get(sale_id)
    if not sale:
        return _error("Sale not found.", 404)
    return _ok({"sale": sale.to_dict(include_items=True)})


# ──────────────────────────────────────────────────────────
# Shop settings API
# ──────────────────────────────────────────────────────────

@bp.route("/api/shop/default", methods=["GET"])
def get_default_shop():
    setting = _get_or_create_shop()
    return _ok({"default_shop_name": setting.default_shop_name})


@bp.route("/api/shop/default", methods=["POST"])
def update_default_shop():
    """Body: { "default_shop_name": "New Name" }"""
    data = request.get_json(silent=True) or {}
    name = (data.get("default_shop_name") or "").strip()
    if not name:
        return _error("default_shop_name cannot be empty.")
    setting = _get_or_create_shop()
    setting.default_shop_name = name
    db.session.commit()
    return _ok({"default_shop_name": setting.default_shop_name})
