# SimPOS — Dropshipping POS, Receipts & Dealer Profit Reports

A Flask + SQLAlchemy web app for a single-dealer dropshipping business. Items are sourced
from different suppliers; a customer order can mix suppliers. When an order is approved
(**approved = paid**), the app generates two immutable PDFs:

1. **Customer receipt** — summarised items, totals, and how to pay the dealer.
2. **Dealer supplier report** — internal document showing where each item is sourced,
   the supplier's payment instructions, the supplier payment status, and a profit summary
   (supplier cost vs resale price).

There is no stock tracking: the dealer/cashier verifies availability with the supplier.

---

## Features

| Area | Details |
|---|---|
| **Accounts** | Roles: `admin`, `dealer`, `cashier`. Dealer/cashier manage and approve **only their own** orders; admin does everything. |
| **Catalog** | Saved items with supplier, buying price and previous sale price. Search by typing. |
| **Supplier discovery** | While typing a new item, the app suggests suppliers already linked to similar saved items. You can pick one, create a new supplier inline, or save the item without a supplier. |
| **Orders** | One order can contain items from many suppliers. Draft/quote → approve selected lines (partial approval supported) → approved/paid. |
| **Approval** | Records the customer payment method + reference, assigns supplier/payment snapshots, and generates both PDFs. Missing suppliers trigger a reminder before approval. |
| **Supplier payments** | Pay-per-item report. Search by order or receipt number, click an item to see the supplier's payment instructions, and mark it paid/unpaid with a reference. |
| **Profit** | Per-line profit `(resale − supplier cost) × qty`; full margin shown. Order discounts reduce profit; shipping is pass-through. Reports by order and by supplier. |
| **Loss checks** | Items with a sale price below supplier cost are flagged while building the order, on the order page, in the catalog and in reports. Approval is blocked unless *Approve at a loss* is explicitly ticked. |
| **CSV** | Export the full item catalog to CSV. Admins can import items from CSV (supplier, buying price and last sale price); missing suppliers are created automatically. |
| **Audit** | Approvals are immutable. Admin can void an approval to reopen its items; old PDFs are retained and excluded from reports. |
| **PDFs** | Generated server-side with ReportLab and stored under `instance/documents/`. |

---

## Quick start

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

pip install -r requirements.txt
python app.py
```

Open **http://localhost:5000**.

On first run the database is created and a first administrator is seeded:

- Username: `admin`
- Password: `admin123`

Set `ADMIN_USERNAME` / `ADMIN_PASSWORD` before the first run to change this, and change the
password after signing in. Create dealer/cashier accounts under **Admin → Users**.

---

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///instance/simpos.db` | Use `postgresql://...` for Postgres |
| `SECRET_KEY` | `change-me-in-production` | Set a long random string in production |
| `CURRENCY_SYMBOL` | `KSh` | Printed on documents and in the UI (defaults to Kenyan shillings) |
| `DOCUMENTS_DIR` | `instance/documents` | Where generated PDFs are stored |
| `ADMIN_USERNAME` | `admin` | Used only when creating the first admin |
| `ADMIN_PASSWORD` | `admin123` | Used only when creating the first admin |
| `FLASK_ENV` | `development` | `production` disables debug mode |

You can put these in a `.env` file; `python-dotenv` is installed.

---

## Workflow

1. **Create users** (admin) under **Admin → Users**.
2. Set the dealer's **business name** and default customer payment instructions under
   **Admin → Business settings**.
3. Add **suppliers** (name + payment instructions) under **Suppliers**.
4. **New order**:
   - Search saved items and add them to the order.
   - For a new item, click **New item**. As you type, suppliers already linked to similar
     saved items are suggested. Pick one, create a new supplier, or leave it blank.
   - Adjust quantity, supplier cost and sale price per line. Any line selling below
     supplier cost is highlighted and listed in a loss warning.
   - Save the draft.
5. On the order page:
   - Assign suppliers to any items that still need one.
   - Select the pending lines to approve (all are selected by default).
   - Enter the customer payment method, reference, discount, shipping and the customer
     payment instructions.
   - Review any loss warning. Tick **Approve at a loss** only if you intend to sell below cost.
   - **Approve selected & generate receipts**.
6. Download the **customer receipt** and **dealer profit report** from the approval card.
7. Use **Supplier payments** to search by order/receipt, view each supplier's payment
   instructions, and mark items paid.
8. Use **Reports** for revenue, supplier cost, profit, margin, profit by order/supplier and
   outstanding supplier payments.

### Lifecycle

```
DRAFT ──(approve selected lines)──► PARTIAL / APPROVED (paid)
  │                                      │
  └──(cancel)──► CANCELLED               └──(admin voids approval)──► DRAFT again
```

- **Approved = paid**: approving a batch records the customer payment and issues a receipt.
- **Partial approval**: approve some pending lines now, the rest later; each batch gets its
  own receipt number and PDFs.
- **Editing**: drafts are editable. After approval, an admin must void the approval to edit
  the order again. Voided approval PDFs are kept for audit but excluded from reports.
- **Missing supplier**: approval is blocked until a supplier is assigned or
  *Approve anyway* is ticked. Items without a supplier cannot be paid to a supplier.
- **Loss items**: approval is blocked until *Approve at a loss* is ticked. The customer
  receipt never shows cost or profit; the internal dealer report marks loss lines.

---

## Project structure

```
simpos/
├── app.py              Application factory, config, seed admin
├── extensions.py       db / migrate / login_manager
├── models.py           User, BusinessSetting, Supplier, Item, Order, OrderLine,
│                       Approval, OrderDocument
├── auth.py             Login / logout
├── catalog.py          Item + supplier pages, forms and JSON APIs
├── orders.py           Order builder, approvals, documents, supplier payments
├── reports.py          Profit / sales reporting
├── admin.py            Users and business settings
├── pdfgen.py           ReportLab customer receipt + dealer report
├── utils.py            Validation, money, permissions, Jinja helpers
├── templates/
│   ├── base.html, login.html, error.html
│   ├── order_form.html, order_detail.html, orders.html
│   ├── items.html, suppliers.html
│   ├── supplier_payments.html, reports.html
│   └── users.html, settings.html
├── static/
│   ├── app.js          Shared toasts/helpers
│   ├── order_form.js   Order builder
│   └── style.css
└── requirements.txt
```

Generated PDFs are written to `instance/documents/` and are only downloadable by the order
owner or an administrator.

---

## JSON APIs used by the order builder

| Method | URL | Purpose |
|---|---|---|
| `GET` | `/api/items?q=` | Search catalog items |
| `POST` | `/api/items` | Create a catalog item |
| `GET` | `/api/suppliers?q=` | Search suppliers |
| `POST` | `/api/suppliers` | Create a supplier |
| `GET` | `/api/suppliers/suggest?item_name=` | Suggest suppliers + similar items for a typed name |
| `POST` | `/api/orders` | Save a draft order |
| `PUT` | `/api/orders/<id>` | Update a draft order |

Approval, cancellation, voiding, supplier assignment and supplier payments are regular
server-rendered form posts with redirects.

---

## Permissions

| Action | Admin | Dealer / Cashier |
|---|---|---|
| Create / edit own orders | ✅ | ✅ |
| Approve own orders | ✅ | ✅ |
| Approve someone else's order | ✅ | ❌ |
| View all orders / reports | ✅ | own only |
| Void an approval | ✅ | ❌ |
| Manage users / business settings | ✅ | ❌ |
| Add/edit catalog items and suppliers | ✅ | ✅ |
| Import catalog items from CSV | ✅ | ❌ |
| Export catalog to CSV | ✅ | ✅ |
| Delete catalog items / suppliers | ✅ | ❌ |
| Mark supplier payments | ✅ | own orders |

---

## Production notes

- Set `SECRET_KEY` to a long random string and change the seeded admin password.
- Use `DATABASE_URL=postgresql://...`.
- Persist `instance/` (database + generated PDFs), e.g. mount a volume.
- Serve with **Gunicorn**: `gunicorn -w 4 "app:app"`.
- Put **Nginx** in front for static files and SSL termination.
- Do not delete `instance/documents/` — those are the immutable issued receipts.
- CSRF protection and email/WhatsApp delivery are not included in this iteration.
