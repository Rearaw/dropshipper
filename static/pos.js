/**
 * pos.js  –  Main POS page logic.
 *
 * Responsibilities:
 *   • Load & render inventory table
 *   • Add / Edit / Delete items
 *   • Cart management (add, remove, totals)
 *   • Checkout (POST /api/checkout)
 *   • Receipt modal after checkout
 *   • Default shop name management
 */

"use strict";

/* ── State ──────────────────────────────────────────────── */

/** @type {Array<{id,name,purchase_price,stock}>} */
let inventory = [];

/**
 * Cart items.
 * @type {Array<{itemId,name,quantity,sellingPrice,lineTotal}>}
 */
let cart = [];

/** Sale data returned after successful checkout (used for receipt). */
let lastSale = null;

/* ── DOM refs ───────────────────────────────────────────── */

const inventoryBody = document.getElementById("inventoryBody");
const cartBody = document.getElementById("cartBody");
const emptyCartRow = document.getElementById("emptyCartRow");
const cartTotalEl = document.getElementById("cartTotal");
const btnCheckout = document.getElementById("btnCheckout");
const receiptModalEl = document.getElementById("receiptModal");
const receiptModal = new bootstrap.Modal(receiptModalEl);

/* ════════════════════════════════════════════════════════
   INVENTORY
   ════════════════════════════════════════════════════════ */

async function loadInventory() {
  try {
    const res = await fetch("/api/items");
    const data = await res.json();
    if (data.success) {
      inventory = data.items;
      renderInventory();
    } else {
      showToast("Failed to load inventory: " + data.error, "danger");
    }
  } catch (e) {
    showToast("Network error loading inventory.", "danger");
  }
}

function renderInventory() {
  if (!inventory.length) {
    inventoryBody.innerHTML = `
      <tr>
        <td colspan="7" class="text-center text-muted py-4">
          No items yet. Click <strong>Add Item</strong> to get started.
        </td>
      </tr>`;
    return;
  }

  inventoryBody.innerHTML = inventory
    .map(
      (item) => `
    <tr data-id="${item.id}">
      <td class="text-muted small">${item.id}</td>
      <td class="fw-semibold">${escHtml(item.name)}</td>
      <td class="text-end">${fmtMoney(item.purchase_price)}</td>
      <td class="text-center">
        <span class="badge ${item.stock > 0 ? "bg-success" : "bg-danger"}">
          ${item.stock}
        </span>
      </td>
      <td>
        <input type="number" class="form-control form-control-sm sell-price"
          placeholder="Sell price" min="0" step="0.01"
          style="width:90px" data-id="${item.id}" />
      </td>
      <td>
        <input type="number" class="form-control form-control-sm sell-qty"
          value="1" min="1" max="${item.stock}" step="1"
          style="width:65px" data-id="${item.id}"
          ${item.stock === 0 ? "disabled" : ""} />
      </td>
      <td class="text-center">
        <div class="btn-group btn-group-sm">
          <button class="btn btn-outline-success btn-add-cart"
            data-id="${item.id}" ${item.stock === 0 ? "disabled" : ""}
            title="Add to cart">
            <i class="bi bi-cart-plus"></i>
          </button>
          <button class="btn btn-outline-warning btn-edit-item"
            data-id="${item.id}" title="Edit item">
            <i class="bi bi-pencil"></i>
          </button>
          <button class="btn btn-outline-info btn-restock"
            data-id="${item.id}" title="Add stock">
            <i class="bi bi-box-arrow-in-down"></i>
          </button>
          <button class="btn btn-outline-danger btn-delete-item"
            data-id="${item.id}" title="Delete item"
            ${item.stock > 0 ? "disabled" : ""}>
            <i class="bi bi-trash3"></i>
          </button>
        </div>
      </td>
    </tr>`
    )
    .join("");
}

/* ── Add / Edit form ─────────────────────────────────────── */

const itemFormArea = document.getElementById("itemFormArea");
const formTitle = document.getElementById("formTitle");
const fItemId = document.getElementById("fItemId");
const fItemName = document.getElementById("fItemName");
const fItemPrice = document.getElementById("fItemPrice");
const fItemStock = document.getElementById("fItemStock");

document.getElementById("btnShowAddItem").addEventListener("click", () => {
  // Reset form for add mode
  fItemId.value = "";
  fItemName.value = "";
  fItemPrice.value = "";
  fItemStock.value = "0";
  fItemStock.disabled = false;
  formTitle.textContent = "Add New Item";
  itemFormArea.classList.remove("d-none");
  fItemName.focus();
});

document.getElementById("btnCancelItem").addEventListener("click", () => {
  itemFormArea.classList.add("d-none");
});

document.getElementById("btnSaveItem").addEventListener("click", saveItem);

async function saveItem() {
  const id = fItemId.value;
  const name = fItemName.value.trim();
  const price = parseFloat(fItemPrice.value);
  const stock = parseInt(fItemStock.value, 10);

  if (!name) return showToast("Item name is required.", "warning");
  if (isNaN(price) || price < 0) return showToast("Enter a valid purchase price.", "warning");

  try {
    let res, data;
    if (id) {
      // Edit mode – PUT
      res = await fetch(`/api/item/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, purchase_price: price }),
      });
    } else {
      // Add mode – POST
      if (isNaN(stock) || stock < 0) return showToast("Enter a valid stock quantity.", "warning");
      res = await fetch("/api/item", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, purchase_price: price, stock }),
      });
    }
    data = await res.json();
    if (data.success) {
      showToast(id ? "Item updated." : "Item added.", "success");
      itemFormArea.classList.add("d-none");
      await loadInventory();
    } else {
      showToast(data.error, "danger");
    }
  } catch (e) {
    showToast("Network error.", "danger");
  }
}

/* ── Inventory table event delegation ─────────────────────── */

inventoryBody.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  const id = parseInt(btn.dataset.id, 10);
  const item = inventory.find((i) => i.id === id);

  // Edit item
  if (btn.classList.contains("btn-edit-item")) {
    fItemId.value = id;
    fItemName.value = item.name;
    fItemPrice.value = item.purchase_price.toFixed(2);
    fItemStock.value = item.stock;
    fItemStock.disabled = true; // stock not editable here
    formTitle.textContent = "Edit Item";
    itemFormArea.classList.remove("d-none");
    stockAdjArea.classList.add("d-none");
    fItemName.focus();
    return;
  }

  // Delete item
  if (btn.classList.contains("btn-delete-item")) {
    if (!confirm(`Delete "${item.name}"? This cannot be undone.`)) return;
    try {
      const res = await fetch(`/api/item/${id}`, { method: "DELETE" });
      const data = await res.json();
      if (data.success) {
        showToast(data.message, "success");
        await loadInventory();
      } else {
        showToast(data.error, "danger");
      }
    } catch {
      showToast("Network error.", "danger");
    }
    return;
  }

  // Add to cart
  if (btn.classList.contains("btn-add-cart")) {
    addToCart(id);
    return;
  }

  // Restock
  if (btn.classList.contains("btn-restock")) {
    stockAdjId.value = id;
    document.getElementById("stockAdjName").textContent = item.name;
    document.getElementById("fStockAdj").value = 1;
    stockAdjArea.classList.remove("d-none");
    itemFormArea.classList.add("d-none");
    document.getElementById("fStockAdj").focus();
  }
});

/* ── Restock area ─────────────────────────────────────────── */

const stockAdjArea = document.getElementById("stockAdjArea");
const stockAdjId = document.getElementById("stockAdjId");

document.getElementById("btnCancelAdj").addEventListener("click", () => {
  stockAdjArea.classList.add("d-none");
});

document.getElementById("btnConfirmAdj").addEventListener("click", async () => {
  const id = stockAdjId.value;
  const adj = parseInt(document.getElementById("fStockAdj").value, 10);
  if (isNaN(adj) || adj < 1) return showToast("Enter a valid quantity to add.", "warning");

  try {
    const res = await fetch(`/api/item/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stock_adjust: adj }),
    });
    const data = await res.json();
    if (data.success) {
      showToast(`Stock updated: ${data.item.name} → ${data.item.stock}`, "success");
      stockAdjArea.classList.add("d-none");
      await loadInventory();
    } else {
      showToast(data.error, "danger");
    }
  } catch {
    showToast("Network error.", "danger");
  }
});

/* ════════════════════════════════════════════════════════
   CART
   ════════════════════════════════════════════════════════ */

function addToCart(itemId) {
  const item = inventory.find((i) => i.id === itemId);
  if (!item) return;

  // Read sell price + qty from the row inputs
  const priceInput = document.querySelector(`.sell-price[data-id="${itemId}"]`);
  const qtyInput = document.querySelector(`.sell-qty[data-id="${itemId}"]`);

  const sellingPrice = parseFloat(priceInput?.value);
  const qty = parseInt(qtyInput?.value, 10);

  if (isNaN(sellingPrice) || sellingPrice < 0) {
    return showToast(`Enter a selling price for "${item.name}".`, "warning");
  }
  if (isNaN(qty) || qty < 1) {
    return showToast(`Enter a valid quantity for "${item.name}".`, "warning");
  }
  if (qty > item.stock) {
    return showToast(
      `Only ${item.stock} units of "${item.name}" in stock.`,
      "warning"
    );
  }

  // Merge with existing cart line for the same item
  const existing = cart.find((c) => c.itemId === itemId);
  if (existing) {
    const newQty = existing.quantity + qty;
    if (newQty > item.stock) {
      return showToast(
        `Cannot add ${qty} more – only ${item.stock - existing.quantity} remaining.`,
        "warning"
      );
    }
    existing.quantity = newQty;
    existing.sellingPrice = sellingPrice; // update price
    existing.lineTotal = parseFloat((newQty * sellingPrice).toFixed(2));
  } else {
    cart.push({
      itemId,
      name: item.name,
      quantity: qty,
      sellingPrice,
      lineTotal: parseFloat((qty * sellingPrice).toFixed(2)),
    });
  }

  renderCart();
  showToast(`"${item.name}" added to cart.`, "success");
}

function removeFromCart(itemId) {
  cart = cart.filter((c) => c.itemId !== itemId);
  renderCart();
}

function renderCart() {
  // Grand total
  const total = cart.reduce((sum, c) => sum + c.lineTotal, 0);
  cartTotalEl.textContent = fmtMoney(total);
  btnCheckout.disabled = cart.length === 0;

  if (!cart.length) {
    cartBody.innerHTML = `
      <tr id="emptyCartRow">
        <td colspan="5" class="text-center text-muted py-3">Cart is empty</td>
      </tr>`;
    return;
  }

  cartBody.innerHTML = cart
    .map(
      (c) => `
    <tr>
      <td>${escHtml(c.name)}</td>
      <td class="text-center">${c.quantity}</td>
      <td class="text-end">${fmtMoney(c.sellingPrice)}</td>
      <td class="text-end fw-semibold">${fmtMoney(c.lineTotal)}</td>
      <td class="text-center">
        <button class="btn btn-sm btn-outline-danger btn-remove-cart"
          data-id="${c.itemId}" title="Remove">
          <i class="bi bi-x-lg"></i>
        </button>
      </td>
    </tr>`
    )
    .join("");
}

cartBody.addEventListener("click", (e) => {
  const btn = e.target.closest(".btn-remove-cart");
  if (btn) removeFromCart(parseInt(btn.dataset.id, 10));
});

/* ════════════════════════════════════════════════════════
   SHOP NAME
   ════════════════════════════════════════════════════════ */

const chkEditShop = document.getElementById("chkEditShop");
const shopNameInput = document.getElementById("shopNameInput");
const shopNameDisplay = document.getElementById("shopNameDisplay");
const shopNameLabel = document.getElementById("shopNameLabel");
const txShopName = document.getElementById("txShopName");

chkEditShop.addEventListener("change", () => {
  shopNameInput.classList.toggle("d-none", !chkEditShop.checked);
  shopNameDisplay.classList.toggle("d-none", chkEditShop.checked);
  if (chkEditShop.checked) txShopName.focus();
});

document.getElementById("btnSaveDefaultShop").addEventListener("click", async () => {
  const name = document.getElementById("txDefaultShop").value.trim();
  if (!name) return showToast("Shop name cannot be empty.", "warning");
  try {
    const res = await fetch("/api/shop/default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ default_shop_name: name }),
    });
    const data = await res.json();
    if (data.success) {
      shopNameLabel.textContent = data.default_shop_name;
      showToast("Default shop name saved.", "success");
    } else {
      showToast(data.error, "danger");
    }
  } catch {
    showToast("Network error.", "danger");
  }
});

function getShopNameForSale() {
  if (chkEditShop.checked) {
    const v = txShopName.value.trim();
    return v || shopNameLabel.textContent.trim();
  }
  return shopNameLabel.textContent.trim();
}

/* ════════════════════════════════════════════════════════
   CHECKOUT
   ════════════════════════════════════════════════════════ */

btnCheckout.addEventListener("click", async () => {
  if (!cart.length) return;

  const total = cart.reduce((s, c) => s + c.lineTotal, 0);
  if (
    !confirm(
      `Checkout ${cart.length} item(s) for ${fmtMoney(total)}?\nThis will update stock levels.`
    )
  )
    return;

  const shopName = getShopNameForSale();
  const payload = {
    shop_name: shopName,
    cart: cart.map((c) => ({
      item_id: c.itemId,
      quantity: c.quantity,
      selling_price: c.sellingPrice,
    })),
  };

  try {
    const res = await fetch("/api/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();

    if (data.success) {
      lastSale = data.sale;
      cart = [];
      renderCart();
      await loadInventory(); // refresh stock counts

      showToast(
        `Sale complete! Txn: ${data.sale.transaction_id}`,
        "success"
      );

      // Show receipt modal
      renderReceiptPreview(lastSale);
      bindGeneratePDF(lastSale);
      receiptModal.show();
    } else {
      showToast("Checkout failed: " + data.error, "danger");
    }
  } catch (e) {
    showToast("Network error during checkout.", "danger");
  }
});

/* ════════════════════════════════════════════════════════
   UTILITIES
   ════════════════════════════════════════════════════════ */

function fmtMoney(n) {
  return "$" + Number(n).toFixed(2);
}

function escHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/**
 * Show a Bootstrap toast notification.
 * @param {string} message
 * @param {"success"|"danger"|"warning"|"info"} type
 */
function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  const id = "t" + Date.now();
  const colorMap = {
    success: "bg-success text-white",
    danger: "bg-danger text-white",
    warning: "bg-warning text-dark",
    info: "bg-info text-dark",
  };
  const html = `
    <div id="${id}" class="toast align-items-center ${colorMap[type] || ""} border-0" role="alert">
      <div class="d-flex">
        <div class="toast-body">${escHtml(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
      </div>
    </div>`;
  container.insertAdjacentHTML("beforeend", html);
  const toastEl = document.getElementById(id);
  const toast = new bootstrap.Toast(toastEl, { delay: 4000 });
  toast.show();
  toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
}

/* ── Bootstrap ──────────────────────────────────────────────
   Initialise on DOMContentLoaded
   ─────────────────────────────────────────────────────────── */
document.addEventListener("DOMContentLoaded", () => {
  loadInventory();
});
