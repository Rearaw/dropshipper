"""
orders.py – Order builder, approvals, receipts, supplier payments.

Lifecycle
─────────
DRAFT ──(approve selected lines)──► PARTIAL / APPROVED
  │                                     │
  └──(cancel)──► CANCELLED              └──(admin void approval)──► DRAFT again

Approving lines records the customer payment (approval = paid) and generates
three immutable PDFs: the A4 customer receipt, the 80 mm thermal receipt and
the internal dealer/supplier report with the profit summary. Supplier payments
are tracked per line and are independent of the customer payment. Draft orders
can also generate an on-demand A4 or thermal quotation/proforma.
"""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal

from flask import (
    Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template,
    request, send_file, url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import or_

from catalog import save_item, save_supplier
from extensions import db
from models import (
    Approval, BusinessSetting, Item, Order, OrderDocument, OrderLine, Supplier,
)
from pdfgen import generate_documents, generate_quote_pdf
from utils import (
    ValidationError, can_manage_order, clean_name, new_number, normalize_name,
    require_order_access, role_required, to_decimal, to_int,
)

bp = Blueprint("orders", __name__)

PAYMENT_METHODS = ["Cash", "Card", "Bank Transfer", "Mobile Money", "PayPal", "Other"]

ORDER_CSV_ALIASES = {
    "name": {"name", "item", "item_name", "product", "product_name", "description"},
    "quantity": {"quantity", "qty", "units", "unit_count", "count", "pcs"},
    "supplier": {"supplier", "supplier_name", "vendor", "vendor_name"},
    "cost": {
        "cost_price", "cost", "buying_price", "buy_price", "purchase_price",
        "supplier_cost", "unit_cost",
    },
    "sale": {
        "sale_price", "selling_price", "resale_price", "price", "unit_price",
        "last_sale_price",
    },
}


def _normalize_csv_header(value) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")


def _csv_number(value) -> str:
    """Strip currency symbols, commas and spaces so Decimal() can parse it."""
    return re.sub(r"[^0-9.\-]", "", str(value or ""))


def _csv_column(mapping_value, headers, aliases):
    """Resolve a user-selected heading, or fall back to a recognised alias."""
    selected = (mapping_value or "").strip()
    if selected:
        if selected in headers:
            return selected
        target = _normalize_csv_header(selected)
        for header in headers:
            if _normalize_csv_header(header) == target:
                return header
    for header in headers:
        if _normalize_csv_header(header) in aliases:
            return header
    return None


def _parse_quantity(value) -> int:
    raw = str(value or "").strip()
    if not raw:
        return 1
    number = to_decimal(_csv_number(raw), "Quantity")
    if number < 1 or number != number.to_integral_value():
        raise ValidationError("Quantity must be a whole number of at least 1.")
    return int(number)


def _read_csv_upload(upload) -> str:
    if upload is None or not upload.filename:
        raise ValidationError("Choose a CSV file to import.")
    if not upload.filename.lower().endswith(".csv"):
        raise ValidationError("The import file must have a .csv extension.")

    raw = upload.read()
    if not raw:
        raise ValidationError("The CSV file is empty.")
    if len(raw) > 5 * 1024 * 1024:
        raise ValidationError("The CSV file is too large (maximum 5 MB).")

    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            raise ValidationError("Could not read the CSV. Save it as UTF-8 and try again.")


# ══════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════

def _recompute_status(order: Order) -> None:
    statuses = [l.status for l in order.lines if l.status != OrderLine.STATUS_CANCELLED]
    has_pending = OrderLine.STATUS_PENDING in statuses
    has_approved = OrderLine.STATUS_APPROVED in statuses

    if not statuses:
        order.status = Order.STATUS_CANCELLED
    elif has_pending and has_approved:
        order.status = Order.STATUS_PARTIAL
    elif has_approved:
        order.status = Order.STATUS_APPROVED
    elif has_pending:
        order.status = Order.STATUS_DRAFT
    else:
        order.status = Order.STATUS_DRAFT


def _parse_payload(payload: dict) -> tuple:
    customer_name = clean_name(payload.get("customer_name"))
    customer_phone = clean_name(payload.get("customer_phone"))
    notes = (payload.get("notes") or "").strip()

    raw_lines = payload.get("lines")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ValidationError("Add at least one item to the order.")

    parsed = []
    for entry in raw_lines:
        if not isinstance(entry, dict):
            raise ValidationError("Invalid order line.")

        item_id = to_int(entry.get("item_id"), "Item", minimum=1)
        item = db.session.get(Item, item_id)
        if item is None:
            raise ValidationError("One of the selected items no longer exists.")

        quantity = to_int(entry.get("quantity"), "Quantity", minimum=1)
        cost = to_decimal(entry.get("cost_price", item.cost_price), "Supplier cost")
        sale = to_decimal(
            entry.get("sale_price", item.last_sale_price if item.last_sale_price is not None else 0),
            "Sale price",
        )
        if cost < 0 or sale < 0:
            raise ValidationError("Prices cannot be negative.")

        supplier = None
        if "supplier_id" in entry:
            # An explicit blank means "no supplier", even when the item has a
            # default supplier in the catalog.
            raw_supplier = entry.get("supplier_id")
            if raw_supplier not in (None, "", "0"):
                supplier = db.session.get(
                    Supplier, to_int(raw_supplier, "Supplier", minimum=1)
                )
                if supplier is None:
                    raise ValidationError("The selected supplier no longer exists.")
        elif item.supplier_id:
            supplier = item.supplier

        parsed.append(
            {
                "item": item,
                "supplier": supplier,
                "quantity": quantity,
                "cost_price": cost,
                "sale_price": sale,
            }
        )
    return customer_name, customer_phone, notes, parsed


def _write_lines(order: Order, parsed_lines: list) -> None:
    for data in parsed_lines:
        line = OrderLine(
            order=order,
            item_id=data["item"].id,
            item_name=data["item"].name,
            supplier=data["supplier"],
            supplier_name=data["supplier"].name if data["supplier"] else "",
            supplier_payment_instructions="",
            quantity=data["quantity"],
            cost_price=data["cost_price"],
            sale_price=data["sale_price"],
            status=OrderLine.STATUS_PENDING,
        )
        line.recalc()
        db.session.add(line)


def _form_page(order: Order = None):
    suppliers = Supplier.query.order_by(Supplier.name).all()
    settings = BusinessSetting.get()

    order_data = {
        "id": None,
        "customer_name": "",
        "customer_phone": "",
        "notes": "",
        "lines": [],
    }
    if order is not None:
        order_data = {
            "id": order.id,
            "customer_name": order.customer_name,
            "customer_phone": order.customer_phone,
            "notes": order.notes,
            "lines": [
                {
                    "item_id": line.item_id,
                    "item_name": line.item_name,
                    "supplier_id": line.supplier_id,
                    "quantity": line.quantity,
                    "cost_price": str(line.cost_price),
                    "sale_price": str(line.sale_price),
                }
                for line in order.lines
                if line.status == OrderLine.STATUS_PENDING
            ],
        }

    return render_template(
        "order_form.html",
        order=order,
        order_data=order_data,
        mode="edit" if order else "create",
        suppliers_json=[{"id": s.id, "name": s.name} for s in suppliers],
        settings=settings,
        payment_methods=PAYMENT_METHODS,
    )


# ══════════════════════════════════════════════════════════════
# Pages
# ══════════════════════════════════════════════════════════════

@bp.route("/")
@login_required
def index():
    return _form_page()


@bp.route("/orders")
@login_required
def orders_list():
    status = request.args.get("status", "").strip()
    term = request.args.get("q", "").strip()

    query = Order.query
    if not current_user.is_admin:
        query = query.filter(Order.created_by_id == current_user.id)
    if status in (
        Order.STATUS_DRAFT, Order.STATUS_PARTIAL,
        Order.STATUS_APPROVED, Order.STATUS_CANCELLED,
    ):
        query = query.filter(Order.status == status)
    if term:
        pattern = f"%{term}%"
        query = (
            query.outerjoin(Approval, Approval.order_id == Order.id)
            .filter(
                or_(
                    Order.order_number.ilike(pattern),
                    Order.customer_name.ilike(pattern),
                    Order.customer_phone.ilike(pattern),
                    Approval.receipt_number.ilike(pattern),
                )
            )
            .distinct()
        )

    page = request.args.get("page", 1, type=int)
    pagination = query.order_by(Order.created_at.desc()).paginate(
        page=page, per_page=20, error_out=False
    )
    return render_template(
        "orders.html",
        orders=pagination.items,
        pagination=pagination,
        status=status,
        q=term,
    )


def _load_order(order_id: int) -> Order:
    order = db.session.get(Order, order_id)
    if order is None:
        abort(404)
    require_order_access(order)
    return order


@bp.route("/orders/<int:order_id>")
@login_required
def order_detail(order_id):
    order = _load_order(order_id)
    settings = BusinessSetting.get()
    suppliers = Supplier.query.order_by(Supplier.name).all()
    approvals = sorted(order.approvals, key=lambda a: a.id, reverse=True)
    pending_lines = order.pending_lines
    missing_supplier = [l for l in pending_lines if not l.supplier_id]

    return render_template(
        "order_detail.html",
        order=order,
        suppliers=suppliers,
        pending_lines=pending_lines,
        missing_supplier=missing_supplier,
        approvals=approvals,
        settings=settings,
        payment_methods=PAYMENT_METHODS,
        can_edit=can_manage_order(order) and order.status == Order.STATUS_DRAFT,
    )


@bp.route("/orders/<int:order_id>/edit")
@login_required
def order_edit(order_id):
    order = _load_order(order_id)
    if order.status != Order.STATUS_DRAFT:
        flash("Only draft orders can be edited. Void approvals first (admin).", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))
    return _form_page(order)


# ══════════════════════════════════════════════════════════════
# CSV order import
# ══════════════════════════════════════════════════════════════

@bp.route("/orders/import", methods=["GET", "POST"])
@login_required
def import_orders_csv():
    if request.method == "GET":
        return render_template("order_import.html", form={})

    try:
        text = _read_csv_upload(request.files.get("file"))
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        headers = [h for h in (reader.fieldnames or []) if h and str(h).strip()]
        if not headers:
            raise ValidationError("The CSV has no header row.")

        name_col = _csv_column(
            request.form.get("map_name"), headers, ORDER_CSV_ALIASES["name"]
        )
        if not name_col:
            raise ValidationError(
                "Map a CSV column for the item name (or name the heading 'item_name')."
            )
        quantity_col = _csv_column(
            request.form.get("map_quantity"), headers, ORDER_CSV_ALIASES["quantity"]
        )
        supplier_col = _csv_column(
            request.form.get("map_supplier"), headers, ORDER_CSV_ALIASES["supplier"]
        )
        cost_col = _csv_column(
            request.form.get("map_cost"), headers, ORDER_CSV_ALIASES["cost"]
        )
        sale_col = _csv_column(
            request.form.get("map_sale"), headers, ORDER_CSV_ALIASES["sale"]
        )
    except ValidationError as exc:
        flash(str(exc), "danger")
        return render_template("order_import.html", form=request.form)

    parsed = []
    errors = []
    loss_names = []
    created_items = 0
    created_suppliers = 0

    for raw_row in reader:
        line_no = reader.line_num
        name = clean_name(raw_row.get(name_col))
        if not name:
            errors.append(f"Row {line_no}: item name is missing.")
            continue

        try:
            quantity = _parse_quantity(
                raw_row.get(quantity_col) if quantity_col else ""
            )

            supplier_text = (
                clean_name(raw_row.get(supplier_col)) if supplier_col else ""
            )
            supplier = None
            if supplier_text:
                supplier = Supplier.query.filter_by(
                    normalized_name=normalize_name(supplier_text)
                ).first()
                if supplier is None:
                    supplier = save_supplier(
                        None, name=supplier_text, payment_instructions=""
                    )
                    created_suppliers += 1

            item = Item.query.filter_by(normalized_name=normalize_name(name)).first()

            cost_text = _csv_number(raw_row.get(cost_col)) if cost_col else ""
            sale_text = _csv_number(raw_row.get(sale_col)) if sale_col else ""
            if cost_text:
                cost = to_decimal(cost_text, "Supplier cost")
            else:
                cost = item.cost_price if item is not None else Decimal("0.00")
            if sale_text:
                sale = to_decimal(sale_text, "Sale price")
            else:
                sale = (
                    item.last_sale_price
                    if item is not None and item.last_sale_price is not None
                    else Decimal("0.00")
                )
            if cost < 0 or sale < 0:
                raise ValidationError("Prices cannot be negative.")

            if item is None:
                item = save_item(
                    None,
                    name=name,
                    supplier_id=supplier.id if supplier else "",
                    cost_price=cost,
                    last_sale_price=sale if sale_text else None,
                )
                created_items += 1
            elif supplier is None:
                supplier = item.supplier

            parsed.append(
                {
                    "item": item,
                    "supplier": supplier,
                    "quantity": quantity,
                    "cost_price": cost,
                    "sale_price": sale,
                }
            )
            if sale < cost:
                loss_names.append(name)
        except ValidationError as exc:
            errors.append(f"Row {line_no} ({name}): {exc}")
        except Exception:
            db.session.rollback()
            errors.append(f"Row {line_no} ({name}): could not be imported.")

    if not parsed:
        flash("No rows could be imported.", "warning")
        if errors:
            flash("; ".join(errors[:5]), "danger")
        return render_template("order_import.html", form=request.form)

    order = Order(
        order_number=new_number("ORD"),
        created_by_id=current_user.id,
        customer_name=clean_name(request.form.get("customer_name")),
        customer_phone=clean_name(request.form.get("customer_phone")),
        notes=(request.form.get("notes") or "").strip(),
        status=Order.STATUS_DRAFT,
    )
    db.session.add(order)
    db.session.flush()
    _write_lines(order, parsed)
    db.session.commit()

    flash(
        f"Imported {len(parsed)} line(s) into {order.order_number}. "
        f"Created {created_items} new catalog item(s) and "
        f"{created_suppliers} new supplier(s).",
        "success" if not errors else "warning",
    )
    if loss_names:
        display = ", ".join(loss_names[:8])
        extra = "" if len(loss_names) <= 8 else f" and {len(loss_names) - 8} more"
        flash(
            f"Loss warning: {len(loss_names)} imported line(s) sell below supplier cost: "
            f"{display}{extra}. Approval will require a loss confirmation.",
            "danger",
        )
    if errors:
        display = "; ".join(errors[:5])
        extra = "" if len(errors) <= 5 else f" ({len(errors) - 5} more)"
        flash(f"{len(errors)} row(s) were skipped: {display}{extra}", "danger")

    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.route("/orders/import/template.csv")
@login_required
def order_import_template_csv():
    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output)
    writer.writerow(["item_name", "quantity", "supplier", "cost_price", "sale_price"])
    writer.writerow(["USB-C phone charger", 2, "Acme Suppliers", "500.00", "750.00"])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=order-import-template.csv"},
    )


# ══════════════════════════════════════════════════════════════
# Order JSON APIs (create / update drafts)
# ══════════════════════════════════════════════════════════════

@bp.route("/api/orders", methods=["POST"])
@login_required
def api_create_order():
    payload = request.get_json(silent=True) or {}
    try:
        customer_name, customer_phone, notes, parsed = _parse_payload(payload)
        order = Order(
            order_number=new_number("ORD"),
            created_by_id=current_user.id,
            customer_name=customer_name,
            customer_phone=customer_phone,
            notes=notes,
            status=Order.STATUS_DRAFT,
        )
        db.session.add(order)
        db.session.flush()
        _write_lines(order, parsed)
        db.session.commit()
    except ValidationError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 400

    return jsonify(
        {
            "success": True,
            "order_id": order.id,
            "redirect": url_for("orders.order_detail", order_id=order.id),
        }
    ), 201


@bp.route("/api/orders/<int:order_id>", methods=["PUT"])
@login_required
def api_update_order(order_id):
    order = _load_order(order_id)
    if order.status != Order.STATUS_DRAFT:
        return jsonify(
            {"success": False, "error": "Only draft orders can be edited."}
        ), 400

    payload = request.get_json(silent=True) or {}
    try:
        customer_name, customer_phone, notes, parsed = _parse_payload(payload)
        order.customer_name = customer_name
        order.customer_phone = customer_phone
        order.notes = notes

        for line in list(order.lines):
            db.session.delete(line)
        db.session.flush()
        _write_lines(order, parsed)
        db.session.commit()
    except ValidationError as exc:
        db.session.rollback()
        return jsonify({"success": False, "error": str(exc)}), 400

    return jsonify(
        {
            "success": True,
            "order_id": order.id,
            "redirect": url_for("orders.order_detail", order_id=order.id),
        }
    )


# ══════════════════════════════════════════════════════════════
# Approval (paid) + document generation
# ══════════════════════════════════════════════════════════════

@bp.route("/orders/<int:order_id>/approve", methods=["POST"])
@login_required
def approve_order(order_id):
    order = _load_order(order_id)
    if order.status not in (Order.STATUS_DRAFT, Order.STATUS_PARTIAL):
        flash("This order cannot be approved in its current state.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    line_ids = set()
    for raw in request.form.getlist("line_ids"):
        try:
            line_ids.add(int(raw))
        except ValueError:
            continue

    selected = [
        line for line in order.pending_lines if line.id in line_ids
    ]
    if not selected:
        flash("Select at least one pending item to approve.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    missing = [line for line in selected if not line.supplier_id]
    ignore_missing = request.form.get("ignore_missing_suppliers") == "on"
    if missing and not ignore_missing:
        names = ", ".join(line.item_name for line in missing)
        flash(
            f"These items have no supplier: {names}. Assign a supplier, "
            "or tick 'Approve anyway' to continue.",
            "warning",
        )
        return redirect(url_for("orders.order_detail", order_id=order.id))

    loss_lines = [line for line in selected if line.line_profit < 0]
    ignore_loss = request.form.get("ignore_loss") == "on"
    if loss_lines and not ignore_loss:
        names = ", ".join(line.item_name for line in loss_lines)
        flash(
            f"Loss warning: these items are priced below supplier cost: {names}. "
            "Tick 'Approve at a loss' to continue.",
            "danger",
        )
        return redirect(url_for("orders.order_detail", order_id=order.id))

    generated_files = []
    try:
        discount = to_decimal(request.form.get("discount_amount") or "0", "Discount")
        shipping = to_decimal(request.form.get("shipping_amount") or "0", "Shipping")
        if discount < 0 or shipping < 0:
            raise ValidationError("Discount and shipping cannot be negative.")

        subtotal = sum((line.line_total for line in selected), Decimal("0.00"))
        total_cost = sum((line.line_cost for line in selected), Decimal("0.00"))
        gross_profit = sum((line.line_profit for line in selected), Decimal("0.00"))
        if discount > subtotal:
            raise ValidationError("Discount cannot be greater than the subtotal.")

        payment_method = (request.form.get("payment_method") or "Cash").strip()
        payment_reference = (request.form.get("payment_reference") or "").strip()
        instructions = (request.form.get("payment_instructions") or "").strip()
        if not instructions:
            instructions = BusinessSetting.get().payment_instructions

        approval = Approval(
            order_id=order.id,
            receipt_number=new_number("RCPT"),
            approved_by_id=current_user.id,
            payment_method=payment_method,
            payment_reference=payment_reference,
            customer_payment_instructions=instructions,
            discount_amount=discount,
            shipping_amount=shipping,
            subtotal=subtotal,
            total=subtotal - discount + shipping,
            total_cost=total_cost,
            total_profit=gross_profit - discount,
            status=Approval.STATUS_ACTIVE,
        )
        db.session.add(approval)
        db.session.flush()

        for line in selected:
            line.status = OrderLine.STATUS_APPROVED
            line.approval_id = approval.id
            if line.supplier:
                line.supplier_name = line.supplier.name
                line.supplier_payment_instructions = line.supplier.payment_instructions or ""
            else:
                line.supplier_name = ""
                line.supplier_payment_instructions = ""

            # Keep the catalog's default cost/sale/supplier up to date.
            item = db.session.get(Item, line.item_id) if line.item_id else None
            if item is not None:
                item.last_sale_price = line.sale_price
                item.cost_price = line.cost_price
                if line.supplier_id:
                    item.supplier_id = line.supplier_id

        _recompute_status(order)
        db.session.flush()

        generated_files = generate_documents(approval)
        for entry in generated_files:
            db.session.add(
                OrderDocument(
                    approval_id=approval.id,
                    kind=entry["kind"],
                    filename=entry["filename"],
                )
            )
        db.session.commit()
    except ValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("orders.order_detail", order_id=order.id))
    except Exception:
        db.session.rollback()
        folder = current_app.config["DOCUMENTS_DIR"]
        for entry in generated_files:
            try:
                path = folder + "/" + entry["filename"]
                import os
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass
        current_app.logger.exception("Approval failed while generating documents")
        flash("The approval could not be completed. Please try again.", "danger")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    flash(
        f"Order approved and paid. Receipt {approval.receipt_number} generated.",
        "success",
    )
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.route("/orders/<int:order_id>/approvals/<int:approval_id>/void", methods=["POST"])
@role_required("admin")
def void_approval(order_id, approval_id):
    order = db.session.get(Order, order_id)
    if order is None:
        abort(404)
    approval = db.session.get(Approval, approval_id)
    if approval is None or approval.order_id != order.id:
        abort(404)
    if approval.status != Approval.STATUS_ACTIVE:
        flash("This approval is already void.", "info")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    approval.status = Approval.STATUS_VOID
    approval.voided_at = datetime.now()
    approval.voided_by_id = current_user.id
    for line in approval.lines:
        line.status = OrderLine.STATUS_PENDING
        line.approval_id = None
    _recompute_status(order)
    db.session.commit()

    flash(
        f"Approval {approval.receipt_number} voided. Its items are pending again; "
        "existing PDFs are retained for audit.",
        "warning",
    )
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel_order(order_id):
    order = _load_order(order_id)
    if order.active_approvals:
        flash("Void the approvals before cancelling this order.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    for line in order.lines:
        if line.status == OrderLine.STATUS_PENDING:
            line.status = OrderLine.STATUS_CANCELLED
    order.status = Order.STATUS_CANCELLED
    db.session.commit()
    flash("Order cancelled.", "info")
    return redirect(url_for("orders.order_detail", order_id=order.id))


# ══════════════════════════════════════════════════════════════
# Line-level actions
# ══════════════════════════════════════════════════════════════

@bp.route("/orders/<int:order_id>/lines/<int:line_id>/supplier", methods=["POST"])
@login_required
def assign_supplier(order_id, line_id):
    order = _load_order(order_id)
    line = db.session.get(OrderLine, line_id)
    if line is None or line.order_id != order.id:
        abort(404)
    if line.status != OrderLine.STATUS_PENDING:
        flash("Only pending items can have their supplier changed.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    raw = request.form.get("supplier_id")
    if raw in (None, "", "0"):
        line.supplier_id = None
        line.supplier_name = ""
    else:
        try:
            supplier_id = to_int(raw, "Supplier", minimum=1)
        except ValidationError:
            supplier_id = None
        supplier = db.session.get(Supplier, supplier_id) if supplier_id else None
        if supplier is None:
            flash("Supplier not found.", "danger")
            return redirect(url_for("orders.order_detail", order_id=order.id))
        line.supplier_id = supplier.id
        line.supplier_name = supplier.name

    db.session.commit()
    flash(f"Supplier updated for '{line.item_name}'.", "success")
    return redirect(url_for("orders.order_detail", order_id=order.id))


@bp.route("/orders/<int:order_id>/lines/<int:line_id>/payment", methods=["POST"])
@login_required
def mark_supplier_payment(order_id, line_id):
    order = _load_order(order_id)
    line = db.session.get(OrderLine, line_id)
    if line is None or line.order_id != order.id:
        abort(404)
    if line.status != OrderLine.STATUS_APPROVED:
        flash("Only approved items can be marked as paid to the supplier.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))
    if not (line.supplier_id or line.supplier_name):
        flash("This item has no supplier, so no supplier payment can be recorded.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    action = request.form.get("action", "paid")
    reference = (request.form.get("reference") or "").strip()
    if action == "unpaid":
        line.supplier_paid = False
        line.supplier_paid_at = None
        line.supplier_payment_reference = ""
    else:
        if not line.supplier_paid:
            line.supplier_paid_at = datetime.now()
        line.supplier_paid = True
        if reference:
            line.supplier_payment_reference = reference
    db.session.commit()

    flash(
        f"Supplier payment {'recorded' if line.supplier_paid else 'reverted'} "
        f"for '{line.item_name}'.",
        "success",
    )

    next_url = request.form.get("next", "")
    if next_url.startswith("/") and not next_url.startswith("//"):
        return redirect(next_url)
    return redirect(url_for("orders.order_detail", order_id=order.id))


# ══════════════════════════════════════════════════════════════
# Supplier payment bulk actions
# ══════════════════════════════════════════════════════════════

@bp.route("/supplier-payments/bulk", methods=["POST"])
@login_required
def bulk_supplier_payments():
    """Mark several supplier payments paid or unpaid in one action."""
    line_ids = set()
    for raw in request.form.getlist("line_ids"):
        try:
            line_ids.add(int(raw))
        except (TypeError, ValueError):
            continue

    action = request.form.get("action", "paid")
    if action not in ("paid", "unpaid"):
        action = "paid"
    reference = (request.form.get("reference") or "").strip()

    def back():
        next_url = request.form.get("next", "")
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("orders.supplier_payments"))

    if not line_ids:
        flash("Select at least one supplier payment first.", "warning")
        return back()

    query = (
        OrderLine.query
        .join(Order, OrderLine.order_id == Order.id)
        .join(Approval, OrderLine.approval_id == Approval.id)
        .filter(
            OrderLine.id.in_(line_ids),
            OrderLine.status == OrderLine.STATUS_APPROVED,
            Approval.status == Approval.STATUS_ACTIVE,
        )
    )
    if not current_user.is_admin:
        query = query.filter(Order.created_by_id == current_user.id)

    lines = query.all()
    changed = 0
    skipped = 0
    now = datetime.now()
    for line in lines:
        if not (line.supplier_id or line.supplier_name):
            skipped += 1
            continue
        if action == "unpaid":
            line.supplier_paid = False
            line.supplier_paid_at = None
            line.supplier_payment_reference = ""
        else:
            if not line.supplier_paid:
                line.supplier_paid_at = now
            line.supplier_paid = True
            if reference:
                line.supplier_payment_reference = reference
        changed += 1

    skipped += len(line_ids) - len(lines)
    db.session.commit()

    if changed:
        word = "paid" if action == "paid" else "unpaid"
        flash(f"{changed} supplier payment(s) marked as {word}.", "success")
    if skipped:
        flash(
            f"{skipped} selected item(s) were skipped because they are not approved, "
            "have no supplier, or are not available to you.",
            "warning",
        )
    return back()


# ══════════════════════════════════════════════════════════════
# Documents
# ══════════════════════════════════════════════════════════════

@bp.route("/orders/<int:order_id>/quote.pdf")
@login_required
def order_quote(order_id):
    """Generate an on-demand quotation/proforma for a draft order."""
    order = _load_order(order_id)
    if order.status != Order.STATUS_DRAFT:
        flash("Quotations are available for draft orders only.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))
    if not order.pending_lines:
        flash("Add at least one item before generating a quotation.", "warning")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    thermal = request.args.get("format", "a4").lower() == "thermal"
    output = io.BytesIO()
    try:
        generate_quote_pdf(order, output, thermal=thermal)
    except Exception:
        current_app.logger.exception("Quotation generation failed")
        flash("The quotation could not be generated. Please try again.", "danger")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    output.seek(0)
    label = "thermal" if thermal else "a4"
    response = send_file(
        output,
        as_attachment=False,
        download_name=f"{order.order_number}-quote-{label}.pdf",
        mimetype="application/pdf",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/documents/<int:document_id>")
@login_required
def download_document(document_id):
    document = db.session.get(OrderDocument, document_id)
    if document is None:
        abort(404)
    approval = document.approval
    order = approval.order
    require_order_access(order)

    import os
    path = os.path.join(current_app.config["DOCUMENTS_DIR"], document.filename)
    if not os.path.exists(path):
        flash("The stored PDF is missing. It may have been removed from the server.", "danger")
        return redirect(url_for("orders.order_detail", order_id=order.id))

    if document.kind == OrderDocument.KIND_CUSTOMER_THERMAL:
        label = "thermal-receipt"
    elif document.kind == OrderDocument.KIND_CUSTOMER:
        label = "receipt"
    else:
        label = "dealer-report"
    return send_file(
        path,
        as_attachment=True,
        download_name=f"{approval.receipt_number}-{label}.pdf",
        mimetype="application/pdf",
    )


# ══════════════════════════════════════════════════════════════
# Supplier payments (dealer pay-per-item report)
# ══════════════════════════════════════════════════════════════

@bp.route("/supplier-payments")
@login_required
def supplier_payments():
    status = request.args.get("status", "unpaid")
    term = request.args.get("q", "").strip()
    supplier_id = request.args.get("supplier_id", "").strip()

    query = (
        OrderLine.query
        .join(Order, OrderLine.order_id == Order.id)
        .join(Approval, OrderLine.approval_id == Approval.id)
        .filter(
            OrderLine.status == OrderLine.STATUS_APPROVED,
            Approval.status == Approval.STATUS_ACTIVE,
        )
    )
    if not current_user.is_admin:
        query = query.filter(Order.created_by_id == current_user.id)

    if status == "unpaid":
        query = query.filter(OrderLine.supplier_paid.is_(False))
    elif status == "paid":
        query = query.filter(OrderLine.supplier_paid.is_(True))

    if supplier_id.isdigit():
        query = query.filter(OrderLine.supplier_id == int(supplier_id))

    if term:
        pattern = f"%{term}%"
        query = query.filter(
            or_(
                Order.order_number.ilike(pattern),
                Approval.receipt_number.ilike(pattern),
                OrderLine.item_name.ilike(pattern),
                OrderLine.supplier_name.ilike(pattern),
            )
        )

    lines = query.order_by(OrderLine.id.desc()).all()
    outstanding = sum(
        (line.line_cost for line in lines if not line.supplier_paid), Decimal("0.00")
    )
    suppliers = Supplier.query.order_by(Supplier.name).all()

    return render_template(
        "supplier_payments.html",
        lines=lines,
        outstanding=outstanding,
        suppliers=suppliers,
        status=status,
        q=term,
        supplier_id=supplier_id,
        today=datetime.now(),
    )


# ══════════════════════════════════════════════════════════════
# Small utilities used by templates
# ══════════════════════════════════════════════════════════════

@bp.app_template_filter("dt")
def _format_datetime(value, fmt="%Y-%m-%d %H:%M"):
    if not value:
        return "—"
    return value.strftime(fmt)
