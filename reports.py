"""
reports.py – Profit / sales reporting.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from flask import Blueprint, render_template, request
from flask_login import current_user, login_required

from models import Approval, Order, OrderLine

bp = Blueprint("reports", __name__)


def _parse_date(value, fallback):
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except (TypeError, ValueError):
        return fallback


@bp.route("/reports")
@login_required
def reports():
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    default_start = today.replace(day=1)

    start = _parse_date(request.args.get("from"), default_start)
    end = _parse_date(request.args.get("to"), today)
    if end < start:
        start, end = end, start
    end_exclusive = end + timedelta(days=1)

    query = Approval.query.filter(
        Approval.status == Approval.STATUS_ACTIVE,
        Approval.approved_at >= start,
        Approval.approved_at < end_exclusive,
    )
    if not current_user.is_admin:
        query = query.join(Order, Approval.order_id == Order.id).filter(
            Order.created_by_id == current_user.id
        )
    approvals = query.order_by(Approval.approved_at.desc()).all()

    totals = {
        "subtotal": Decimal("0.00"),
        "discount": Decimal("0.00"),
        "shipping": Decimal("0.00"),
        "total": Decimal("0.00"),
        "cost": Decimal("0.00"),
        "profit": Decimal("0.00"),
        "receipts": len(approvals),
    }
    by_order = {}
    by_supplier = {}
    loss_items = {}

    for approval in approvals:
        totals["subtotal"] += approval.subtotal
        totals["discount"] += approval.discount_amount
        totals["shipping"] += approval.shipping_amount
        totals["total"] += approval.total
        totals["cost"] += approval.total_cost
        totals["profit"] += approval.total_profit

        entry = by_order.setdefault(
            approval.order_id,
            {
                "order": approval.order,
                "receipts": 0,
                "revenue": Decimal("0.00"),
                "cost": Decimal("0.00"),
                "profit": Decimal("0.00"),
            },
        )
        entry["receipts"] += 1
        entry["revenue"] += approval.subtotal - approval.discount_amount
        entry["cost"] += approval.total_cost
        entry["profit"] += approval.total_profit

        for line in approval.lines:
            key = line.supplier_name or "— no supplier —"
            supplier_entry = by_supplier.setdefault(
                key,
                {
                    "supplier": key,
                    "quantity": 0,
                    "revenue": Decimal("0.00"),
                    "cost": Decimal("0.00"),
                    "profit": Decimal("0.00"),
                },
            )
            supplier_entry["quantity"] += line.quantity
            supplier_entry["revenue"] += line.line_total
            supplier_entry["cost"] += line.line_cost
            supplier_entry["profit"] += line.line_profit

            if line.is_loss:
                loss_key = (line.item_name, line.cost_price, line.sale_price)
                loss_entry = loss_items.setdefault(
                    loss_key,
                    {
                        "item": line.item_name,
                        "quantity": 0,
                        "loss": Decimal("0.00"),
                        "cost_price": line.cost_price,
                        "sale_price": line.sale_price,
                    },
                )
                loss_entry["quantity"] += line.quantity
                loss_entry["loss"] += line.loss_amount

    net_revenue = totals["subtotal"] - totals["discount"]
    totals["net_revenue"] = net_revenue
    totals["margin"] = (
        (totals["profit"] / net_revenue * 100).quantize(Decimal("0.01"))
        if net_revenue
        else Decimal("0.00")
    )

    # Outstanding supplier payments (all time, scoped to the signed-in user).
    outstanding_query = (
        OrderLine.query
        .join(Order, OrderLine.order_id == Order.id)
        .join(Approval, OrderLine.approval_id == Approval.id)
        .filter(
            OrderLine.status == OrderLine.STATUS_APPROVED,
            OrderLine.supplier_paid.is_(False),
            Approval.status == Approval.STATUS_ACTIVE,
        )
    )
    if not current_user.is_admin:
        outstanding_query = outstanding_query.filter(Order.created_by_id == current_user.id)
    outstanding_lines = outstanding_query.all()

    outstanding = {}
    for line in outstanding_lines:
        key = line.supplier_name or "— no supplier —"
        entry = outstanding.setdefault(
            key, {"supplier": key, "items": 0, "amount": Decimal("0.00")}
        )
        entry["items"] += 1
        entry["amount"] += line.line_cost

    return render_template(
        "reports.html",
        start=start,
        end=end,
        totals=totals,
        by_order=sorted(by_order.values(), key=lambda e: e["profit"], reverse=True),
        by_supplier=sorted(by_supplier.values(), key=lambda e: e["profit"], reverse=True),
        outstanding=sorted(outstanding.values(), key=lambda e: e["amount"], reverse=True),
        loss_items=sorted(loss_items.values(), key=lambda e: e["loss"], reverse=True),
    )
