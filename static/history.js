/**
 * history.js  –  Transaction history page logic.
 *
 * Loads sales from /api/sales, renders them in a paginated table,
 * and wires up the receipt modal for viewing + downloading past receipts.
 */

"use strict";

/* ── Pagination state ────────────────────────────────────── */
const PAGE_SIZE = 20;
let currentOffset = 0;
let totalSales = 0;

/* ── DOM refs ───────────────────────────────────────────── */
const historyBody = document.getElementById("historyBody");
const totalBadge = document.getElementById("totalBadge");
const pageInfo = document.getElementById("pageInfo");
const btnPrev = document.getElementById("btnPrev");
const btnNext = document.getElementById("btnNext");
const receiptModalEl = document.getElementById("receiptModal");
const receiptModal = new bootstrap.Modal(receiptModalEl);
const modalTxnId = document.getElementById("modalTxnId");

/* ── Load history ────────────────────────────────────────── */

async function loadHistory(offset = 0) {
  historyBody.innerHTML = `
    <tr><td colspan="5" class="text-center py-4">
      <div class="spinner-border spinner-border-sm"></div> Loading…
    </td></tr>`;

  try {
    const res = await fetch(`/api/sales?limit=${PAGE_SIZE}&offset=${offset}`);
    const data = await res.json();

    if (!data.success) {
      historyBody.innerHTML = `
        <tr><td colspan="5" class="text-center text-danger py-4">
          Failed to load: ${escHtml(data.error)}
        </td></tr>`;
      return;
    }

    totalSales = data.total;
    currentOffset = offset;
    totalBadge.textContent = `${totalSales} transaction${totalSales !== 1 ? "s" : ""}`;
    renderHistory(data.sales);
    updatePagination();
  } catch (e) {
    historyBody.innerHTML = `
      <tr><td colspan="5" class="text-center text-danger py-4">
        Network error loading history.
      </td></tr>`;
  }
}

function renderHistory(sales) {
  if (!sales.length) {
    historyBody.innerHTML = `
      <tr><td colspan="5" class="text-center text-muted py-4">
        No transactions yet.
      </td></tr>`;
    return;
  }

  historyBody.innerHTML = sales
    .map(
      (s) => `
    <tr>
      <td class="font-monospace small">${escHtml(s.transaction_id)}</td>
      <td>${escHtml(s.timestamp)}</td>
      <td>${escHtml(s.shop_name)}</td>
      <td class="text-end fw-semibold text-success">${fmtMoney(s.total_amount)}</td>
      <td class="text-center">
        <button class="btn btn-sm btn-outline-primary btn-view-sale"
          data-id="${s.id}" title="View receipt">
          <i class="bi bi-eye"></i> View
        </button>
      </td>
    </tr>`
    )
    .join("");
}

function updatePagination() {
  const start = currentOffset + 1;
  const end = Math.min(currentOffset + PAGE_SIZE, totalSales);
  pageInfo.textContent =
    totalSales === 0
      ? "No records"
      : `Showing ${start}–${end} of ${totalSales}`;

  btnPrev.disabled = currentOffset === 0;
  btnNext.disabled = currentOffset + PAGE_SIZE >= totalSales;
}

btnPrev.addEventListener("click", () => {
  if (currentOffset > 0) loadHistory(currentOffset - PAGE_SIZE);
});

btnNext.addEventListener("click", () => {
  if (currentOffset + PAGE_SIZE < totalSales) loadHistory(currentOffset + PAGE_SIZE);
});

/* ── View sale / receipt ─────────────────────────────────── */

historyBody.addEventListener("click", async (e) => {
  const btn = e.target.closest(".btn-view-sale");
  if (!btn) return;

  const saleId = btn.dataset.id;
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span>';

  try {
    const res = await fetch(`/api/sale/${saleId}`);
    const data = await res.json();

    if (data.success) {
      const sale = data.sale;
      if (modalTxnId) modalTxnId.textContent = sale.transaction_id;
      renderReceiptPreview(sale);
      bindGeneratePDF(sale);
      receiptModal.show();
    } else {
      showToast("Failed to load sale: " + data.error, "danger");
    }
  } catch {
    showToast("Network error.", "danger");
  } finally {
    btn.disabled = false;
    btn.innerHTML = '<i class="bi bi-eye"></i> View';
  }
});

/* ── Utilities ───────────────────────────────────────────── */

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

function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  const id = "t" + Date.now();
  const colorMap = {
    success: "bg-success text-white",
    danger: "bg-danger text-white",
    warning: "bg-warning text-dark",
    info: "bg-info text-dark",
  };
  container.insertAdjacentHTML(
    "beforeend",
    `<div id="${id}" class="toast align-items-center ${colorMap[type] || ""} border-0" role="alert">
       <div class="d-flex">
         <div class="toast-body">${escHtml(message)}</div>
         <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
       </div>
     </div>`
  );
  const toastEl = document.getElementById(id);
  const toast = new bootstrap.Toast(toastEl, { delay: 4000 });
  toast.show();
  toastEl.addEventListener("hidden.bs.toast", () => toastEl.remove());
}

/* ── Init ────────────────────────────────────────────────── */
document.addEventListener("DOMContentLoaded", () => {
  loadHistory(0);
});
