"""
models.py – SQLAlchemy ORM models for the POS system.
"""
from datetime import datetime
from extensions import db


class ShopSetting(db.Model):
    """Stores the global default shop name (singleton row, id=1)."""
    __tablename__ = "shop_setting"

    id = db.Column(db.Integer, primary_key=True)
    default_shop_name = db.Column(db.String(100), nullable=False, default="My Main Store")

    def to_dict(self):
        return {"id": self.id, "default_shop_name": self.default_shop_name}


class Item(db.Model):
    """Inventory item: tracks name, cost price, and current stock."""
    __tablename__ = "item"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    purchase_price = db.Column(db.Float, nullable=False)
    stock = db.Column(db.Integer, nullable=False, default=0)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "purchase_price": round(self.purchase_price, 2),
            "stock": self.stock,
        }


class Sale(db.Model):
    """
    Header record for a completed sale (one per checkout).
    Links to SaleItem rows for individual line items.
    """
    __tablename__ = "sale"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.String(20), unique=True, nullable=False)
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    shop_name = db.Column(db.String(100), nullable=False)
    total_amount = db.Column(db.Float, nullable=False)

    # Cascade delete: removing a Sale also removes its SaleItems
    items = db.relationship(
        "SaleItem", backref="sale", cascade="all, delete-orphan", lazy=True
    )

    def to_dict(self, include_items=False):
        data = {
            "id": self.id,
            "transaction_id": self.transaction_id,
            "timestamp": self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "shop_name": self.shop_name,
            "total_amount": round(self.total_amount, 2),
        }
        if include_items:
            data["items"] = [i.to_dict() for i in self.items]
        return data


class SaleItem(db.Model):
    """One line of a sale: which item, how many, at what price."""
    __tablename__ = "sale_item"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sale.id"), nullable=False)
    item_name = db.Column(db.String(100), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    selling_price = db.Column(db.Float, nullable=False)
    line_total = db.Column(db.Float, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "item_name": self.item_name,
            "quantity": self.quantity,
            "selling_price": round(self.selling_price, 2),
            "line_total": round(self.line_total, 2),
        }
