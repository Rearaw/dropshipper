"""
pdfgen.py – Server-side immutable PDF documents.

Documents
─────────
1. Customer receipt (A4)
2. Customer receipt (80 mm thermal)
3. Dealer supplier/profit report (A4, internal)
4. Quotation / proforma (A4 or 80 mm thermal, generated on demand for drafts)

Files written for approvals are stored once and never regenerated.
Quotations are generated on demand and are not stored because drafts can change.
"""
import os
from datetime import timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from flask import current_app
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from models import Approval, BusinessSetting, OrderLine
from utils import quantity as format_quantity

BRAND = colors.HexColor("#1f3b57")
MUTED = colors.HexColor("#555555")
LIGHT = colors.HexColor("#eef2f7")
BORDER = colors.HexColor("#c9d3dd")
DANGER = colors.HexColor("#9b1c1c")


# ══════════════════════════════════════════════════════════════
# General helpers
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
    raw = str(value or "")
    # Standard PDF fonts do not contain every typographic character; keep
    # receipts printable on the widest range of printers by using ASCII.
    for source, replacement in (
        ("\u00b7", "-"),
        ("\u2014", "-"),
        ("\u2013", "-"),
        ("\u2022", "-"),
        ("\u2019", "'"),
        ("\u2018", "'"),
        ("\u201c", '"'),
        ("\u201d", '"'),
    ):
        raw = raw.replace(source, replacement)
    return escape(raw).replace("\n", "<br/>")


def _dt(value) -> str:
    return value.strftime("%d %b %Y, %H:%M") if value else "-"


def _styles():
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="BizName",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=19,
        textColor=BRAND,
        spaceAfter=1,
    ))
    styles.add(ParagraphStyle(
        name="BizTagline",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=8.8,
        leading=11,
        textColor=BRAND,
        spaceAfter=2,
    ))
    styles.add(ParagraphStyle(
        name="BizContact",
        parent=styles["Normal"],
        fontSize=7.8,
        leading=10,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name="DocKind",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=15,
        textColor=colors.white,
        alignment=0,
    ))
    styles.add(ParagraphStyle(
        name="DocRef",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.white,
        alignment=2,
    ))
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
        textColor=MUTED,
        spaceAfter=10,
    ))
    styles.add(ParagraphStyle(
        name="Section",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=12,
        textColor=BRAND,
        spaceBefore=9,
        spaceAfter=3,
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
        spaceBefore=4,
    ))
    styles.add(ParagraphStyle(
        name="TName",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=12,
        alignment=1,
    ))
    styles.add(ParagraphStyle(
        name="TTagline",
        parent=styles["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=6.4,
        leading=7.8,
        alignment=1,
        textColor=BRAND,
    ))
    styles.add(ParagraphStyle(
        name="TContact",
        parent=styles["Normal"],
        fontSize=6.2,
        leading=7.6,
        alignment=1,
        textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name="TTitle",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=11,
        alignment=1,
        textColor=colors.white,
    ))
    styles.add(ParagraphStyle(
        name="TText",
        parent=styles["Normal"],
        fontSize=6.8,
        leading=8.5,
    ))
    styles.add(ParagraphStyle(
        name="TSmall",
        parent=styles["Normal"],
        fontSize=6.1,
        leading=7.6,
    ))
    styles.add(ParagraphStyle(
        name="TCenter",
        parent=styles["Normal"],
        fontSize=6.4,
        leading=8,
        alignment=1,
    ))
    return styles


def _table(rows, widths, *, header=False, align_right=(), grid=True, pad=3, font_size=8.2):
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), pad),
        ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ("FONTSIZE", (0, 0), (-1, -1), font_size),
    ]
    if grid:
        commands.append(("GRID", (0, 0), (-1, -1), 0.4, BORDER))
    if header:
        commands += [
            ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ]
    for col in align_right:
        commands.append(("ALIGN", (col, 0), (col, -1), "RIGHT"))
    table.setStyle(TableStyle(commands))
    return table


def _document(target, title: str, pagesize=A4):
    return SimpleDocTemplate(
        target,
        pagesize=pagesize,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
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


def _logo(settings, max_width, max_height):
    path = settings.logo_path
    if not path:
        return None
    try:
        image = RLImage(path)
        width, height = image.imageWidth, image.imageHeight
        if not width or not height:
            return None
        scale = min(max_width / width, max_height / height)
        image.drawWidth = width * scale
        image.drawHeight = height * scale
        return image
    except Exception:
        return None


def _business_header(settings, title: str, reference: str = ""):
    """Professional A4 header: logo + business details + coloured title bar."""
    st = _styles()
    logo = _logo(settings, 28 * mm, 20 * mm)
    logo_cell = logo if logo is not None else ""

    info_rows = [[Paragraph(_text(settings.business_name or "My Business"), st["BizName"])]]
    if settings.tagline:
        info_rows.append([Paragraph(_text(settings.tagline), st["BizTagline"])])
    contact_html = "<br/>".join(_text(line) for line in settings.contact_lines)
    if contact_html:
        info_rows.append([Paragraph(contact_html, st["BizContact"])])
    info = Table(info_rows, colWidths=[136 * mm])
    info.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))

    top = Table([[logo_cell, info]], colWidths=[34 * mm, 140 * mm])
    top.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (0, 0), 4),
        ("RIGHTPADDING", (1, 0), (1, 0), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))

    bar = Table(
        [[
            Paragraph(_text(title), st["DocKind"]),
            Paragraph(_text(reference), st["DocRef"]),
        ]],
        colWidths=[112 * mm, 62 * mm],
    )
    bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BRAND),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return [top, Spacer(1, 5), bar, Spacer(1, 8)]


def _qr(data: str, size=35 * mm):
    try:
        return createBarcodeDrawing(
            "QR", value=str(data), width=size, height=size, barWidth=1, barHeight=1
        )
    except Exception:
        return None


def _page_footer(canvas, doc, settings):
    canvas.saveState()
    canvas.setStrokeColor(BORDER)
    canvas.setLineWidth(0.4)
    canvas.line(18 * mm, 13 * mm, A4[0] - 18 * mm, 13 * mm)
    canvas.setFont("Helvetica", 6.8)
    canvas.setFillColor(MUTED)
    contact = " | ".join(settings.contact_lines[:2]).replace("·", "-")
    contact = contact.replace("\n", " ").encode("latin-1", "replace").decode("latin-1")
    canvas.drawString(18 * mm, 9 * mm, contact[:110])
    canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


# ── Amount in words ─────────────────────────────────────────

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen",
]
_TENS = [
    "", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
    "eighty", "ninety",
]


def _int_words(number: int) -> str:
    if number < 20:
        return _ONES[number]
    if number < 100:
        return _TENS[number // 10] + (
            "-" + _ONES[number % 10] if number % 10 else ""
        )
    if number < 1_000:
        rest = number % 100
        return _ONES[number // 100] + " hundred" + (
            " and " + _int_words(rest) if rest else ""
        )
    for value, label in (
        (1_000_000_000, "billion"),
        (1_000_000, "million"),
        (1_000, "thousand"),
    ):
        if number >= value:
            rest = number % value
            return (
                _int_words(number // value) + " " + label
                + (" " + _int_words(rest) if rest else "")
            )
    return str(number)


def _amount_in_words(value) -> str:
    amount = Decimal(str(value or 0)).quantize(Decimal("0.01"))
    shillings = int(amount)
    cents = int((amount - shillings) * 100)
    words = f"{_int_words(shillings)} shilling"
    if shillings != 1:
        words += "s"
    if cents:
        words += f" and {_int_words(cents)} cent"
        if cents != 1:
            words += "s"
    return words.capitalize() + " only"


# ══════════════════════════════════════════════════════════════
# A4 customer receipt
# ══════════════════════════════════════════════════════════════

def generate_customer_receipt(approval: Approval, target) -> None:
    order = approval.order
    settings = BusinessSetting.get()
    st = _styles()
    lines = _sorted_lines(approval)

    doc = _document(target, f"Customer receipt {approval.receipt_number}")
    story = _business_header(
        settings,
        "CUSTOMER RECEIPT",
        f"Receipt {approval.receipt_number}  ·  Order {order.order_number}",
    )

    ref_line = (
        f" &nbsp;Ref: {_text(approval.payment_reference)}"
        if approval.payment_reference
        else ""
    )
    meta = [
        [
            Paragraph(
                f"<b>Customer</b><br/>{_text(_customer_name(order))}", st["Cell"]
            ),
            Paragraph(
                f"<b>Receipt no.</b><br/>{_text(approval.receipt_number)}", st["Cell"]
            ),
        ],
        [
            Paragraph(
                f"<b>Payment</b><br/>{_text(approval.payment_method)}{ref_line}",
                st["Cell"],
            ),
            Paragraph(f"<b>Date</b><br/>{_dt(approval.approved_at)}", st["Cell"]),
        ],
        [
            Paragraph(
                f"<b>Served by</b><br/>"
                f"{_text(order.created_by.full_name or order.created_by.username if order.created_by else '')}",
                st["Cell"],
            ),
            Paragraph("<b>Copy</b><br/>Customer copy", st["Cell"]),
        ],
    ]
    story.append(_table(meta, [87 * mm, 87 * mm], grid=False, pad=3))
    story.append(Spacer(1, 8))

    rows = [["#", "Item", "Qty", "Unit price", "Amount"]]
    for index, line in enumerate(lines, start=1):
        rows.append(
            [
                str(index),
                Paragraph(_text(line.item_name), st["Cell"]),
                format_quantity(line.quantity),
                _money(line.sale_price),
                _money(line.line_total),
            ]
        )
    story.append(
        _table(
            rows,
            [8 * mm, 84 * mm, 12 * mm, 34 * mm, 36 * mm],
            header=True,
            align_right=(3, 4),
        )
    )

    totals = [["Subtotal", _money(approval.subtotal)]]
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
    story.append(
        Paragraph(
            f"<b>Amount in words:</b> {_text(_amount_in_words(approval.total))}",
            st["Note"],
        )
    )

    instructions = (approval.customer_payment_instructions or "").strip()
    story.append(Paragraph("How to pay", st["Section"]))
    story.append(
        Paragraph(
            _text(instructions or "Contact the business for payment details."),
            st["Note"],
        )
    )

    footer_text = (
        (settings.receipt_footer or "").strip()
        or "Thank you for your business."
    )
    story.append(Paragraph("Terms &amp; notes", st["Section"]))
    story.append(Paragraph(_text(footer_text), st["Note"]))

    qr = _qr(
        f"Order {order.order_number}\nReceipt {approval.receipt_number}\n"
        f"Total {_money(approval.total)}",
        32 * mm,
    )
    if qr is not None:
        bottom = Table(
            [[Paragraph("Keep this receipt for any returns or warranty claims.", st["CellSmall"]), qr]],
            colWidths=[140 * mm, 34 * mm],
        )
        bottom.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(Spacer(1, 4))
        story.append(bottom)

    doc.build(
        story,
        onFirstPage=lambda canvas, doc: _page_footer(canvas, doc, settings),
        onLaterPages=lambda canvas, doc: _page_footer(canvas, doc, settings),
    )


# ══════════════════════════════════════════════════════════════
# 80 mm thermal receipt
# ══════════════════════════════════════════════════════════════

def _thermal_doc(target, title: str, line_count: int):
    height = max(160 * mm, min(600 * mm, (100 + line_count * 14 + 70) * mm))
    return SimpleDocTemplate(
        target,
        pagesize=(80 * mm, height),
        leftMargin=4 * mm,
        rightMargin=4 * mm,
        topMargin=4 * mm,
        bottomMargin=4 * mm,
        title=title,
        author="SimPOS",
    )


def _thermal_header(settings, title: str, reference: str = ""):
    st = _styles()
    story = []
    logo = _logo(settings, 16 * mm, 12 * mm)
    if logo is not None:
        row = Table([[logo]], colWidths=[72 * mm])
        row.setStyle(TableStyle([
            ("ALIGN", (0, 0), (0, 0), "CENTER"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        story.append(row)
    story.append(Paragraph(_text(settings.business_name or "My Business"), st["TName"]))
    if settings.tagline:
        story.append(Paragraph(_text(settings.tagline), st["TTagline"]))
    for line in settings.contact_lines:
        story.append(Paragraph(_text(line), st["TContact"]))
    story.append(Spacer(1, 3))

    bar = Table([[Paragraph(_text(title), st["TTitle"])]], colWidths=[72 * mm])
    bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BRAND),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(bar)
    if reference:
        story.append(Paragraph(_text(reference), st["TCenter"]))
    return story


def _thermal_items(lines):
    st = _styles()
    rows = [["Item", "Qty", "Unit", "Amount"]]
    for line in lines:
        rows.append(
            [
                Paragraph(_text(line.item_name), st["TSmall"]),
                format_quantity(line.quantity),
                _money(line.sale_price),
                _money(line.line_total),
            ]
        )
    table = Table(rows, colWidths=[34 * mm, 8 * mm, 13 * mm, 17 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 6.2),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.25, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (1, 0), (1, -1), "CENTER"),
        ("ALIGN", (2, 0), (3, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    return table


def _thermal_totals(rows):
    table = Table(rows, colWidths=[42 * mm, 30 * mm])
    table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 6.8),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("LINEABOVE", (0, len(rows) - 1), (-1, len(rows) - 1), 0.6, colors.HexColor("#333333")),
        ("FONTNAME", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def _thermal_qr(data: str):
    qr = _qr(data, 20 * mm)
    if qr is None:
        return None
    table = Table([[qr]], colWidths=[72 * mm])
    table.setStyle(TableStyle([
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def generate_customer_receipt_thermal(approval: Approval, target) -> None:
    order = approval.order
    settings = BusinessSetting.get()
    st = _styles()
    lines = _sorted_lines(approval)

    doc = _thermal_doc(
        target, f"Thermal receipt {approval.receipt_number}", len(lines)
    )
    story = _thermal_header(
        settings, "CUSTOMER RECEIPT", f"Receipt {approval.receipt_number}"
    )
    story.append(Paragraph(f"Order: {_text(order.order_number)}", st["TSmall"]))
    story.append(Paragraph(f"Date: {_dt(approval.approved_at)}", st["TSmall"]))
    story.append(Paragraph(f"Customer: {_text(_customer_name(order))}", st["TSmall"]))
    ref = (
        f" - Ref: {_text(approval.payment_reference)}"
        if approval.payment_reference
        else ""
    )
    story.append(
        Paragraph(f"Payment: {_text(approval.payment_method)}{ref}", st["TSmall"])
    )
    story.append(
        Paragraph(
            f"Served by: {_text(order.created_by.full_name or order.created_by.username if order.created_by else '')}",
            st["TSmall"],
        )
    )
    story.append(Spacer(1, 3))
    story.append(_thermal_items(lines))

    totals = [["Subtotal", _money(approval.subtotal)]]
    if approval.discount_amount:
        totals.append(["Discount", "-" + _money(approval.discount_amount)])
    if approval.shipping_amount:
        totals.append(["Shipping", _money(approval.shipping_amount)])
    totals.append(["TOTAL PAID", _money(approval.total)])
    story.append(Spacer(1, 3))
    story.append(_thermal_totals(totals))
    story.append(
        Paragraph(
            f"Amount in words: {_text(_amount_in_words(approval.total))}",
            st["TSmall"],
        )
    )

    story.append(Paragraph("How to pay", st["TText"]))
    story.append(
        Paragraph(
            _text(
                (approval.customer_payment_instructions or "").strip()
                or "Contact the business for payment details."
            ),
            st["TSmall"],
        )
    )

    footer_text = (
        (settings.receipt_footer or "").strip()
        or "Thank you for your business."
    )
    story.append(Paragraph("Terms &amp; notes", st["TText"]))
    story.append(Paragraph(_text(footer_text), st["TSmall"]))

    qr = _thermal_qr(
        f"Order {order.order_number}\nReceipt {approval.receipt_number}\n"
        f"Total {_money(approval.total)}"
    )
    if qr is not None:
        story.append(qr)

    doc.build(story)


# ══════════════════════════════════════════════════════════════
# Quotation / proforma
# ══════════════════════════════════════════════════════════════

def _quote_meta(order, valid_until):
    st = _styles()
    return [
        [
            Paragraph(
                f"<b>Customer</b><br/>{_text(_customer_name(order))}", st["Cell"]
            ),
            Paragraph(
                f"<b>Quote ref.</b><br/>Q-{_text(order.order_number)}", st["Cell"]
            ),
        ],
        [
            Paragraph(f"<b>Date</b><br/>{_dt(order.created_at)}", st["Cell"]),
            Paragraph(f"<b>Valid until</b><br/>{valid_until}", st["Cell"]),
        ],
        [
            Paragraph(
                f"<b>Prepared by</b><br/>"
                f"{_text(order.created_by.full_name or order.created_by.username if order.created_by else '')}",
                st["Cell"],
            ),
            Paragraph("<b>Status</b><br/>Quotation - not paid", st["Cell"]),
        ],
    ]


def _quote_lines(order):
    return order.pending_lines


def _quote_subtotal(lines):
    return sum((line.line_total for line in lines), Decimal("0.00"))


def generate_quote(order, target) -> None:
    settings = BusinessSetting.get()
    st = _styles()
    lines = _quote_lines(order)
    subtotal = _quote_subtotal(lines)
    valid_until = (order.created_at + timedelta(days=7)).strftime("%d %b %Y")

    doc = _document(target, f"Quotation Q-{order.order_number}")
    story = _business_header(
        settings,
        "QUOTATION / PROFORMA",
        f"Quote Q-{order.order_number}  ·  NOT PAID",
    )
    story.append(
        Paragraph(
            "This is a quotation, not a receipt. Prices are valid for the period shown "
            "and do not confirm stock availability.",
            st["DocSubtitle"],
        )
    )
    story.append(
        _table(_quote_meta(order, valid_until), [87 * mm, 87 * mm], grid=False, pad=3)
    )
    story.append(Spacer(1, 8))

    rows = [["#", "Item", "Qty", "Unit price", "Amount"]]
    for index, line in enumerate(lines, start=1):
        rows.append(
            [
                str(index),
                Paragraph(_text(line.item_name), st["Cell"]),
                format_quantity(line.quantity),
                _money(line.sale_price),
                _money(line.line_total),
            ]
        )
    story.append(
        _table(
            rows,
            [8 * mm, 84 * mm, 12 * mm, 34 * mm, 36 * mm],
            header=True,
            align_right=(3, 4),
        )
    )

    totals = [["Estimated subtotal", _money(subtotal)]]
    total_table = _table(totals, [130 * mm, 44 * mm], align_right=(1,), grid=False, pad=2)
    total_table.setStyle(TableStyle([
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, colors.HexColor("#333333")),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(Spacer(1, 4))
    story.append(total_table)
    story.append(
        Paragraph(
            f"<b>Estimated total in words:</b> {_text(_amount_in_words(subtotal))}",
            st["Note"],
        )
    )
    story.append(
        Paragraph(
            "Delivery charges and any discount are confirmed when the order is approved.",
            st["Note"],
        )
    )

    instructions = (settings.payment_instructions or "").strip()
    story.append(Paragraph("How to pay", st["Section"]))
    story.append(
        Paragraph(
            _text(instructions or "Contact the business for payment details."),
            st["Note"],
        )
    )

    footer_text = (
        (settings.receipt_footer or "").strip()
        or "Thank you for your business."
    )
    story.append(Paragraph("Terms &amp; notes", st["Section"]))
    story.append(Paragraph(_text(footer_text), st["Note"]))

    qr = _qr(
        f"Quotation Q-{order.order_number}\nEstimated total {_money(subtotal)}",
        32 * mm,
    )
    if qr is not None:
        bottom = Table(
            [[Paragraph("Scan to view the quotation reference.", st["CellSmall"]), qr]],
            colWidths=[140 * mm, 34 * mm],
        )
        bottom.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (1, 0), "RIGHT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        story.append(Spacer(1, 4))
        story.append(bottom)

    doc.build(
        story,
        onFirstPage=lambda canvas, doc: _page_footer(canvas, doc, settings),
        onLaterPages=lambda canvas, doc: _page_footer(canvas, doc, settings),
    )


def generate_quote_thermal(order, target) -> None:
    settings = BusinessSetting.get()
    st = _styles()
    lines = _quote_lines(order)
    subtotal = _quote_subtotal(lines)
    valid_until = (order.created_at + timedelta(days=7)).strftime("%d %b %Y")

    doc = _thermal_doc(target, f"Thermal quotation Q-{order.order_number}", len(lines))
    story = _thermal_header(
        settings, "QUOTATION", f"Quote Q-{order.order_number} · NOT PAID"
    )
    story.append(Paragraph(f"Date: {_dt(order.created_at)}", st["TSmall"]))
    story.append(Paragraph(f"Valid until: {valid_until}", st["TSmall"]))
    story.append(Paragraph(f"Customer: {_text(_customer_name(order))}", st["TSmall"]))
    story.append(
        Paragraph(
            f"Prepared by: {_text(order.created_by.full_name or order.created_by.username if order.created_by else '')}",
            st["TSmall"],
        )
    )
    story.append(Spacer(1, 3))
    story.append(_thermal_items(lines))
    story.append(Spacer(1, 3))
    story.append(_thermal_totals([["Estimated subtotal", _money(subtotal)]]))
    story.append(
        Paragraph(
            f"Estimated total in words: {_text(_amount_in_words(subtotal))}",
            st["TSmall"],
        )
    )
    story.append(
        Paragraph(
            "Delivery and discounts are confirmed when the order is approved.",
            st["TSmall"],
        )
    )
    story.append(Paragraph("How to pay", st["TText"]))
    story.append(
        Paragraph(
            _text(
                (settings.payment_instructions or "").strip()
                or "Contact the business for payment details."
            ),
            st["TSmall"],
        )
    )
    footer_text = (
        (settings.receipt_footer or "").strip()
        or "Thank you for your business."
    )
    story.append(Paragraph("Terms &amp; notes", st["TText"]))
    story.append(Paragraph(_text(footer_text), st["TSmall"]))
    qr = _thermal_qr(
        f"Quotation Q-{order.order_number}\nEstimated total {_money(subtotal)}"
    )
    if qr is not None:
        story.append(qr)
    doc.build(story)


def generate_quote_pdf(order, target, *, thermal: bool = False) -> None:
    if thermal:
        generate_quote_thermal(order, target)
    else:
        generate_quote(order, target)


# ══════════════════════════════════════════════════════════════
# Dealer / supplier report (internal)
# ══════════════════════════════════════════════════════════════

def generate_supplier_report(approval: Approval, target) -> None:
    order = approval.order
    settings = BusinessSetting.get()
    st = _styles()
    lines = _sorted_lines(approval)

    doc = _document(target, f"Dealer supplier report {approval.receipt_number}")
    story = _business_header(
        settings,
        "DEALER SUPPLIER REPORT",
        f"Receipt {approval.receipt_number}  ·  Order {order.order_number}",
    )
    story.append(
        Paragraph(
            "<font color='#9b1c1c'><b>INTERNAL - NOT FOR CUSTOMER</b></font>",
            st["DocSubtitle"],
        )
    )

    meta = [
        [
            Paragraph(
                f"<b>Approved</b><br/>{_dt(approval.approved_at)}", st["Cell"]
            ),
            Paragraph(
                f"<b>Approved by</b><br/>"
                f"{_text(approval.approved_by.full_name or approval.approved_by.username if approval.approved_by else '')}",
                st["Cell"],
            ),
        ],
        [
            Paragraph(
                f"<b>Customer</b><br/>{_text(_customer_name(order))}", st["Cell"]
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
    story.append(
        Paragraph(
            "Where each item is sourced (supplier payment schedule)", st["Section"]
        )
    )
    rows = [["Item", "Supplier", "Qty", "Unit cost", "Supplier payment details / status"]]
    for line in lines:
        supplier = line.supplier.name if line.supplier else (line.supplier_name or "- no supplier -")
        detail_parts = []
        if line.supplier:
            if line.supplier.category:
                detail_parts.append(f"Category: {line.supplier.category}")
            if line.supplier.contact_summary:
                detail_parts.append(f"Contact: {line.supplier.contact_summary}")
            if line.supplier.payment_methods:
                detail_parts.append(f"Payment modes: {line.supplier.payment_methods}")
        details = (line.supplier_payment_instructions or "").strip()
        if not details and line.supplier:
            details = (line.supplier.payment_instructions or "").strip()
        if details:
            detail_parts.append(details)
        elif not (line.supplier and line.supplier.payment_methods):
            detail_parts.append("No payment instructions recorded.")
        details_html = "<br/>".join(_text(part) for part in detail_parts)
        status = "PAID" if line.supplier_paid else "UNPAID"
        if line.supplier_paid and line.supplier_payment_reference:
            status += f" (ref: {line.supplier_payment_reference})"
        item_label = line.item_name + (" [LOSS]" if line.is_loss else "")
        rows.append(
            [
                Paragraph(_text(item_label), st["Cell"]),
                Paragraph(_text(supplier), st["Cell"]),
                format_quantity(line.quantity),
                _money(line.cost_price),
                Paragraph(f"<b>{status}</b><br/>{details_html}", st["CellSmall"]),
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
                format_quantity(line.quantity),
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

    unpaid = [line for line in lines if not line.supplier_paid]
    if unpaid:
        owed = sum((line.line_cost for line in unpaid), Decimal("0.00"))
        story.append(Spacer(1, 8))
        story.append(
            Paragraph(
                f"<b>Outstanding supplier payments:</b> {len(unpaid)} item(s), "
                f"total {_money(owed)}. Mark them paid from the Supplier Payments page.",
                st["Note"],
            )
        )

    story.append(Spacer(1, 12))
    story.append(
        Paragraph(
            "Internal document - contains supplier costs and profit. Do not give to the customer.",
            st["Note"],
        )
    )
    doc.build(
        story,
        onFirstPage=lambda canvas, doc: _page_footer(canvas, doc, settings),
        onLaterPages=lambda canvas, doc: _page_footer(canvas, doc, settings),
    )


# ══════════════════════════════════════════════════════════════
# Entry point used by the approval route
# ══════════════════════════════════════════════════════════════

def generate_documents(approval: Approval) -> list:
    """
    Generate the customer A4 receipt, customer thermal receipt and dealer report.
    Returns [{"kind": ..., "filename": ...}, ...]. Raises on failure.
    """
    folder = current_app.config["DOCUMENTS_DIR"]
    os.makedirs(folder, exist_ok=True)

    receipt = approval.receipt_number.replace("/", "-")
    customer_name = f"customer-{receipt}.pdf"
    thermal_name = f"customer-thermal-{receipt}.pdf"
    supplier_name = f"dealer-{receipt}.pdf"

    customer_path = os.path.join(folder, customer_name)
    thermal_path = os.path.join(folder, thermal_name)
    supplier_path = os.path.join(folder, supplier_name)
    paths = (customer_path, thermal_path, supplier_path)

    try:
        generate_customer_receipt(approval, customer_path)
        generate_customer_receipt_thermal(approval, thermal_path)
        generate_supplier_report(approval, supplier_path)
    except Exception:
        for path in paths:
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass
        raise

    return [
        {"kind": "customer", "filename": customer_name},
        {"kind": "customer_thermal", "filename": thermal_name},
        {"kind": "supplier", "filename": supplier_name},
    ]
