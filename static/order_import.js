/**
 * order_import.js – read CSV headings in the browser so the user can map
 * arbitrary column names to the order fields before uploading.
 */
"use strict";

const orderImportForm = document.getElementById("orderImportForm");
const orderCsvFile = document.getElementById("orderCsvFile");
const mappingCard = document.getElementById("mappingCard");
const csvReadError = document.getElementById("csvReadError");
const detectedCount = document.getElementById("detectedCount");
const detectedHeadings = document.getElementById("detectedHeadings");

const IMPORT_FIELDS = [
  {
    select: document.getElementById("mapName"),
    aliases: ["name", "item", "item_name", "product", "product_name", "description"],
  },
  {
    select: document.getElementById("mapQuantity"),
    aliases: ["quantity", "qty", "units", "unit_count", "count", "pcs"],
  },
  {
    select: document.getElementById("mapSupplier"),
    aliases: ["supplier", "supplier_name", "vendor", "vendor_name"],
  },
  {
    select: document.getElementById("mapCost"),
    aliases: [
      "cost_price", "cost", "buying_price", "buy_price", "purchase_price",
      "supplier_cost", "unit_cost",
    ],
  },
  {
    select: document.getElementById("mapSale"),
    aliases: [
      "sale_price", "selling_price", "resale_price", "price", "unit_price",
      "last_sale_price",
    ],
  },
];

function normalizeHeading(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

/** Read the first CSV row, supporting quoted fields and common delimiters. */
function parseFirstCsvRow(text) {
  const cleaned = String(text || "").replace(/^\uFEFF/, "");
  const candidates = [",", ";", "\t"];
  let best = { fields: [] };

  for (const delimiter of candidates) {
    const fields = [];
    let field = "";
    let quoted = false;

    for (let i = 0; i < cleaned.length; i += 1) {
      const char = cleaned[i];

      if (quoted) {
        if (char === '"') {
          if (cleaned[i + 1] === '"') {
            field += '"';
            i += 1;
          } else {
            quoted = false;
          }
        } else {
          field += char;
        }
      } else if (char === '"') {
        quoted = true;
      } else if (char === delimiter) {
        fields.push(field);
        field = "";
      } else if (char === "\n" || char === "\r") {
        break;
      } else {
        field += char;
      }
    }
    fields.push(field);

    if (fields.length > best.fields.length) {
      best = { fields };
    }
  }

  return best.fields.map((value) => value.trim()).filter((value) => value.length > 0);
}

function fillHeadingOptions(select, headings, selected) {
  select.innerHTML =
    `<option value="">— not in file —</option>` +
    headings
      .map((heading) => `<option value="${escapeHtml(heading)}">${escapeHtml(heading)}</option>`)
      .join("");
  select.value = selected || "";
}

function mapHeadings(headings) {
  const normalized = headings.map((heading) => ({
    heading,
    key: normalizeHeading(heading),
  }));

  IMPORT_FIELDS.forEach((field) => {
    const match = normalized.find((entry) => field.aliases.includes(entry.key));
    fillHeadingOptions(field.select, headings, match ? match.heading : "");
  });

  detectedCount.textContent = `${headings.length} column(s)`;
  detectedHeadings.textContent = `Detected headings: ${headings.join(" · ")}`;
  mappingCard.classList.remove("d-none");

  const nameSelect = IMPORT_FIELDS[0].select;
  if (!nameSelect.value) {
    showToast("No item-name heading was detected. Choose the item name column.", "warning");
  }
}

orderCsvFile.addEventListener("change", async () => {
  csvReadError.classList.add("d-none");
  mappingCard.classList.add("d-none");

  const file = orderCsvFile.files && orderCsvFile.files[0];
  if (!file) return;

  try {
    const text = await file.text();
    if (text.length > 5 * 1024 * 1024) {
      throw new Error("The CSV file is too large (maximum 5 MB).");
    }
    const headings = parseFirstCsvRow(text);
    if (!headings.length) {
      throw new Error("Could not read a header row from this CSV.");
    }
    mapHeadings(headings);
  } catch (error) {
    csvReadError.textContent = error.message || "Could not read the CSV headings.";
    csvReadError.classList.remove("d-none");
    mappingCard.classList.add("d-none");
  }
});

orderImportForm.addEventListener("submit", (event) => {
  if (mappingCard.classList.contains("d-none")) return;
  const nameSelect = IMPORT_FIELDS[0].select;
  if (!nameSelect.value) {
    event.preventDefault();
    showToast("Choose the CSV column that contains the item name.", "warning");
    nameSelect.focus();
  }
});
