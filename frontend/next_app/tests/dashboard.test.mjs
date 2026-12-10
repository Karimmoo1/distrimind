import assert from "node:assert/strict";
import test from "node:test";

import {
  forecastRows,
  formatNumber,
  inventoryRows,
  kpiTiles,
  previewRows,
  pricingPreview,
  pricingRows,
  routeGroups,
} from "../lib/dashboard.js";

// Shapes follow backend/app/agents/*/schemas.py (model_dump(mode="json")).
const forecast = {
  horizon_days: 7,
  total_predicted_units: 1234.56,
  products: [
    { sku: "BAK-001", name: "Bread", points: [{ predicted_units: 10 }, { predicted_units: 5.5 }] },
    { sku: "BAK-002", name: "Croissant", points: [{ predicted_units: 40 }] },
    { sku: "DRY-001", name: "Rice", points: [] },
  ],
};

const inventory = {
  low_stock_count: 1,
  total_reorder_units: 120,
  recommendations: [
    { sku: "BAK-001", name: "Bread", available_units: 50, reorder_quantity: 0, low_stock: false },
    { sku: "DRY-001", name: "Rice", available_units: 3, reorder_quantity: 120, low_stock: true },
  ],
};

const pricing = {
  violations_count: 2,
  reviews: [
    { sku: "A", name: "Oil", current_price: "10.00", min_allowed_price: "12.00", recommended_price: "12.00", status: "below_min_margin" },
    { sku: "B", name: "Tea", current_price: "8.00", min_allowed_price: "6.00", recommended_price: "9.00", status: "excessive_discount" },
    { sku: "C", name: "Salt", current_price: "3.00", min_allowed_price: "2.00", recommended_price: "3.00", status: "ok" },
  ],
};

const routing = {
  planned_date: "2026-12-07",
  total_assigned_stops: 3,
  total_distance_km: 42.345,
  routes: [
    {
      plate_number: "CAI-1234",
      driver_name: "Omar",
      total_distance_km: 30.5,
      total_units: 80,
      stops: [
        { sequence: 2, business_name: "Shop B", demand_units: 30, distance_from_previous_km: 12.25 },
        { sequence: 1, business_name: "Shop A", demand_units: 50, distance_from_previous_km: 18.25 },
      ],
    },
  ],
  unassigned_stops: [{ reason: "capacity" }],
};

test("formatNumber: grouping and decimals", () => {
  assert.equal(formatNumber(1234.56), "1,235");
  assert.equal(formatNumber(42.345, 1), "42.3");
  assert.equal(formatNumber("12.00", 2), "12.00");
  assert.equal(formatNumber(null), "\u2014");
  assert.equal(formatNumber("abc"), "\u2014");
});

test("forecastRows: units summed from points, largest first", () => {
  assert.deepEqual(forecastRows(forecast), [
    { sku: "BAK-002", name: "Croissant", units: 40 },
    { sku: "BAK-001", name: "Bread", units: 15.5 },
    { sku: "DRY-001", name: "Rice", units: 0 },
  ]);
  assert.deepEqual(forecastRows(null), []);
  // All rows come back; the page decides how many to show (previewRows).
  assert.equal(forecastRows({ products: Array.from({ length: 30 }, (_, i) => ({ sku: `S${i}`, name: "x", points: [] })) }).length, 30);
});

test("previewRows: the first N rows; hidden count for the toggle", () => {
  const rows = Array.from({ length: 20 }, (_, i) => i);
  assert.deepEqual(previewRows(rows, 8), { shown: rows.slice(0, 8), hidden: 12 });
  assert.deepEqual(previewRows(rows.slice(0, 5), 8), { shown: rows.slice(0, 5), hidden: 0 });
  assert.deepEqual(previewRows(null, 8), { shown: [], hidden: 0 });
});

test("pricingPreview: every violation first, then at most 5 OK rows", () => {
  const ok = (sku) => ({ sku, tone: "done" });
  const bad = (sku) => ({ sku, tone: "failed" });
  const rows = [ok("o1"), bad("v1"), ok("o2"), ok("o3"), ok("o4"), ok("o5"), ok("o6"), ok("o7"), bad("v2")];
  const { shown, hidden } = pricingPreview(rows, 5);
  assert.deepEqual(shown.map((r) => r.sku), ["v1", "v2", "o1", "o2", "o3", "o4", "o5"]);
  assert.equal(hidden, 2);
  assert.deepEqual(pricingPreview([], 5), { shown: [], hidden: 0 });
});

test("inventoryRows: only low-stock products", () => {
  assert.deepEqual(inventoryRows(inventory), [
    { sku: "DRY-001", name: "Rice", available: 3, reorder: 120 },
  ]);
  assert.deepEqual(inventoryRows({}), []);
});

test("pricingRows: readable status and pill tone; violations are red", () => {
  const rows = pricingRows(pricing);
  assert.deepEqual(rows.map((r) => [r.sku, r.statusLabel, r.tone]), [
    ["A", "Below minimum margin", "failed"],
    ["B", "Discount too high", "failed"],
    ["C", "OK", "done"],
  ]);
  assert.equal(pricingRows({ reviews: [{ sku: "Z", status: "NEEDS_REVIEW" }] })[0].statusLabel, "Needs review");
  assert.equal(rows[0].current, "10.00");
  assert.equal(rows[0].recommended, "12.00");
});

test("routeGroups: stops in visiting order with totals", () => {
  const [route] = routeGroups(routing);
  assert.equal(route.vehicle, "CAI-1234");
  assert.equal(route.driver, "Omar");
  assert.deepEqual(route.stops.map((s) => s.name), ["Shop A", "Shop B"]);
  assert.equal(route.stops[0].km, 18.25);
  assert.equal(route.totalKm, 30.5);
  assert.deepEqual(routeGroups(undefined), []);
});

test("kpiTiles: one tile per loaded section, from real fields only", () => {
  const tiles = kpiTiles({
    forecasting: { data: forecast },
    inventory: { data: inventory },
    pricing: { data: pricing },
    routing: { data: routing },
  });
  assert.deepEqual(tiles.map((t) => [t.key, t.label, t.value, t.note]), [
    ["forecasting", "Forecast units", "1,235", "next 7 days"],
    ["inventory", "Low on stock", "1", "120 units to reorder"],
    ["pricing", "Pricing violations", "2", "of 3 products checked"],
    ["routing", "Planned stops", "3", "1 vehicle, 42.3 km"],
  ]);
});

test("kpiTiles: no tile when a section has no data (no fake numbers)", () => {
  assert.deepEqual(kpiTiles({}), []);
  const tiles = kpiTiles({ pricing: { data: pricing }, routing: { data: {} } });
  assert.deepEqual(tiles.map((t) => t.key), ["pricing"]);
});
