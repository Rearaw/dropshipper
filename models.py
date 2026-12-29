"""
models.py – SQLAlchemy ORM models for the dropshipping POS / order system.

Domain overview
───────────────
User            A staff account (admin / dealer / cashier).
BusinessSetting Singleton: business profile, branding and payment instructions.
Supplier        A source of goods, with payment instructions.
Item            Catalog item: default supplier, cost price, last sale price.
Order           A quote/order header owned by one user.
OrderLine       One item on an order, with supplier + cost + sale price snapshots.
Approval        A paid event. Approving lines creates one approval and three PDFs
                (A4 receipt + thermal receipt + internal dealer profit report).
OrderDocument   Stored PDF generated for an approval.

Stock is intentionally NOT tracked: in this dropshipping model the
dealer/admin/cashier verifies availability directly with the supplier.
"""
import os
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from flask import current_app
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db


def now() -> datetime:
    """Local server time (single-server app)."""
    return datetime.now()


def zero() -> Decimal:
    return Decimal("0.00")


# ══════════════════════════════════════════════════════════════
# Users
# ══════════════════════════════════════════════════════════════

class User(UserMixin, db.Model):
    __tablename__ = "user"

    ROLE_ADMIN = "admin"
    ROLE_DEALER = "dealer"
    ROLE_CASHIER = "cashier"
    ROLES = (ROLE_ADMIN, ROLE_DEALER, ROLE_CASHIER)
    ROLE_LABELS = {
        ROLE_ADMIN: "Administrator",
        ROLE_DEALER: "Dealer",
        ROLE_CASHIER: "Cashier",
    }

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    normalized_username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default=ROLE_CASHIER)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return self.role == self.ROLE_ADMIN

    @property
    def role_label(self) -> str:
        return self.ROLE_LABELS.get(self.role, self.role.title())

    def can_manage_order(self, order: "Order") -> bool:
        """Admin can manage every order; everyone else only their own."""
        return self.is_admin or order.created_by_id == self.id

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "role": self.role,
            "role_label": self.role_label,
            "is_active": self.is_active,
        }


# ══════════════════════════════════════════════════════════════
# Business settings (singleton)
# ══════════════════════════════════════════════════════════════

class BusinessSetting(db.Model):
    """Dealer identity used on customer receipts and payment instructions."""
    __tablename__ = "business_setting"

    id = db.Column(db.Integer, primary_key=True)
    business_name = db.Column(db.String(150), nullable=False, default="My Business")
    tagline = db.Column(db.String(200), nullable=False, default="")
    payment_instructions = db.Column(db.Text, nullable=False, default="")
    address = db.Column(db.Text, nullable=False, default="")
    phone = db.Column(db.String(50), nullable=False, default="")
    email = db.Column(db.String(120), nullable=False, default="")
    website = db.Column(db.String(120), nullable=False, default="")
    kra_pin = db.Column(db.String(50), nullable=False, default="")
    vat_number = db.Column(db.String(50), nullable=False, default="")
    logo_filename = db.Column(db.String(255), nullable=False, default="")
    receipt_footer = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=now, onupdate=now)

    @property
    def logo_path(self):
        """Absolute path to the uploaded logo, or None when unavailable."""
        if not self.logo_filename:
            return None
        folder = current_app.config.get("BRANDING_DIR", "")
        if not folder:
            return None
        path = os.path.join(folder, os.path.basename(self.logo_filename))
        return path if os.path.isfile(path) else None

    @property
    def contact_lines(self) -> list:
        lines = []
        if self.address:
            lines.append(self.address)
        phone_email = " | ".join(
            value for value in (self.phone, self.email) if value
        )
        if phone_email:
            lines.append(phone_email)
        if self.website:
            lines.append(self.website)
        tax_bits = []
        if self.kra_pin:
            tax_bits.append(f"KRA PIN: {self.kra_pin}")
        if self.vat_number:
            tax_bits.append(f"VAT No: {self.vat_number}")
        if tax_bits:
            lines.append(" | ".join(tax_bits))
        return lines

    @classmethod
    def get(cls) -> "BusinessSetting":
        """Return the singleton row, creating it if needed."""
        setting = db.session.get(cls, 1)
        if setting is None:
            setting = cls(id=1, business_name="My Business", payment_instructions="")
            db.session.add(setting)
            db.session.commit()
        return setting


# ══════════════════════════════════════════════════════════════
# Suppliers
# ══════════════════════════════════════════════════════════════

class Supplier(db.Model):
    __tablename__ = "supplier"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    normalized_name = db.Column(db.String(150), unique=True, nullable=False)
    category = db.Column(db.String(150), nullable=False, default="")
    contact_person = db.Column(db.String(120), nullable=False, default="")
    phone = db.Column(db.String(50), nullable=False, default="")
    email = db.Column(db.String(120), nullable=False, default="")
    payment_methods = db.Column(db.String(200), nullable=False, default="")
    payment_instructions = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=now)

    items = db.relationship("Item", back_populates="supplier", lazy=True)

    @property
    def contact_lines(self) -> list:
        lines = []
        if self.contact_person:
            lines.append(self.contact_person)
        if self.phone:
            lines.append(self.phone)
        if self.email:
            lines.append(self.email)
        return lines

    @property
    def contact_summary(self) -> str:
        return " · ".join(self.contact_lines)

    @property
    def payment_summary(self) -> str:
        bits = [value for value in (self.payment_methods, self.payment_instructions) if value]
        return " · ".join(bits)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "contact_person": self.contact_person,
            "phone": self.phone,
            "email": self.email,
            "payment_methods": self.payment_methods,
            "payment_instructions": self.payment_instructions,
        }


# ══════════════════════════════════════════════════════════════
# Catalog
# ══════════════════════════════════════════════════════════════

class Item(db.Model):
    __tablename__ = "item"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    normalized_name = db.Column(db.String(150), unique=True, nullable=False)
    supplier_id = db.Column(
        db.Integer, db.ForeignKey("supplier.id", ondelete="SET NULL"), nullable=True
    )
    cost_price = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    last_sale_price = db.Column(db.Numeric(12, 2), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now)
    updated_at = db.Column(db.DateTime, nullable=False, default=now, onupdate=now)

    supplier = db.relationship("Supplier", back_populates="items")

    @property
    def is_loss(self) -> bool:
        """True when the last known sale price is below the buying price."""
        return (
            self.last_sale_price is not None
            and self.cost_price is not None
            and self.last_sale_price < self.cost_price
        )

    @property
    def loss_per_unit(self) -> Decimal:
        if not self.is_loss:
            return zero()
        return (self.cost_price - self.last_sale_price).quantize(Decimal("0.01"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier.name if self.supplier else None,
            "cost_price": str(self.cost_price or 0),
            "last_sale_price": str(self.last_sale_price) if self.last_sale_price is not None else None,
            "is_loss": self.is_loss,
        }


# ══════════════════════════════════════════════════════════════
# Orders / quotes
# ══════════════════════════════════════════════════════════════

class Order(db.Model):
    __tablename__ = "order"

    STATUS_DRAFT = "draft"
    STATUS_PARTIAL = "partial"
    STATUS_APPROVED = "approved"
    STATUS_CANCELLED = "cancelled"

    id = db.Column(db.Integer, primary_key=True)
    order_number = db.Column(db.String(40), unique=True, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    customer_name = db.Column(db.String(150), nullable=False, default="")
    customer_phone = db.Column(db.String(50), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(20), nullable=False, default=STATUS_DRAFT)
    created_at = db.Column(db.DateTime, nullable=False, default=now)
    updated_at = db.Column(db.DateTime, nullable=False, default=now, onupdate=now)

    created_by = db.relationship(
        "User", backref=db.backref("orders", lazy=True)
    )
    lines = db.relationship(
        "OrderLine",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderLine.id",
        lazy=True,
    )
    approvals = db.relationship(
        "Approval",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="Approval.id",
        lazy=True,
    )

    @property
    def pending_lines(self) -> list:
        return [l for l in self.lines if l.status == OrderLine.STATUS_PENDING]

    @property
    def approved_lines(self) -> list:
        return [l for l in self.lines if l.status == OrderLine.STATUS_APPROVED]

    @property
    def active_approvals(self) -> list:
        return [a for a in self.approvals if a.status == Approval.STATUS_ACTIVE]

    @property
    def active_total(self) -> Decimal:
        return sum((a.total for a in self.active_approvals), zero())

    @property
    def active_profit(self) -> Decimal:
        return sum((a.total_profit for a in self.active_approvals), zero())

    @property
    def unpaid_supplier_cost(self) -> Decimal:
        return sum(
            (l.line_cost for l in self.approved_lines if not l.supplier_paid), zero()
        )

    @property
    def is_editable(self) -> bool:
        return self.status == Order.STATUS_DRAFT

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "order_number": self.order_number,
            "customer_name": self.customer_name,
            "customer_phone": self.customer_phone,
            "notes": self.notes,
            "status": self.status,
            "created_by": self.created_by.full_name if self.created_by else "",
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M"),
        }


class OrderLine(db.Model):
    __tablename__ = "order_line"

    STATUS_PENDING = "pending"
    STATUS_APPROVED = "approved"
    STATUS_CANCELLED = "cancelled"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False)
    item_id = db.Column(
        db.Integer, db.ForeignKey("item.id", ondelete="SET NULL"), nullable=True
    )
    item_name = db.Column(db.String(150), nullable=False)

    supplier_id = db.Column(
        db.Integer, db.ForeignKey("supplier.id", ondelete="SET NULL"), nullable=True
    )
    supplier_name = db.Column(db.String(150), nullable=False, default="")
    supplier_payment_instructions = db.Column(db.Text, nullable=False, default="")

    # Float so items can be sold in fractional amounts (for example 0.5).
    quantity = db.Column(db.Float, nullable=False, default=1.0)
    cost_price = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    sale_price = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    line_cost = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    line_total = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    line_profit = db.Column(db.Numeric(12, 2), nullable=False, default=zero)

    status = db.Column(db.String(20), nullable=False, default=STATUS_PENDING)
    approval_id = db.Column(db.Integer, db.ForeignKey("approval.id"), nullable=True)

    supplier_paid = db.Column(db.Boolean, nullable=False, default=False)
    supplier_paid_at = db.Column(db.DateTime, nullable=True)
    supplier_payment_reference = db.Column(db.String(120), nullable=False, default="")

    created_at = db.Column(db.DateTime, nullable=False, default=now)

    order = db.relationship("Order", back_populates="lines")
    approval = db.relationship(
        "Approval",
        back_populates="lines",
        foreign_keys=[approval_id],
    )
    supplier = db.relationship("Supplier", lazy=True)

    def recalc(self) -> None:
        quantity = Decimal(str(self.quantity if self.quantity is not None else 0))
        self.line_cost = (
            Decimal(str(self.cost_price)) * quantity
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self.line_total = (
            Decimal(str(self.sale_price)) * quantity
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        self.line_profit = self.line_total - self.line_cost

    @property
    def supplier_label(self) -> str:
        return self.supplier.name if self.supplier else (self.supplier_name or "")

    @property
    def is_loss(self) -> bool:
        """True when this line is sold below supplier cost."""
        return self.line_profit is not None and self.line_profit < 0

    @property
    def loss_amount(self) -> Decimal:
        if not self.is_loss:
            return zero()
        return (-self.line_profit).quantize(Decimal("0.01"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "item_id": self.item_id,
            "item_name": self.item_name,
            "supplier_id": self.supplier_id,
            "supplier_name": self.supplier_label,
            "quantity": self.quantity,
            "cost_price": str(self.cost_price),
            "sale_price": str(self.sale_price),
            "line_total": str(self.line_total),
            "status": self.status,
        }


class Approval(db.Model):
    """A paid event: payment recorded and the immutable documents generated."""
    __tablename__ = "approval"

    STATUS_ACTIVE = "active"
    STATUS_VOID = "void"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("order.id"), nullable=False)
    receipt_number = db.Column(db.String(40), unique=True, nullable=False)
    approved_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    approved_at = db.Column(db.DateTime, nullable=False, default=now)

    payment_method = db.Column(db.String(50), nullable=False, default="Cash")
    payment_reference = db.Column(db.String(120), nullable=False, default="")
    customer_payment_instructions = db.Column(db.Text, nullable=False, default="")

    discount_amount = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    shipping_amount = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    total = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    total_cost = db.Column(db.Numeric(12, 2), nullable=False, default=zero)
    total_profit = db.Column(db.Numeric(12, 2), nullable=False, default=zero)

    status = db.Column(db.String(20), nullable=False, default=STATUS_ACTIVE)
    voided_at = db.Column(db.DateTime, nullable=True)
    voided_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    order = db.relationship("Order", back_populates="approvals")
    approved_by = db.relationship("User", foreign_keys=[approved_by_id], lazy=True)
    voided_by = db.relationship("User", foreign_keys=[voided_by_id], lazy=True)
    lines = db.relationship(
        "OrderLine",
        back_populates="approval",
        foreign_keys="OrderLine.approval_id",
        order_by="OrderLine.id",
        lazy=True,
    )
    documents = db.relationship(
        "OrderDocument",
        back_populates="approval",
        cascade="all, delete-orphan",
        order_by="OrderDocument.id",
        lazy=True,
    )

    @property
    def net_revenue(self) -> Decimal:
        return self.subtotal - self.discount_amount

    @property
    def margin_percent(self) -> Decimal:
        base = self.net_revenue
        if not base:
            return Decimal("0.00")
        return (self.total_profit / base * 100).quantize(Decimal("0.01"))

    def document(self, kind: str):
        for doc in self.documents:
            if doc.kind == kind:
                return doc
        return None


class OrderDocument(db.Model):
    __tablename__ = "order_document"

    KIND_CUSTOMER = "customer"
    KIND_CUSTOMER_THERMAL = "customer_thermal"
    KIND_SUPPLIER = "supplier"

    id = db.Column(db.Integer, primary_key=True)
    approval_id = db.Column(db.Integer, db.ForeignKey("approval.id"), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=now)

    approval = db.relationship("Approval", back_populates="documents")
