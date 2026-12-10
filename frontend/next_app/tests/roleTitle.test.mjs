import assert from "node:assert/strict";
import test from "node:test";

import { roleTitle } from "../lib/roles.js";

test("roleTitle: readable role names, upper or lower case", () => {
  assert.equal(roleTitle("MANAGER"), "Manager");
  assert.equal(roleTitle("manager"), "Manager");
  assert.equal(roleTitle("SALES_REP"), "Sales rep");
  assert.equal(roleTitle("retailer"), "Retailer");
});

test("roleTitle: unknown or missing roles", () => {
  assert.equal(roleTitle("auditor"), "Auditor");
  assert.equal(roleTitle(""), "");
  assert.equal(roleTitle(null), "");
});
