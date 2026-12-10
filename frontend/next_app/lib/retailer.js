/**
 * Shapes the retailer's orders and purchases for display.
 * Field names follow backend/app/business/schemas.py (OrderResult,
 * SalesTransactionResult, ProductResult). Pure functions, tested with Node.
 */
import { formatNumber } from "./dashboard.js";
import { formatDate } from "./format.js";

const DASH = "\u2014";

function list(value) {
  return Array.isArray(value) ? value : [];
}

function sentence(text) {
  const words = String(text).toLowerCase().replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** "DELIVERED" -> "Delivered"; a dash when missing. */
export function orderStatusLabel(status) {
  return status ? sentence(status) : DASH;
}

const ORDER_TONES = { delivered: "done", pending: "waiting", cancelled: "failed" };

/** Same pill classes as Approvals: done (green), waiting (amber), failed (red), busy (neutral). */
export function orderStatusTone(status) {
  return ORDER_TONES[String(status || "").toLowerCase()] || "busy";
}

/** Product id -> { name, sku }, from GET /business/products. */
export function productIndex(products) {
  return new Map(list(products).map((item) => [item.id, { name: item.name, sku: item.sku }]));
}

/** Newest purchases first, with product names instead of ids. */
export function purchaseRows(sales, index, limit) {
  return list(sales)
    .slice()
    .sort((a, b) => String(b.sold_on || "").localeCompare(String(a.sold_on || "")))
    .slice(0, limit)
    .map((row, position) => {
      const product = index.get(row.product_id);
      return {
        key: row.id || `${row.product_id}-${row.sold_on}-${position}`,
        date: formatDate(row.sold_on),
        name: product?.name || "Unknown product",
        sku: product?.sku || "",
        quantity: row.quantity,
        amount: row.amount,
      };
    });
}

function isNumber(value) {
  return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
}

/** KPI tiles built only from the orders the API sent. */
export function retailerKpis(orders) {
  const rows = list(orders);
  if (rows.length === 0) return [];
  const delivered = rows.filter((row) => String(row.status).toUpperCase() === "DELIVERED").length;
  const tiles = [
    { key: "orders", label: "Orders", value: formatNumber(rows.length) },
    { key: "delivered", label: "Delivered", value: formatNumber(delivered) },
  ];
  const counted = rows.filter(
    (row) => String(row.status).toUpperCase() !== "CANCELLED" && isNumber(row.total_amount),
  );
  if (counted.length > 0) {
    const spent = counted.reduce((sum, row) => sum + Number(row.total_amount), 0);
    tiles.push({
      key: "spent",
      label: "Total spent",
      value: `EGP ${formatNumber(spent, 2)}`,
      note: `Last ${rows.length} orders, cancelled not counted`,
    });
  }
  return tiles;
}
