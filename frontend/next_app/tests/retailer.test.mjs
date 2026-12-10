import assert from "node:assert/strict";
import test from "node:test";

import { formatDate } from "../lib/format.js";
import {
  orderStatusLabel,
  orderStatusTone,
  productIndex,
  purchaseRows,
  retailerKpis,
} from "../lib/retailer.js";

test("formatDate: day month year, Cairo time, date-only stays the same day", () => {
  assert.equal(formatDate("2026-11-08"), "8 Nov 2026");
  assert.equal(formatDate("2026-11-08T23:30:00Z"), "9 Nov 2026"); // 01:30 in Cairo
  assert.equal(formatDate(""), "\u2014");
  assert.equal(formatDate("not a date"), "\u2014");
});

test("orderStatusLabel: plain words for the backend's order statuses", () => {
  assert.equal(orderStatusLabel("DELIVERED"), "Delivered");
  assert.equal(orderStatusLabel("SHIPPED"), "Shipped");
  assert.equal(orderStatusLabel("CONFIRMED"), "Confirmed");
  assert.equal(orderStatusLabel("PENDING"), "Pending");
  assert.equal(orderStatusLabel("CANCELLED"), "Cancelled");
  assert.equal(orderStatusLabel("ON_HOLD"), "On hold");
  assert.equal(orderStatusLabel(null), "\u2014");
});

test("orderStatusTone: green done, amber waiting, red cancelled, neutral otherwise", () => {
  assert.equal(orderStatusTone("DELIVERED"), "done");
  assert.equal(orderStatusTone("PENDING"), "waiting");
  assert.equal(orderStatusTone("CANCELLED"), "failed");
  assert.equal(orderStatusTone("SHIPPED"), "busy");
  assert.equal(orderStatusTone(undefined), "busy");
});

const products = [
  { id: "p1", sku: "BAK-002", name: "Bread 2" },
  { id: "p2", sku: "BEV-004", name: "Juice 4" },
];

test("purchaseRows: newest first, product names from the catalogue, limited", () => {
  const sales = [
    { id: "s1", product_id: "p1", quantity: 3, amount: "8.31", sold_on: "2026-11-01" },
    { id: "s2", product_id: "p2", quantity: 1, amount: "4.00", sold_on: "2026-11-03" },
    { id: "s3", product_id: "zz", quantity: 2, amount: "1.00", sold_on: "2026-11-02" },
  ];
  const rows = purchaseRows(sales, productIndex(products), 2);
  assert.deepEqual(
    rows.map((row) => [row.key, row.name, row.sku, row.date]),
    [
      ["s2", "Juice 4", "BEV-004", "3 Nov 2026"],
      ["s3", "Unknown product", "", "2 Nov 2026"],
    ],
  );
  assert.equal(rows[0].quantity, 1);
  assert.equal(rows[0].amount, "4.00");
});

test("purchaseRows: no sales, no rows", () => {
  assert.deepEqual(purchaseRows([], productIndex([]), 10), []);
  assert.deepEqual(purchaseRows(null, productIndex(null), 10), []);
});

test("retailerKpis: only from real order data; cancelled orders not counted as spent", () => {
  assert.deepEqual(retailerKpis([]), []);
  const tiles = retailerKpis([
    { status: "DELIVERED", total_amount: "100.50" },
    { status: "DELIVERED", total_amount: "20" },
    { status: "SHIPPED", total_amount: "9.50" },
    { status: "CANCELLED", total_amount: "500" },
  ]);
  assert.deepEqual(
    tiles.map((tile) => [tile.key, tile.label, tile.value]),
    [
      ["orders", "Orders", "4"],
      ["delivered", "Delivered", "2"],
      ["spent", "Total spent", "EGP 130.00"],
    ],
  );
  assert.equal(tiles[2].note, "Last 4 orders, cancelled not counted");
});

test("retailerKpis: no spent tile when no order has a total", () => {
  const tiles = retailerKpis([{ status: "PENDING" }]);
  assert.deepEqual(tiles.map((tile) => tile.key), ["orders", "delivered"]);
});
