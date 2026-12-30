# SimPOS — Dropshipping POS, Receipts & Dealer Profit Reports

A Flask + SQLAlchemy web app for a single-dealer dropshipping business. Items are sourced
from different suppliers; a customer order can mix suppliers. When an order is approved
(**approved = paid**), the app generates three immutable PDFs:

1. **Customer receipt (A4)** — professional business header, items, totals, amount in words,
   and **How to pay** instructions. Supplier costs and profit are never shown.
2. **Customer receipt (80 mm thermal)** — compact till-roll version of the same receipt.
3. **Dealer supplier report (A4, internal)** — where each item is sourced, supplier contact
   and payment details, supplier payment status, and a profit summary (supplier cost vs
   resale price).

Draft orders can also generate an **A4 or thermal quotation/proforma** on demand. Quotes
are customer-facing (no supplier cost or profit) and are not stored because the draft can
still change.

There is no stock tracking: the dealer/cashier verifies availability with the supplier.

---

## Features

| Area | Details |
|---|---|
| **Accounts** | Roles: `admin`, `dealer`, `cashier`. Dealer/cashier manage and approve **only their own** orders; admin does everything. |
| **Login page** | Branded split-screen sign-in page with uploaded logo, business name, tagline, password visibility toggle and copyable local-network URL for opening the app from another computer. |
| **Catalog** | Saved items with supplier, buying price and previous sale price. Search by typing. |
| **Item records** | Open an item (or its clock icon) to see how it was sold: date, order/receipt, customer, quantity, unit price, revenue, cost, profit, seller and status. Sold, pending and all-record views are included. |
| **Suppliers** | Supplier directory with contact person, phone, email, category (what they supply), payment modes and payment details/instructions. |
| **Supplier discovery** | While typing a new item, the app suggests suppliers already linked to similar saved items. You can pick one, create a new supplier inline, or save the item without a supplier. |
| **Orders** | One order can contain items from many suppliers. Draft/quote → approve selected lines (partial approval supported) → approved/paid. |
| **Approval** | Records the customer payment method + reference, assigns supplier/payment snapshots, and generates the A4 receipt, thermal receipt and dealer report. Missing suppliers trigger a reminder before approval. |
| **Supplier payments** | Pay-per-item report. Search by order or receipt number, see each supplier's payment instructions, and mark one item or several selected items paid/unpaid with a reference. |
| **Profit** | Per-line profit `(resale − supplier cost) × qty`; full margin shown. Order discounts reduce profit; shipping is pass-through. Reports by order and by supplier. |
| **Loss checks** | Items with a sale price below supplier cost are flagged while building the order, on the order page, in the catalog and in reports. Approval is blocked unless *Approve at a loss* is explicitly ticked. |
| **CSV** | Export the full item catalog to CSV. Import an order from CSV into a new draft: map arbitrary column headings, include quantities, supplier, buying price and sale price. Missing catalog items and suppliers are created automatically. |
| **Audit** | Approvals are immutable. Admin can void an approval to reopen its items; old PDFs are retained and excluded from reports. |
| **PDFs** | Generated server-side with ReportLab: A4 + 80 mm thermal receipts, A4 dealer report, and on-demand A4/thermal quotes. Issued approval PDFs are stored under `instance/documents/`. |
| **Branding** | Business name, tagline, address, phone, email, website, KRA PIN, VAT number, logo, payment instructions and receipt footer under **Admin → Business settings**. |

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

### Run on Termux and open it from another computer

The app binds to `0.0.0.0`, so a phone running Termux can serve the POS to another
computer on the same Wi-Fi network. No React build step is needed; the browser only
loads the normal server-rendered pages. Bootstrap and Bootstrap Icons are vendored
under `static/vendor/`, so the interface also works with no internet connection.

```bash
# One-time setup in Termux
pkg install python
pip install -r requirements.txt

# Keep Android from sleeping while the server is running
termux-wake-lock

# Start the app (it prints the Local and Network addresses)
# Use production mode when other devices can reach it; this disables the debugger.
FLASK_ENV=production python app.py
```

Find the phone's Wi-Fi address if needed:

```bash
ip addr show wlan0
# or: ifconfig wlan0
```

Then open `http://<phone-ip>:5000` on the other computer, for example
`http://192.168.1.25:5000`. The login page also shows this local-network address at the
bottom, with a button to copy it, so you can share it without running a terminal command.

- Both devices must be on the same Wi-Fi network.
- If the other computer cannot connect, check that the router is not using client/AP
  isolation and that Android battery optimisation is not stopping Termux.
- A DHCP reservation (static IP) for the phone makes the address stable.
- To keep the server running after closing the Termux session:
  `nohup env FLASK_ENV=production python app.py > simpos.log 2>&1 &`
- This is a local-network setup, not an internet-facing deployment. Anyone on the same
  network who knows the address can reach the login page, so use strong passwords.
- Back up `instance/` regularly (database, uploaded logo and generated PDFs).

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
| `BRANDING_DIR` | `instance/branding` | Where the uploaded business logo is stored |
| `ADMIN_USERNAME` | `admin` | Used only when creating the first admin |
| `ADMIN_PASSWORD` | `admin123` | Used only when creating the first admin |
| `FLASK_ENV` | `development` | `production` disables debug mode |

You can put these in a `.env` file; `python-dotenv` is installed.

---

## Workflow

1. **Create users** (admin) under **Admin → Users**.
2. Set the business **name, tagline, address, phone, email, website, KRA PIN, VAT number,
   logo, default payment instructions and receipt footer** under **Admin → Business settings**.
3. Add **suppliers** under **Suppliers**: name, category (what they supply), contact person,
   phone, email, payment modes and payment details/instructions.
4. **New order**:
   - Search saved items and add them to the order.
   - For a new item, click **New item**. As you type, suppliers already linked to similar
     saved items are suggested. Pick one, create a new supplier, or leave it blank.
   - Adjust quantity (whole or fractional, e.g. 0.5), supplier cost and sale price per
     line. Any line selling below supplier cost is highlighted and listed in a loss warning.
   - Save the draft.
5. On the order page:
   - Assign suppliers to any items that still need one.
   - Select the pending lines to approve (all are selected by default). Click a row or tick
     the boxes to choose any number of items.
   - Enter the customer payment method, reference, discount, shipping and the customer
     payment instructions.
   - Review any loss warning. Tick **Approve at a loss** only if you intend to sell below cost.
   - **Approve selected & generate receipts**.
6. Download the **customer receipt (A4)**, **customer receipt (80 mm thermal)** and
   **dealer profit report** from the approval card. While the order is still a draft, use
   the **Quotation** menu to download an A4 or thermal quotation/proforma.
7. Use **Supplier payments** to search by order/receipt, view each supplier's payment
   instructions, and tick several rows to mark them paid or unpaid in one action.
8. Use **Reports** for revenue, supplier cost, profit, margin, profit by order/supplier and
   outstanding supplier payments.
9. Open **Catalog**, then click an item name or its clock icon, to see the item's sales
   records and performance summary. Dealers/cashiers see records from their own orders only;
   admin sees all orders.

### Import an order from CSV

Go to **Orders → Import order CSV** and upload a file. The app reads the heading row and
lets you map any column to item name, quantity, supplier, buying price or sale price.
Use the **CSV template** link for the expected layout:

```csv
item_name,quantity,supplier,cost_price,sale_price
USB-C phone charger,2,Acme Suppliers,500.00,750.00
```

Each row becomes a line on a new draft order, which you can review and approve normally.
Missing catalog items and suppliers are created automatically; existing catalog prices are
not overwritten (the CSV values apply to that order line). Quantities can be fractional
(for example `0.5`). If no quantity column is mapped, every row defaults to quantity 1.

### Lifecycle

```
DRAFT ──(approve selected lines)──► PARTIAL / APPROVED (paid)
  │                                      │
  └──(cancel)──► CANCELLED               └──(admin voids approval)──► DRAFT again
```

- **Approved = paid**: approving a batch records the customer payment and issues the receipts.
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
├── app.py              Application factory, config, seed admin, schema upgrade, LAN URL
├── extensions.py       db / migrate / login_manager
├── models.py           User, BusinessSetting, Supplier, Item, Order, OrderLine,
│                       Approval, OrderDocument
├── auth.py             Login / logout
├── catalog.py          Item + supplier pages, forms and JSON APIs
├── orders.py           Order builder, approvals, documents, quotes, supplier payments
├── reports.py          Profit / sales reporting
├── admin.py            Users, business profile and logo upload
├── pdfgen.py           ReportLab A4 + 80 mm thermal receipts, quotes, dealer report
├── utils.py            Validation, money, permissions, Jinja helpers
├── templates/
│   ├── base.html, login.html, error.html
│   ├── order_form.html, order_detail.html, orders.html, order_import.html
│   ├── items.html, item_records.html, suppliers.html
│   ├── supplier_payments.html, reports.html
│   └── users.html, settings.html
├── static/
│   ├── app.js          Shared toasts/helpers
│   ├── order_form.js   Order builder
│   ├── order_import.js CSV heading mapper
│   ├── style.css
│   └── vendor/         Local Bootstrap CSS/JS and Bootstrap Icons (offline use)
└── requirements.txt
```

Generated PDFs are written to `instance/documents/`, the uploaded logo to
`instance/branding/`, and approval PDFs are only downloadable by the order owner or an
administrator. Quotations are generated on demand and never stored.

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
| Import draft orders from CSV | ✅ | ✅ own orders |
| Export catalog to CSV | ✅ | ✅ |
| View item sales records | all items | own orders only |
| Delete catalog items / suppliers | ✅ | ❌ |
| Mark supplier payments | ✅ | own orders |

---

## Production notes

- Set `SECRET_KEY` to a long random string and change the seeded admin password.
- Use `DATABASE_URL=postgresql://...`.
- Persist `instance/` (database, logo and generated PDFs), e.g. mount a volume.
- Serve with **Gunicorn**: `gunicorn -w 4 "app:app"`.
- Put **Nginx** in front for static files and SSL termination.
- Do not delete `instance/documents/` — those are the immutable issued receipts.
- Do not delete `instance/branding/` while a logo is configured.
- New business-setting columns are added automatically to an existing SQLite database on
  startup, so no migration command is needed on Termux. Back up the database first when
  upgrading a production instance.
- CSRF protection and email/WhatsApp delivery are not included in this iteration.
