# POS System

A fully functional, web-based **Point of Sale** system built with **Flask + SQLAlchemy** (backend) and **Bootstrap 5 + jsPDF** (frontend).

---

## Features

| Area | Details |
|---|---|
| **Inventory** | Add, edit, delete, restock items; live stock badges |
| **Cart** | Per-item sell price + quantity; real-time totals |
| **Checkout** | Atomic stock reduction; sale record created in one DB transaction |
| **Shop name** | Default stored in DB; per-receipt override via checkbox |
| **Receipts** | Client-side PDF via jsPDF; A4 or 80 mm thermal format |
| **History** | Paginated list of all sales; re-download any past receipt |

---

## Project Structure

```
pos_system/
├── app.py              ← Application factory + dev entry point
├── extensions.py       ← Shared db & migrate instances (avoids circular imports)
├── models.py           ← SQLAlchemy ORM models
├── routes.py           ← All Flask routes (page + JSON API)
├── requirements.txt
├── README.md
├── templates/
│   ├── base.html       ← Shared navbar, Bootstrap/jsPDF CDN links
│   ├── index.html      ← Main POS page (inventory + cart)
│   └── history.html    ← Transaction history + receipt viewer
└── static/
    ├── receipt.js      ← Shared jsPDF receipt generation (used by both pages)
    ├── pos.js          ← Main POS page logic
    ├── history.js      ← History page logic
    └── style.css       ← Custom styles
```

---

## Quick Start

### 1. Clone / copy the project

```bash
git clone <repo-url> pos_system
cd pos_system
```

### 2. Create a virtual environment

```bash
python -m venv venv
# macOS / Linux
source venv/bin/activate
# Windows
venv\Scripts\activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. (Optional) Set environment variables

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///pos.db` | Use `postgresql://...` for Postgres |
| `SECRET_KEY` | `change-me-in-production` | Set a long random string in production |
| `FLASK_ENV` | `development` | Set `production` to disable debug mode |

You can create a `.env` file and `python-dotenv` will pick it up automatically:

```dotenv
DATABASE_URL=sqlite:///pos.db
SECRET_KEY=super-secret-key-here
FLASK_ENV=development
```

### 5. Initialise the database

**Option A – auto-create (simplest, uses `db.create_all` on startup):**

```bash
python app.py
# The DB and all tables are created automatically on first run.
```

**Option B – Flask-Migrate (recommended for production / schema changes):**

```bash
export FLASK_APP=app.py
flask db init        # only needed once
flask db migrate -m "initial schema"
flask db upgrade
```

### 6. Run the development server

```bash
python app.py
```

Open your browser at **http://localhost:5000**

---

## API Reference

### Inventory

| Method | URL | Body / Params | Returns |
|---|---|---|---|
| `GET` | `/api/items` | — | `{ success, items[] }` |
| `POST` | `/api/item` | `{ name, purchase_price, stock }` | `{ success, item }` |
| `PUT` | `/api/item/<id>` | `{ name?, purchase_price?, stock_adjust? }` | `{ success, item }` |
| `DELETE` | `/api/item/<id>` | — | `{ success, message }` |

### Checkout

| Method | URL | Body | Returns |
|---|---|---|---|
| `POST` | `/api/checkout` | `{ shop_name, cart: [{item_id, quantity, selling_price}] }` | `{ success, sale }` |

### Sales history

| Method | URL | Returns |
|---|---|---|
| `GET` | `/api/sales` | `{ success, total, sales[] }` |
| `GET` | `/api/sale/<id>` | `{ success, sale }` with `items[]` |

### Shop settings

| Method | URL | Body | Returns |
|---|---|---|---|
| `GET` | `/api/shop/default` | — | `{ success, default_shop_name }` |
| `POST` | `/api/shop/default` | `{ default_shop_name }` | `{ success, default_shop_name }` |

---

## Workflow

1. **Add items** to inventory (Name, Purchase Price, Initial Stock).
2. On the **POS page**, enter a **Selling Price** and **Quantity** for each item you want to sell, then click **Add to Cart**.
3. Review the cart. Optionally override the shop name for this receipt.
4. Click **Checkout** → confirm → stock is decremented atomically.
5. A **receipt modal** appears – choose **A4** or **80 mm**, then **Download PDF**.
6. Visit **History** to see all past sales and regenerate any receipt.

---

## Dependencies

| Package | Version | Purpose |
|---|---|---|
| Flask | 3.0.x | Web framework |
| Flask-SQLAlchemy | 3.1.x | ORM |
| Flask-Migrate | 4.0.x | DB migrations (Alembic) |
| python-dotenv | 1.0.x | `.env` file support |
| **CDN (frontend)** | | |
| Bootstrap 5.3 | CDN | UI components |
| Bootstrap Icons | CDN | Icons |
| jsPDF 2.5.1 | CDN | Client-side PDF |
| jspdf-autotable 3.8.2 | CDN | Table plugin for jsPDF |

---

## Production Notes

- Set `SECRET_KEY` to a long, random string.
- Use `DATABASE_URL=postgresql://...` and run `flask db upgrade`.
- Serve with **Gunicorn**: `gunicorn -w 4 "app:app"`.
- Put **Nginx** in front for static files and SSL termination.
- Disable debug mode: `FLASK_ENV=production`.
