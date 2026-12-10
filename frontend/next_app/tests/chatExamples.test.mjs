import assert from "node:assert/strict";
import test from "node:test";

import { examplePrompts } from "../lib/messageText.js";

test("examplePrompts: manager planning questions", () => {
  assert.deepEqual(examplePrompts("MANAGER"), [
    "Which products are low on stock?",
    "Plan delivery routes for today's orders.",
    "Which products violate the minimum margin?",
    "Forecast demand for next week.",
  ]);
});

test("examplePrompts: retailer questions", () => {
  assert.deepEqual(examplePrompts("retailer"), [
    "How can I avoid the small-order fee?",
    "Show my recent orders",
    "What do I buy most often?",
    "What is the price of BAK-002?",
  ]);
});

test("examplePrompts: sales reps get the planning questions; unknown roles none", () => {
  assert.deepEqual(examplePrompts("sales_rep"), examplePrompts("manager"));
  assert.deepEqual(examplePrompts("auditor"), []);
  assert.deepEqual(examplePrompts(null), []);
});
