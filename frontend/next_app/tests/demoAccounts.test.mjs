import assert from "node:assert/strict";
import test from "node:test";

import { demoAccounts } from "../lib/demoAccounts.js";

test("demoAccounts: hidden unless the flag is exactly true", () => {
  assert.deepEqual(demoAccounts(undefined), []);
  assert.deepEqual(demoAccounts(""), []);
  assert.deepEqual(demoAccounts("false"), []);
  assert.deepEqual(demoAccounts("1"), []);
});

test("demoAccounts: one email per role, never a password", () => {
  const accounts = demoAccounts("true");
  assert.deepEqual(
    accounts.map((item) => [item.role, item.email]),
    [
      ["Manager", "manager@distrimin.local"],
      ["Sales rep", "salesrep01@distrimin.local"],
      ["Retailer", "retailer01@distrimin.local"],
    ],
  );
  for (const item of accounts) assert.deepEqual(Object.keys(item).sort(), ["email", "role"]);
});
