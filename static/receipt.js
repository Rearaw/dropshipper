/**
 * receipt.js  –  Shared receipt preview + jsPDF generation.
 *
 * Depends on: jsPDF (window.jspdf.jsPDF) + jspdf-autotable
 *
 * Public API (called from pos.js and history.js):
 *   renderReceiptPreview(saleData)   → populates #receiptPreview HTML
 *   bindGeneratePDF(saleData)        → wires #btnGeneratePDF click
 */

"use strict";

/* ── Helpers ───────────────────────────────────────────── */

function fmtMoney(n) {
  return "$" + Number(n).toFixed(2);
}

/* ── HTML preview ──────────────────────────────────────── */

/**
 * Render a human-readable HTML receipt into #receiptPreview.
 * @param {Object} sale  – full sale object returned by /api/sale/<id>
 */
function renderReceiptPreview(sale) {
  const el = document.getElementById("receiptPreview");
  if (!el) return;

  const rows = (sale.items || [])
    .map(
      (it) => `
        <tr>
          <td>${escHtml(it.item_name)}</td>
          <td class="text-center">${it.quantity}</td>
          <td class="text-end">${fmtMoney(it.selling_price)}</td>
          <td class="text-end">${fmtMoney(it.line_total)}</td>
        </tr>`
    )
    .join("");

  el.innerHTML = `
    <div class="text-center mb-2">
      <div class="fs-5 fw-bold">${escHtml(sale.shop_name)}</div>
      <div class="text-muted small">${sale.timestamp}</div>
      <div class="small">Transaction: <strong>${escHtml(sale.transaction_id)}</strong></div>
    </div>
    <hr class="my-2"/>
    <table class="table table-sm table-borderless mb-0">
      <thead>
        <tr class="border-bottom">
          <th>Item</th><th class="text-center">Qty</th>
          <th class="text-end">Price</th><th class="text-end">Amount</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
      <tfoot>
        <tr class="border-top fw-bold">
          <td colspan="3" class="text-end">TOTAL</td>
          <td class="text-end">${fmtMoney(sale.total_amount)}</td>
        </tr>
      </tfoot>
    </table>
    <hr class="my-2"/>
    <div class="text-center small text-muted">Thank you for your purchase!</div>`;
}

/* ── jsPDF generation ──────────────────────────────────── */

/**
 * Generate and download a PDF receipt.
 * @param {Object} sale       – full sale data
 * @param {string} pageSize   – "a4" | "80mm"
 */
function generateReceiptPDF(sale, pageSize) {
  const { jsPDF } = window.jspdf;

  // Page dimensions (mm)
  let format;
  let pageWidth;
  if (pageSize === "80mm") {
    // Thermal 80mm roll: 72.1 mm printable width, very long (use 297 as default height)
    format = [72.1, 297];
    pageWidth = 72.1;
  } else {
    // A4
    format = "a4";
    pageWidth = 210;
  }

  const doc = new jsPDF({
    orientation: "portrait",
    unit: "mm",
    format: format,
  });

  const margin = pageSize === "80mm" ? 4 : 14;
  const usableWidth = pageWidth - margin * 2;
  let y = margin;

  // ── Header ──────────────────────────────────────────────
  doc.setFont("helvetica", "bold");
  doc.setFontSize(pageSize === "80mm" ? 12 : 16);
  doc.text(sale.shop_name, pageWidth / 2, y, { align: "center" });
  y += pageSize === "80mm" ? 5 : 8;

  doc.setFont("helvetica", "normal");
  doc.setFontSize(pageSize === "80mm" ? 7 : 10);
  doc.text(sale.timestamp, pageWidth / 2, y, { align: "center" });
  y += pageSize === "80mm" ? 4 : 6;

  doc.text(`Transaction: ${sale.transaction_id}`, pageWidth / 2, y, {
    align: "center",
  });
  y += pageSize === "80mm" ? 4 : 7;

  // ── Divider ─────────────────────────────────────────────
  doc.setLineWidth(0.3);
  doc.line(margin, y, pageWidth - margin, y);
  y += 3;

  // ── Items table (via autoTable) ──────────────────────────
  const head = [["Item", "Qty", "Price", "Amount"]];
  const body = (sale.items || []).map((it) => [
    it.item_name,
    String(it.quantity),
    fmtMoney(it.selling_price),
    fmtMoney(it.line_total),
  ]);

  const colStyles =
    pageSize === "80mm"
      ? {
          0: { cellWidth: "auto" },
          1: { cellWidth: 8, halign: "center" },
          2: { cellWidth: 14, halign: "right" },
          3: { cellWidth: 14, halign: "right" },
        }
      : {
          0: { cellWidth: "auto" },
          1: { cellWidth: 15, halign: "center" },
          2: { cellWidth: 28, halign: "right" },
          3: { cellWidth: 28, halign: "right" },
        };

  doc.autoTable({
    startY: y,
    head: head,
    body: body,
    margin: { left: margin, right: margin },
    theme: "plain",
    styles: {
      fontSize: pageSize === "80mm" ? 7 : 9,
      cellPadding: pageSize === "80mm" ? 1 : 2,
    },
    headStyles: {
      fontStyle: "bold",
      fillColor: [240, 240, 240],
      textColor: [0, 0, 0],
      lineWidth: 0.2,
      lineColor: [0, 0, 0],
    },
    columnStyles: colStyles,
    didDrawPage: () => {},
  });

  y = doc.lastAutoTable.finalY + 3;

  // ── Total ────────────────────────────────────────────────
  doc.setLineWidth(0.3);
  doc.line(margin, y, pageWidth - margin, y);
  y += 4;

  doc.setFont("helvetica", "bold");
  doc.setFontSize(pageSize === "80mm" ? 9 : 12);
  doc.text("TOTAL:", margin, y);
  doc.text(fmtMoney(sale.total_amount), pageWidth - margin, y, {
    align: "right",
  });
  y += pageSize === "80mm" ? 6 : 10;

  // ── Footer ───────────────────────────────────────────────
  doc.setFont("helvetica", "normal");
  doc.setFontSize(pageSize === "80mm" ? 6 : 8);
  doc.text("Thank you for your purchase!", pageWidth / 2, y, {
    align: "center",
  });

  // ── Save ─────────────────────────────────────────────────
  const filename = `receipt-${sale.transaction_id}-${pageSize}.pdf`;
  doc.save(filename);
}

/* ── Wire up the modal button ──────────────────────────── */

/**
 * Attach a click handler to #btnGeneratePDF that reads the selected
 * page size and calls generateReceiptPDF.
 * @param {Object} sale
 */
function bindGeneratePDF(sale) {
  const btn = document.getElementById("btnGeneratePDF");
  if (!btn) return;

  // Remove any previous listener by cloning the node
  const fresh = btn.cloneNode(true);
  btn.parentNode.replaceChild(fresh, btn);

  fresh.addEventListener("click", () => {
    const size =
      document.querySelector('input[name="pdfSize"]:checked')?.value || "a4";
    generateReceiptPDF(sale, size);
  });
}

/* ── Tiny XSS guard ─────────────────────────────────────── */
function escHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
