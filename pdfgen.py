"""
pdfgen.py – Server-side immutable PDF documents.

Two documents are generated whenever an order is approved (paid):

  1. Customer receipt  – summarised items + totals + how to pay the dealer.
  2. Dealer supplier report – where each item is sourced, supplier payment
     details, per-item paid status and the profit summary. Internal only.

Files are written once to the instance documents directory and never
regenerated, so historical receipts stay exactly as issued.
"""
import os
from decimal import Decimal
from xml.sax.saxutils import escape

from flask import current_app
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from models import Approval, BusinessSetting, OrderLine


# ══════════════════════════════════════════════════════════════
# Helpers
# ══════════════════════════════════════════════════════════════

def _money(value) -> str:
    symbol = (current_app.config.get("CURRENCY_SYMBOL", "KSh") or "").strip()
    prefix = f"{symbol} " if symbol else ""
    try:
        number = Decimal(str(value or 0)).quantize(Decimal("0.01"))
    except Exception:
        number = Decimal("0.00")
    return f"{prefix}{number:,.2f}"


def _text(value) -> str:
    """Escape user text for ReportLab paragraphs, preserving line breaks."""
    return escape(str(value or "")).replace("\n", "<br/>")


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="DocTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=21,
        alignment=1,
        spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name="DocSubtitle",
        parent=styles["Normal"],
        fontSize=10,
        leading=13,
        alignment=1,
        textColor=colors.HexColor("#555555"),
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="Section",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=13,
        textColor=colors.HexColor("#1f3b57"),
        spaceBefore=10,
        spaceAfter=4,
    ))
    styles.add(ParagraphStyle(
        name="Cell",
        parent=styles["Normal"],
        fontSize=8.2,
        leading=10.5,
    ))
    styles.add(ParagraphStyle(
        name="CellSmall",
        parent=styles["Normal"],
        fontSize=7.4,
        leading=9.5,
        textColor=colors.HexColor("#444444"),
    ))
    styles.add(ParagraphStyle(
        name="Note",
        parent=styles["Normal"],
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#444444"),
        spaceBefore=6,
    ))
    return styles


def _table(rows, widths, *, header=False, align_right=(), grid=True, pad=3):
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
    ]
    if grid:
        commands.append(("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d3dd")))
    if header:
        commands += [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ]
    for col in align_right:
        commands.append(("ALIGN", (col, 0), (col, -1), "RIGHT"))
    table.setStyle(TableStyle(commands))
    return table


def _document(path: str, title: str):
    return SimpleDocTemplate(
        path,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=title,
        author="SimPOS",
    )


def _sorted_lines(approval: Approval):
    return (
        OrderLine.query.filter_by(approval_id=approval.id)
        .order_by(OrderLine.id)
        .all()
    )


def _customer_name(order) -> str:
    name = (order.customer_name or "").strip()
    if name and order.customer_phone:
        return f"{name} ({order.customer_phone})"
    if name:
        return name
    return "Walk-in customer"


# ══════════════════════════════════════════════════════════════
# Customer receipt
# ══════════════════════════════════════════════════════════════

def generate_customer_receipt(approval: Approval, path: str) -> None:
    order = approval.order
    settings = BusinessSetting.get()
    st = _styles()
    lines = _sorted_lines(approval)

    doc = _document(path, f"Customer receipt {approval.receipt_number}")
    story = [
        Paragraph(_text(settings.business_name or "My Business"), st["DocTitle"]),
        Paragraph("CUSTOMER RECEIPT", st["DocSubtitle"]),
    ]

    meta = [
        [
            Paragraph(f"<b>Receipt no.</b><br/>{_text(approval.receipt_number)}", st["Cell"]),
            Paragraph(f"<b>Order no.</b><br/>{_text(order.order_number)}", st["Cell"]),
        ],
        [
            Paragraph(
                f"<b>Date</b><br/>{approval.approved_at.strftime('%Y-%m-%d %H:%M')}",
                st["Cell"],
            ),
            Paragraph(
                f"<b>Customer</b><br/>{_text(_customer_name(order))}",
                st["Cell"],
            ),
        ],
        [
            Paragraph(
                f"<b>Payment</b><br/>{_text(approval.payment_method)}"
                + (
                    f"<br/>Ref: {_text(approval.payment_reference)}"
                    if approval.payment_reference
                    else ""
                ),
                st["Cell"],
            ),
            Paragraph(
                f"<b>Served by</b><br/>"
                f"{_text(order.created_by.full_name or order.created_by.username if order.created_by else '')}",
                st["Cell"],
            ),
        ],
    ]
    story.append(_table(meta, [87 * mm, 87 * mm], grid=False, pad=2))
    story.append(Spacer(1, 8))

    rows = [
        ["Item", "Qty", "Unit price", "Amount"],
    ]
    for line in lines:
        rows.append(
            [
                Paragraph(_text(line.item_name), st["Cell"]),
                str(line.quantity),
                _money(line.sale_price),
                _money(line.line_total),
            ]
        )
    story.append(
        _table(rows, [78 * mm, 14 * mm, 38 * mm, 44 * mm], header=True, align_right=(2, 3))
    )

    totals = [
        ["Subtotal", _money(approval.subtotal)],
    ]
    if approval.discount_amount:
        totals.append(["Discount", "-" + _money(approval.discount_amount)])
    if approval.shipping_amount:
        totals.append(["Shipping", _money(approval.shipping_amount)])
    totals.append(["TOTAL PAID", _money(approval.total)])

    total_table = _table(totals, [130 * mm, 44 * mm], align_right=(1,), grid=False, pad=2)
    total_table.setStyle(TableStyle([
        ("LINEABOVE", (0, len(totals) - 1), (-1, len(totals) - 1), 0.8, colors.HexColor("#333333")),
        ("FONTNAME", (0, len(totals) - 1), (-1, len(totals) - 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, len(totals) - 1), (-1, len(totals) - 1), 10),
        ("TOPPADDING", (0, len(totals) - 1), (-1, len(totals) - 1), 6),
    ]))
    story.append(Spacer(1, 4))
    story.append(total_table)

    instructions = (approval.customer_payment_instructions or "").strip()
    if instructions:
        story.append(Paragraph("How to pay the dealer", st["Section"]))
        story.append(Paragraph(_text(instructions), st["Note"]))

    if order.notes:
        story.append(Paragraph("Notes", st["Section"]))
        story.append(Paragraph(_text(order.notes), st["Note"]))

    story.append(Spacer(1, 12))
    story.append(
        Paragraph("Thank you for your business!", st["DocSubtitle"])
    )
    doc.build(story)


# ══════════════════════════════════════════════════════════════
# Dealer / supplier report (internal)
# ══════════════════════════════════════════════════════════════

def generate_supplier_report(approval: Approval, path: str) -> None:
    order = approval.order
    settings = BusinessSetting.get()
    st = _styles()
    lines = _sorted_lines(approval)

    doc = _document(path, f"Dealer supplier report {approval.receipt_number}")
    story = [
        Paragraph(_text(settings.business_name or "My Business"), st["DocTitle"]),
        Paragraph(
            "DEALER SUPPLIER REPORT &nbsp;|&nbsp; INTERNAL - NOT FOR CUSTOMER",
            st["DocSubtitle"],
        ),
    ]

    meta = [
        [
            Paragraph(f"<b>Receipt no.</b><br/>{_text(approval.receipt_number)}", st["Cell"]),
            Paragraph(f"<b>Order no.</b><br/>{_text(order.order_number)}", st["Cell"]),
        ],
        [
            Paragraph(
                f"<b>Approved</b><br/>{approval.approved_at.strftime('%Y-%m-%d %H:%M')}",
                st["Cell"],
            ),
            Paragraph(
                f"<b>Approved by</b><br/>"
                f"{_text(approval.approved_by.full_name or approval.approved_by.username if approval.approved_by else '')}",
                st["Cell"],
            ),
        ],
        [
            Paragraph(
                f"<b>Customer</b><br/>{_text(_customer_name(order))}",
                st["Cell"],
            ),
            Paragraph(
                f"<b>Customer paid</b><br/>{_text(approval.payment_method)}"
                + (
                    f" &nbsp;Ref: {_text(approval.payment_reference)}"
                    if approval.payment_reference
                    else ""
                ),
                st["Cell"],
            ),
        ],
    ]
    story.append(_table(meta, [87 * mm, 87 * mm], grid=False, pad=2))

    # ── Supplier sourcing & payment schedule ────────────────
    story.append(Paragraph("Where each item is sourced (supplier payment schedule)", st["Section"]))
    rows = [["Item", "Supplier", "Qty", "Unit cost", "Supplier payment details / status"]]
    for line in lines:
        supplier = line.supplier.name if line.supplier else (line.supplier_name or "- no supplier -")
        details = (line.supplier_payment_instructions or "").strip()
        if not details and line.supplier:
            details = (line.supplier.payment_instructions or "").strip()
        if not details:
            details = "No payment instructions recorded."
        status = "PAID" if line.supplier_paid else "UNPAID"
        if line.supplier_paid and line.supplier_payment_reference:
            status += f" (ref: {line.supplier_payment_reference})"
        item_label = line.item_name + (" [LOSS]" if line.is_loss else "")
        rows.append(
            [
                Paragraph(_text(item_label), st["Cell"]),
                Paragraph(_text(supplier), st["Cell"]),
                str(line.quantity),
                _money(line.cost_price),
                Paragraph(f"<b>{status}</b><br/>{_text(details)}", st["CellSmall"]),
            ]
        )
    story.append(
        _table(rows, [45 * mm, 38 * mm, 10 * mm, 23 * mm, 58 * mm], header=True, align_right=(3,))
    )

    # ── Profit summary ──────────────────────────────────────
    story.append(Paragraph("Profit summary (supplier cost vs resale price)", st["Section"]))
    rows = [["Item", "Qty", "Buy / unit", "Sell / unit", "Total cost", "Revenue", "Profit"]]
    for line in lines:
        item_label = line.item_name + (" [LOSS]" if line.is_loss else "")
        rows.append(
            [
                Paragraph(_text(item_label), st["Cell"]),
                str(line.quantity),
                _money(line.cost_price),
                _money(line.sale_price),
                _money(line.line_cost),
                _money(line.line_total),
                _money(line.line_profit),
            ]
        )
    story.append(
        _table(
            rows,
            [46 * mm, 12 * mm, 23 * mm, 23 * mm, 24 * mm, 24 * mm, 22 * mm],
            header=True,
            align_right=(2, 3, 4, 5, 6),
        )
    )

    summary = [
        ["Total supplier cost", _money(approval.total_cost)],
        ["Gross revenue", _money(approval.subtotal)],
    ]
    if approval.discount_amount:
        summary.append(["Discount given", "-" + _money(approval.discount_amount)])
    if approval.shipping_amount:
        summary.append(["Shipping collected", _money(approval.shipping_amount)])
    summary += [
        ["Customer paid", _money(approval.total)],
        ["NET PROFIT", _money(approval.total_profit)],
        ["Profit margin", f"{approval.margin_percent}%"],
    ]
    summary_table = _table(summary, [130 * mm, 44 * mm], align_right=(1,), grid=False, pad=2)
    summary_table.setStyle(TableStyle([
        ("LINEABOVE", (0, len(summary) - 2), (-1, len(summary) - 2), 0.8, colors.HexColor("#333333")),
        ("FONTNAME", (0, len(summary) - 2), (-1, len(summary) - 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, len(summary) - 2), (-1, len(summary) - 1), 9.5),
    ]))
    story.append(Spacer(1, 4))
    story.append(summary_table)

    unpaid = [l for l in lines if not l.supplier_paid]
    if unpaid:
        owed = sum((l.line_cost for l in unpaid), Decimal("0.00"))
        story.append(Spacer(1, 8))
        story.append(
            Paragraph(
                f"<b>Outstanding supplier payments:</b> {len(unpaid)} item(s), "
                f"total {_money(owed)}. Mark them paid from the Supplier Payments page.",
                st["Note"],
            )
        )

    story.append(Spacer(1, 14))
    story.append(
        Paragraph(
            "Internal document - contains supplier costs and profit. Do not give to the customer.",
            st["Note"],
        )
    )
    doc.build(story)


# ══════════════════════════════════════════════════════════════
# Entry point used by the approval route
# ══════════════════════════════════════════════════════════════

def generate_documents(approval: Approval) -> list:
    """
    Generate both PDFs for an approval and return
    [{"kind": ..., "filename": ...}, ...]. Raises on failure.
    """
    folder = current_app.config["DOCUMENTS_DIR"]
    os.makedirs(folder, exist_ok=True)

    receipt = approval.receipt_number.replace("/", "-")
    customer_name = f"customer-{receipt}.pdf"
    supplier_name = f"dealer-{receipt}.pdf"

    customer_path = os.path.join(folder, customer_name)
    supplier_path = os.path.join(folder, supplier_name)

    try:
        generate_customer_receipt(approval, customer_path)
        generate_supplier_report(approval, supplier_path)
    except Exception:
        # Never leave half-written files behind.
        for path in (customer_path, supplier_path):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass
        raise

    return [
        {"kind": "customer", "filename": customer_name},
        {"kind": "supplier", "filename": supplier_name},
    ]
