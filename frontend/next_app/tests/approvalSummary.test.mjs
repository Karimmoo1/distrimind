import assert from "node:assert/strict";
import test from "node:test";

import { decisionHint, expiresIn, operationLabel, summarizeApproval } from "../lib/approvalSummary.js";

// Payload shapes follow backend/app/orchestration/graph.py (_propose_*_actions).
const routeApproval = {
  operation_type: "route_dispatch",
  payload: {
    execution_id: "exec-1",
    conversation_id: "conv-1",
    actions: [
      {
        type: "route_dispatch",
        routes: [
          {
            vehicle_id: "veh-1",
            stops: [
              { delivery_id: "d1", sequence: 1, distance_km: "10.5" },
              { delivery_id: "d2", sequence: 2, distance_km: "2" },
              { delivery_id: "d3", sequence: 3, distance_km: "3.25" },
            ],
          },
          {
            vehicle_id: "veh-2",
            stops: [
              { delivery_id: "d4", sequence: 1, distance_km: "0" },
              { delivery_id: "d5", sequence: 2, distance_km: "7.75" },
            ],
          },
        ],
      },
    ],
  },
};

test("route_dispatch: stops, vehicles and total distance, with raw details", () => {
  const summary = summarizeApproval(routeApproval);
  assert.equal(summary.label, "Route dispatch");
  assert.deepEqual(summary.lines, ["5 stops, 2 vehicles, 23.5 km in total"]);
  assert.deepEqual(summary.details, routeApproval.payload);
});

test("route_dispatch: singular words and bad distances are handled", () => {
  const summary = summarizeApproval({
    operation_type: "route_dispatch",
    payload: {
      actions: [
        {
          type: "route_dispatch",
          routes: [{ vehicle_id: "v", stops: [{ delivery_id: "d", distance_km: "not a number" }] }],
        },
      ],
    },
  });
  assert.deepEqual(summary.lines, ["1 stop, 1 vehicle, 0 km in total"]);
});

test("price_change: 'Set SKU price to X' with the full reason (the payload has no old price)", () => {
  const summary = summarizeApproval({
    operation_type: "price_change",
    payload: {
      actions: [
        {
          type: "price_change",
          product_id: "p1",
          sku: "BAK-002",
          new_price: "3.26",
          reason: "Margin is below the 20% target",
        },
      ],
    },
  });
  assert.equal(summary.label, "Price change");
  assert.equal(summary.headline, "Set BAK-002 price to 3.26");
  assert.deepEqual(summary.lines, ["Set BAK-002 price to 3.26. Reason: Margin is below the 20% target"]);
  assert.equal(summary.details, null);
});

test("price_change: 'Change ... from old to new' when the old price is in the payload", () => {
  const summary = summarizeApproval({
    operation_type: "price_change",
    payload: { actions: [{ type: "price_change", sku: "BAK-002", old_price: "2.77", new_price: "3.26" }] },
  });
  assert.equal(summary.headline, "Change BAK-002 price from 2.77 to 3.26");
  assert.deepEqual(summary.lines, ["Change BAK-002 price from 2.77 to 3.26"]);
});

test("price_change: several products get one short headline", () => {
  const actions = ["BAK-002", "BEV-004", "DAI-001", "SNA-003"].map((sku) => ({ type: "price_change", sku, new_price: "1" }));
  const summary = summarizeApproval({ operation_type: "price_change", payload: { actions } });
  assert.equal(summary.headline, "Set new prices for 4 products: BAK-002, BEV-004, DAI-001 and 1 more");
  assert.equal(summary.lines.length, 4);
});

test("price_change without a reason or SKU still reads clearly", () => {
  const summary = summarizeApproval({
    operation_type: "price_change",
    payload: { actions: [{ type: "price_change", new_price: "3" }] },
  });
  assert.deepEqual(summary.lines, ["Set an unknown product's price to 3"]);
});

test("reorder: 'Reorder N units of SKU' from the payload, no raw details needed", () => {
  const payload = {
    actions: [
      { type: "reorder", sku: "BEV-004", quantity: 1171, estimated_cost: "2345.60" },
      { type: "reorder", sku: "B", quantity: 5 },
    ],
  };
  const summary = summarizeApproval({ operation_type: "reorder", payload });
  assert.equal(summary.label, "Reorder");
  assert.deepEqual(summary.lines, ["Reorder 1171 units of BEV-004 (estimated cost 2345.60)", "Reorder 5 units of B"]);
  assert.equal(summary.headline, "Reorder 2 products: BEV-004 and B");
  assert.equal(summary.details, null);
});

test("reorder: one product, the headline is the line itself", () => {
  const summary = summarizeApproval({
    operation_type: "reorder",
    payload: { actions: [{ type: "reorder", sku: "BEV-004", quantity: 1 }] },
  });
  assert.equal(summary.headline, "Reorder 1 unit of BEV-004");
});

test("route_dispatch: the headline is the route line", () => {
  assert.equal(summarizeApproval(routeApproval).headline, "5 stops, 2 vehicles, 23.5 km in total");
});

test("decisionHint: one line on what Approve and Reject do", () => {
  assert.equal(
    decisionHint(),
    "Approve: the change is applied once. Reject: nothing changes, and your reason is saved with the request.",
  );
});

test("unknown type: readable label and line, plus raw details", () => {
  const payload = { actions: [{ type: "warehouse_transfer" }] };
  const summary = summarizeApproval({ operation_type: "warehouse_transfer", payload });
  assert.equal(summary.label, "Warehouse transfer");
  assert.deepEqual(summary.lines, ["Warehouse transfer: 1 action"]);
  assert.deepEqual(summary.details, payload);
});

test("missing or broken payload never throws", () => {
  for (const approval of [null, {}, { operation_type: "route_dispatch" }, { operation_type: "price_change", payload: { actions: "x" } }]) {
    const summary = summarizeApproval(approval);
    assert.equal(typeof summary.label, "string");
    assert.ok(Array.isArray(summary.lines));
    assert.ok(summary.lines.length >= 1);
    assert.equal(typeof summary.headline, "string");
    assert.ok(summary.headline.length > 0);
  }
});

test("operationLabel covers the backend operation types", () => {
  assert.equal(operationLabel("route_dispatch"), "Route dispatch");
  assert.equal(operationLabel("price_change"), "Price change");
  assert.equal(operationLabel("reorder"), "Reorder");
  assert.equal(operationLabel("mixed"), "Mixed changes");
  assert.equal(operationLabel(""), "Change");
});

test("expiresIn reads hours, minutes and expired", () => {
  const now = new Date("2026-12-07T10:00:00Z");
  assert.equal(expiresIn("2026-12-08T09:00:00Z", now), "expires in 23 hours");
  assert.equal(expiresIn("2026-12-07T11:20:00Z", now), "expires in 1 hour");
  assert.equal(expiresIn("2026-12-07T10:45:00Z", now), "expires in 45 minutes");
  assert.equal(expiresIn("2026-12-07T10:00:30Z", now), "expires in less than a minute");
  assert.equal(expiresIn("2026-12-07T09:00:00Z", now), "expired");
  assert.equal(expiresIn(null, now), "");
  assert.equal(expiresIn("not a date", now), "");
});
