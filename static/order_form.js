/**
 * order_form.js – order builder.
 *
 *  • Search saved catalog items and add them as lines
 *  • Create a new catalog item inline, with supplier suggestions based on
 *    previously saved items (and quick supplier creation)
 *  • Save the draft order (approval/payment happens on the order page)
 */
"use strict";

/* ── State ──────────────────────────────────────────────── */

const orderData = JSON.parse(document.getElementById("order-data").textContent);
const orderForm = document.getElementById("orderForm");
const mode = orderForm.dataset.mode;
let orderId = orderForm.dataset.orderId || "";
let supplierList = JSON.parse(document.getElementById("suppliers-data").textContent);

const state = {
  lines: (orderData.lines || []).map((line) => ({
    item_id: line.item_id,
    item_name: line.item_name,
    supplier_id: line.supplier_id || "",
    quantity: Number(line.quantity) || 1,
    cost_price: Number(line.cost_price) || 0,
    sale_price: Number(line.sale_price) || 0,
  })),
  searchResults: [],
};

/* ── DOM refs ───────────────────────────────────────────── */

const linesBody = document.getElementById("linesBody");
const emptyLines = document.getElementById("emptyLines");
const lossHint = document.getElementById("lossHint");
const missingSupplierHint = document.getElementById("missingSupplierHint");
const itemSearch = document.getElementById("itemSearch");
const searchResults = document.getElementById("searchResults");
const btnSaveOrder = document.getElementById("btnSaveOrder");
const btnNewItem = document.getElementById("btnNewItem");

const fCustomerName = document.getElementById("fCustomerName");
const fCustomerPhone = document.getElementById("fCustomerPhone");
const fNotes = document.getElementById("fNotes");

const subtotalOut = document.getElementById("subtotalOut");
const costOut = document.getElementById("costOut");
const profitOut = document.getElementById("profitOut");
const totalOut = document.getElementById("totalOut");

const newItemModalEl = document.getElementById("newItemModal");
const newItemModal = new bootstrap.Modal(newItemModalEl);
const niName = document.getElementById("niName");
const niSupplier = document.getElementById("niSupplier");
const niCost = document.getElementById("niCost");
const niSale = document.getElementById("niSale");
const niSimilar = document.getElementById("niSimilar");
const supplierSuggestNote = document.getElementById("supplierSuggestNote");
const newSupplierFields = document.getElementById("newSupplierFields");
const niNewSupplierName = document.getElementById("niNewSupplierName");
const niNewSupplierCategory = document.getElementById("niNewSupplierCategory");
const niNewSupplierContact = document.getElementById("niNewSupplierContact");
const niNewSupplierPhone = document.getElementById("niNewSupplierPhone");
const niNewSupplierEmail = document.getElementById("niNewSupplierEmail");
const niNewSupplierModes = document.getElementById("niNewSupplierModes");
const niNewSupplierPay = document.getElementById("niNewSupplierPay");
const btnQuickSupplier = document.getElementById("btnQuickSupplier");
const btnSaveNewItem = document.getElementById("btnSaveNewItem");

/* ── Utilities ──────────────────────────────────────────── */

function numberOrZero(value) {
  const parsed = Number.parseFloat(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : 0;
}

function inputValue(value) {
  return Number(value || 0).toFixed(2);
}

function parseQuantity(value) {
  const parsed = Number.parseFloat(value);
  if (!Number.isFinite(parsed) || parsed <= 0) return null;
  const rounded = Math.round(parsed * 1000) / 1000;
  return rounded > 0 ? rounded : null;
}

function supplierOptions(selectedId, includeCreate = false) {
  const selected = selectedId == null ? "" : String(selectedId);
  let html = `<option value="" ${selected === "" ? "selected" : ""}>— no supplier —</option>`;
  supplierList.forEach((supplier) => {
    const id = String(supplier.id);
    html += `<option value="${escapeHtml(id)}" ${selected === id ? "selected" : ""}>${escapeHtml(supplier.name)}</option>`;
  });
  if (includeCreate) {
    html += `<option value="__new__" ${selected === "__new__" ? "selected" : ""}>+ Create new supplier…</option>`;
  }
  return html;
}

/* ══════════════════════════════════════════════════════════
   Rendering
   ══════════════════════════════════════════════════════════ */

function renderLines() {
  const hasLines = state.lines.length > 0;
  emptyLines.classList.toggle("d-none", hasLines);
  btnSaveOrder.disabled = !hasLines;

  if (!hasLines) {
    linesBody.innerHTML = "";
    updateTotals();
    updateLossHint();
    updateMissingSupplierHint();
    return;
  }

  linesBody.innerHTML = state.lines
    .map((line, index) => {
      const lineTotal = line.quantity * line.sale_price;
      const isLoss = line.sale_price < line.cost_price;
      return `
        <tr data-line="${index}" class="${isLoss ? "table-danger" : ""}">
          <td class="fw-semibold">
            ${escapeHtml(line.item_name)}
            <span class="badge bg-danger line-loss-badge ${isLoss ? "" : "d-none"}">Loss</span>
          </td>
          <td>
            <select class="form-select form-select-sm line-supplier" data-idx="${index}">
              ${supplierOptions(line.supplier_id)}
            </select>
          </td>
          <td>
            <input type="number" class="form-control form-control-sm text-center line-qty"
                   min="0.001" step="0.001" inputmode="decimal"
                   title="Whole or fractional quantity (for example 0.5)"
                   value="${line.quantity}" data-idx="${index}" />
          </td>
          <td>
            <input type="number" class="form-control form-control-sm text-end line-cost"
                   min="0" step="0.01" value="${inputValue(line.cost_price)}" data-idx="${index}" />
          </td>
          <td>
            <input type="number" class="form-control form-control-sm text-end line-sale"
                   min="0" step="0.01" value="${inputValue(line.sale_price)}" data-idx="${index}" />
          </td>
          <td class="text-end fw-semibold line-total" data-line-total="${index}">
            ${moneyFmt(lineTotal)}
          </td>
          <td class="text-center">
            <button type="button" class="btn btn-sm btn-outline-danger line-remove"
                    data-idx="${index}" title="Remove line">
              <i class="bi bi-x-lg"></i>
            </button>
          </td>
        </tr>`;
    })
    .join("");

  updateTotals();
  updateLossHint();
  updateMissingSupplierHint();
}

function updateRowTotal(index) {
  const line = state.lines[index];
  const cell = linesBody.querySelector(`[data-line-total="${index}"]`);
  if (line && cell) cell.textContent = moneyFmt(line.quantity * line.sale_price);

  const row = linesBody.querySelector(`tr[data-line="${index}"]`);
  if (row && line) {
    const isLoss = line.sale_price < line.cost_price;
    row.classList.toggle("table-danger", isLoss);
    const badge = row.querySelector(".line-loss-badge");
    if (badge) badge.classList.toggle("d-none", !isLoss);
  }
}

function updateLossHint() {
  const losses = state.lines.filter((line) => line.sale_price < line.cost_price);
  if (!losses.length) {
    lossHint.classList.add("d-none");
    return;
  }

  const names = losses
    .slice(0, 5)
    .map((line) => escapeHtml(line.item_name))
    .join(", ");
  const more = losses.length > 5 ? ` and ${losses.length - 5} more` : "";
  lossHint.classList.remove("d-none");
  lossHint.innerHTML = `<i class="bi bi-exclamation-octagon me-1"></i>
    <strong>${losses.length} item(s) are selling below supplier cost:</strong> ${names}${more}.
    You can still save the draft, but approval will require an explicit loss confirmation.`;
}

function updateTotals() {
  let subtotal = 0;
  let cost = 0;
  state.lines.forEach((line) => {
    subtotal += line.quantity * line.sale_price;
    cost += line.quantity * line.cost_price;
  });
  subtotalOut.textContent = moneyFmt(subtotal);
  costOut.textContent = moneyFmt(cost);
  profitOut.textContent = moneyFmt(subtotal - cost);
  totalOut.textContent = moneyFmt(subtotal);
}

function updateMissingSupplierHint() {
  const missing = state.lines.filter((line) => !line.supplier_id).length;
  if (missing > 0) {
    missingSupplierHint.classList.remove("d-none");
    missingSupplierHint.innerHTML = `<i class="bi bi-exclamation-triangle me-1"></i>
      ${missing} item(s) have no supplier. You can still save, but you will be reminded again
      before approving the order (and you can assign the supplier then).`;
  } else {
    missingSupplierHint.classList.add("d-none");
  }
}

/* ══════════════════════════════════════════════════════════
   Line table events
   ══════════════════════════════════════════════════════════ */

linesBody.addEventListener("input", (event) => {
  const input = event.target;
  const index = Number(input.dataset.idx);
  const line = state.lines[index];
  if (!line) return;

  if (input.classList.contains("line-qty")) {
    const quantity = parseQuantity(input.value);
    line.quantity = quantity == null ? 1 : quantity;
  } else if (input.classList.contains("line-cost")) {
    line.cost_price = numberOrZero(input.value);
  } else if (input.classList.contains("line-sale")) {
    line.sale_price = numberOrZero(input.value);
  }
  updateRowTotal(index);
  updateTotals();
  updateLossHint();
});

linesBody.addEventListener("change", (event) => {
  const target = event.target;
  const index = Number(target.dataset.idx);

  if (target.classList.contains("line-qty")) {
    const line = state.lines[index];
    if (line) target.value = line.quantity;
    return;
  }

  if (!target.classList.contains("line-supplier")) return;
  if (state.lines[index]) {
    state.lines[index].supplier_id = target.value || "";
    updateMissingSupplierHint();
  }
});

linesBody.addEventListener("click", (event) => {
  const button = event.target.closest(".line-remove");
  if (!button) return;
  const index = Number(button.dataset.idx);
  state.lines.splice(index, 1);
  renderLines();
});

/* ══════════════════════════════════════════════════════════
   Item search
   ══════════════════════════════════════════════════════════ */

async function runItemSearch(term) {
  try {
    const response = await fetch(`/api/items?q=${encodeURIComponent(term || "")}`);
    const data = await response.json();
    if (!data.success) return;
    state.searchResults = data.items;
    renderSearchResults();
  } catch (error) {
    showToast("Could not search items.", "danger");
  }
}

function renderSearchResults() {
  if (!state.searchResults.length) {
    searchResults.innerHTML = `
      <div class="list-group-item text-muted small py-3">
        No saved items match. Use <strong>New item</strong> to add it to the catalog.
      </div>`;
    searchResults.classList.remove("d-none");
    return;
  }

  searchResults.innerHTML = state.searchResults
    .map((item, index) => {
      const supplier = item.supplier_name || "No supplier";
      const sale = item.last_sale_price != null ? moneyFmt(item.last_sale_price) : "—";
      return `
        <button type="button" class="list-group-item list-group-item-action d-flex justify-content-between align-items-center"
                data-result-index="${index}">
          <span>
            <span class="fw-semibold">${escapeHtml(item.name)}</span>
            <span class="badge bg-light text-dark border ms-2">${escapeHtml(supplier)}</span>
            ${item.is_loss ? '<span class="badge bg-danger ms-1">Loss</span>' : ""}
          </span>
          <span class="small text-muted">
            cost ${moneyFmt(item.cost_price)} &nbsp;·&nbsp; last sale ${sale}
            <i class="bi bi-plus-circle ms-2 text-primary"></i>
          </span>
        </button>`;
    })
    .join("");
  searchResults.classList.remove("d-none");
}

function addItemToOrder(item) {
  const supplierId = item.supplier_id == null ? "" : String(item.supplier_id);
  const existing = state.lines.find((line) => line.item_id === item.id);
  if (existing) {
    existing.quantity += 1;
    if (item.supplier_id) existing.supplier_id = supplierId;
    if (item.last_sale_price != null) existing.sale_price = Number(item.last_sale_price);
  } else {
    state.lines.push({
      item_id: item.id,
      item_name: item.name,
      supplier_id: supplierId,
      quantity: 1,
      cost_price: Number(item.cost_price) || 0,
      sale_price: Number(item.last_sale_price) || 0,
    });
  }
  renderLines();
  if (item.is_loss) {
    showToast(
      `"${item.name}" added, but its sale price is below supplier cost.`,
      "warning"
    );
  } else {
    showToast(`"${item.name}" added to the order.`, "success");
  }
}

itemSearch.addEventListener(
  "input",
  debounce(() => runItemSearch(itemSearch.value.trim()), 180)
);

itemSearch.addEventListener("focus", () => {
  runItemSearch(itemSearch.value.trim());
});

searchResults.addEventListener("mousedown", (event) => {
  const button = event.target.closest("[data-result-index]");
  if (!button) return;
  event.preventDefault();
  const item = state.searchResults[Number(button.dataset.resultIndex)];
  if (item) {
    addItemToOrder(item);
    itemSearch.value = "";
    searchResults.classList.add("d-none");
  }
});

document.addEventListener("click", (event) => {
  if (!event.target.closest("#searchResults") && !event.target.closest("#itemSearch")) {
    searchResults.classList.add("d-none");
  }
});

itemSearch.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    const first = state.searchResults[0];
    if (first) {
      addItemToOrder(first);
      itemSearch.value = "";
      searchResults.classList.add("d-none");
    }
  }
});

/* ══════════════════════════════════════════════════════════
   New item modal
   ══════════════════════════════════════════════════════════ */

function resetNewItemForm() {
  niName.value = "";
  niCost.value = "";
  niSale.value = "";
  niSupplier.innerHTML = supplierOptions("", true);
  newSupplierFields.classList.add("d-none");
  niNewSupplierName.value = "";
  niNewSupplierCategory.value = "";
  niNewSupplierContact.value = "";
  niNewSupplierPhone.value = "";
  niNewSupplierEmail.value = "";
  niNewSupplierModes.value = "";
  niNewSupplierPay.value = "";
  supplierSuggestNote.textContent = "";
  niSimilar.innerHTML = `<div class="text-muted p-2">Type an item name to see suggestions.</div>`;
}

btnNewItem.addEventListener("click", () => {
  resetNewItemForm();
  newItemModal.show();
  setTimeout(() => niName.focus(), 250);
});

niName.addEventListener(
  "input",
  debounce(async () => {
    const term = niName.value.trim();
    if (term.length < 2) {
      supplierSuggestNote.textContent = "";
      niSimilar.innerHTML = `<div class="text-muted p-2">Type an item name to see suggestions.</div>`;
      return;
    }
    try {
      const response = await fetch(
        `/api/suppliers/suggest?item_name=${encodeURIComponent(term)}`
      );
      const data = await response.json();
      if (data.success) renderNewItemSuggestions(data);
    } catch (error) {
      /* suggestions are best-effort */
    }
  }, 250)
);

function renderNewItemSuggestions(data) {
  const matched = data.suppliers || [];
  const current = niSupplier.value;
  let html = `<option value="">— no supplier —</option>`;

  matched.forEach((supplier) => {
    const example = supplier.matched_items && supplier.matched_items.length
      ? ` (supplied: ${supplier.matched_items.slice(0, 2).join(", ")})`
      : "";
    html += `<option value="${supplier.id}">${escapeHtml(supplier.name + example)}</option>`;
  });
  supplierList.forEach((supplier) => {
    if (!matched.some((match) => match.id === supplier.id)) {
      html += `<option value="${supplier.id}">${escapeHtml(supplier.name)}</option>`;
    }
  });
  html += `<option value="__new__">+ Create new supplier…</option>`;
  niSupplier.innerHTML = html;

  if (current && niSupplier.querySelector(`option[value="${current}"]`)) {
    niSupplier.value = current;
  } else if (matched.length) {
    niSupplier.value = String(matched[0].id);
  }

  supplierSuggestNote.textContent = matched.length
    ? `Found ${matched.length} supplier(s) already linked to similar items. Pick one, create a new one, or leave blank.`
    : "No recorded supplier for similar items yet. Create one here or leave it blank.";

  newSupplierFields.classList.toggle("d-none", niSupplier.value !== "__new__");

  if (data.items && data.items.length) {
    niSimilar.innerHTML = data.items
      .map((item, index) => {
        const supplier = item.supplier_name || "No supplier";
        return `
          <button type="button" class="list-group-item list-group-item-action py-2"
                  data-similar-index="${index}">
            <div class="fw-semibold">
              ${escapeHtml(item.name)}
              ${item.is_loss ? '<span class="badge bg-danger ms-1">Loss</span>' : ""}
            </div>
            <div class="text-muted">${escapeHtml(supplier)} · cost ${moneyFmt(item.cost_price)}
              ${item.last_sale_price != null ? " · sale " + moneyFmt(item.last_sale_price) : ""}
            </div>
          </button>`;
      })
      .join("");
  } else {
    niSimilar.innerHTML = `<div class="text-muted p-2">No similar items found.</div>`;
  }

  niSimilar.querySelectorAll("[data-similar-index]").forEach((button) => {
    button.addEventListener("click", () => {
      const item = data.items[Number(button.dataset.similarIndex)];
      if (!item) return;
      niName.value = item.name;
      niCost.value = inputValue(item.cost_price);
      niSale.value = item.last_sale_price != null ? inputValue(item.last_sale_price) : "";
      if (item.supplier_id && niSupplier.querySelector(`option[value="${item.supplier_id}"]`)) {
        niSupplier.value = String(item.supplier_id);
      }
      newSupplierFields.classList.add("d-none");
      showToast(`Copied details from "${item.name}".`, "info");
    });
  });
}

niSupplier.addEventListener("change", () => {
  newSupplierFields.classList.toggle("d-none", niSupplier.value !== "__new__");
  if (niSupplier.value === "__new__") niNewSupplierName.focus();
});

async function quickCreateSupplier() {
  const name = niNewSupplierName.value.trim();
  if (!name) throw new Error("Enter the new supplier's name.");

  const response = await fetch("/api/suppliers", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      category: niNewSupplierCategory.value.trim(),
      contact_person: niNewSupplierContact.value.trim(),
      phone: niNewSupplierPhone.value.trim(),
      email: niNewSupplierEmail.value.trim(),
      payment_methods: niNewSupplierModes.value.trim(),
      payment_instructions: niNewSupplierPay.value.trim(),
    }),
  });
  const data = await response.json();
  if (!data.success) throw new Error(data.error || "Could not create the supplier.");

  supplierList.push({ id: data.supplier.id, name: data.supplier.name });
  supplierList.sort((a, b) => a.name.localeCompare(b.name));

  niSupplier.innerHTML = supplierOptions(String(data.supplier.id), true);
  niNewSupplierName.value = "";
  niNewSupplierCategory.value = "";
  niNewSupplierContact.value = "";
  niNewSupplierPhone.value = "";
  niNewSupplierEmail.value = "";
  niNewSupplierModes.value = "";
  niNewSupplierPay.value = "";
  newSupplierFields.classList.add("d-none");
  renderLines();
  showToast(`Supplier "${data.supplier.name}" created.`, "success");
  return data.supplier;
}

btnQuickSupplier.addEventListener("click", async () => {
  btnQuickSupplier.disabled = true;
  try {
    await quickCreateSupplier();
  } catch (error) {
    toastError(error);
  } finally {
    btnQuickSupplier.disabled = false;
  }
});

btnSaveNewItem.addEventListener("click", async () => {
  const name = niName.value.trim();
  if (!name) return showToast("Enter the item name.", "warning");

  const cost = Number.parseFloat(niCost.value);
  if (!Number.isFinite(cost) || cost < 0) {
    return showToast("Enter a valid supplier cost.", "warning");
  }
  const sale = niSale.value === "" ? null : Number.parseFloat(niSale.value);
  if (sale != null && (!Number.isFinite(sale) || sale < 0)) {
    return showToast("Enter a valid sale price.", "warning");
  }

  btnSaveNewItem.disabled = true;
  btnSaveNewItem.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Saving…';
  try {
    let supplierId = niSupplier.value;
    if (supplierId === "__new__") {
      const supplier = await quickCreateSupplier();
      supplierId = String(supplier.id);
    }

    const response = await fetch("/api/items", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name,
        supplier_id: supplierId || "",
        cost_price: cost,
        last_sale_price: sale,
      }),
    });
    const data = await response.json();
    if (!data.success) throw new Error(data.error || "Could not create the item.");

    addItemToOrder(data.item);
    newItemModal.hide();
  } catch (error) {
    toastError(error);
  } finally {
    btnSaveNewItem.disabled = false;
    btnSaveNewItem.innerHTML = '<i class="bi bi-cart-plus me-1"></i>Add item to order';
  }
});

/* ══════════════════════════════════════════════════════════
   Save order
   ══════════════════════════════════════════════════════════ */

orderForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.lines.length) {
    return showToast("Add at least one item to the order.", "warning");
  }

  const payload = {
    customer_name: fCustomerName.value.trim(),
    customer_phone: fCustomerPhone.value.trim(),
    notes: fNotes.value.trim(),
    lines: state.lines.map((line) => ({
      item_id: line.item_id,
      supplier_id: line.supplier_id || null,
      quantity: line.quantity,
      cost_price: line.cost_price,
      sale_price: line.sale_price,
    })),
  };

  btnSaveOrder.disabled = true;
  const original = btnSaveOrder.innerHTML;
  btnSaveOrder.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Saving…';

  try {
    const url = orderId ? `/api/orders/${orderId}` : "/api/orders";
    const response = await fetch(url, {
      method: orderId ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    if (!data.success) throw new Error(data.error || "Could not save the order.");
    window.location.href = data.redirect;
  } catch (error) {
    toastError(error);
    btnSaveOrder.disabled = false;
    btnSaveOrder.innerHTML = original;
  }
});

/* ── Init ───────────────────────────────────────────────── */
renderLines();
