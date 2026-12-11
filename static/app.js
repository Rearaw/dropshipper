/**
 * app.js – shared UI helpers (toasts, escaping, money, debounce).
 */
"use strict";

function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function moneyFmt(value) {
  const symbol = String(window.CURRENCY_SYMBOL || "KSh").trim();
  const prefix = symbol ? symbol + " " : "";
  const number = Number(value || 0);
  return (
    prefix +
    (Number.isFinite(number) ? number : 0).toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  if (!container) return;
  const id = "toast-" + Date.now() + "-" + Math.floor(Math.random() * 1000);
  const colors = {
    success: "bg-success text-white",
    danger: "bg-danger text-white",
    warning: "bg-warning text-dark",
    info: "bg-info text-dark",
  };
  container.insertAdjacentHTML(
    "beforeend",
    `<div id="${id}" class="toast align-items-center ${colors[type] || colors.info} border-0" role="alert">
       <div class="d-flex">
         <div class="toast-body">${escapeHtml(message)}</div>
         <button type="button" class="btn-close ${type === "warning" || type === "info" ? "" : "btn-close-white"} me-2 m-auto" data-bs-dismiss="toast"></button>
       </div>
     </div>`
  );
  const element = document.getElementById(id);
  const toast = new bootstrap.Toast(element, { delay: 4500 });
  toast.show();
  element.addEventListener("hidden.bs.toast", () => element.remove());
}

function debounce(fn, wait = 250) {
  let timer = null;
  return function debounced(...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), wait);
  };
}

function toastError(error) {
  showToast(error && error.message ? error.message : String(error || "Something went wrong."), "danger");
}
