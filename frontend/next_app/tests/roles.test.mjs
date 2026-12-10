import assert from "node:assert/strict";
import test from "node:test";

import { canOpen, hasRole, linksFor } from "../lib/roles.js";

// GET /auth/me returns the backend RoleName value, which is upper case
// (backend/app/auth/enums.py: MANAGER = "MANAGER").
const manager = { email: "manager@distrimin.local", role: "MANAGER" };
const salesRep = { role: "SALES_REP" };
const retailer = { role: "RETAILER" };

const hrefs = (user) => linksFor(user).map((link) => link.href);

test("a manager from /auth/me (role MANAGER) sees Chat, Approvals and Dashboards", () => {
  assert.deepEqual(hrefs(manager), ["/chat", "/approvals", "/dashboards"]);
});

test("sales reps and retailers from /auth/me see only their own links", () => {
  assert.deepEqual(hrefs(salesRep), ["/chat", "/dashboards"]);
  assert.deepEqual(hrefs(retailer), ["/chat", "/retailer"]);
});

test("page guards accept the upper-case roles from /auth/me", () => {
  assert.equal(canOpen(manager, "/approvals"), true);
  assert.equal(canOpen(manager, "/dashboards"), true);
  assert.equal(canOpen(salesRep, "/dashboards"), true);
  assert.equal(canOpen(retailer, "/retailer"), true);
  assert.equal(canOpen(salesRep, "/approvals"), false);
  assert.equal(canOpen(retailer, "/approvals"), false);
  assert.equal(canOpen(manager, "/retailer"), false);
});

test("lower case and stray spaces still work", () => {
  assert.equal(hasRole({ role: "manager" }, ["manager"]), true);
  assert.equal(hasRole({ role: " Manager " }, ["manager"]), true);
});

test("no user, no role or an unknown role opens nothing", () => {
  for (const user of [null, undefined, {}, { role: "" }, { role: 42 }, { role: "ADMIN" }]) {
    assert.deepEqual(hrefs(user), []);
    assert.equal(canOpen(user, "/approvals"), false);
  }
  assert.equal(canOpen(manager, "/unknown-page"), false);
});
