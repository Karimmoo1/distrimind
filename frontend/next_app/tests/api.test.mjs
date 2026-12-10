import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, SESSION_EXPIRED_MESSAGE, api, isSessionExpired, request } from "../lib/api.js";

function fakeFetch(response, status = 200) {
  return async (_url, options) => ({
    status,
    ok: status < 400,
    json: async () => response,
    options,
  });
}

test("request unwraps the shared data envelope and sends the bearer token", async () => {
  const original = globalThis.fetch;
  let seen;
  globalThis.fetch = async (url, options) => {
    seen = { url, options };
    return {
      status: 200,
      ok: true,
      json: async () => ({ data: { id: "1" }, meta: { request_id: "r" } }),
    };
  };
  try {
    const data = await api.me("token-123");
    assert.deepEqual(data, { id: "1" });
    assert.equal(seen.options.headers.Authorization, "Bearer token-123");
    assert.match(seen.url, /\/auth\/me$/);
  } finally {
    globalThis.fetch = original;
  }
});

async function captureCalls(run) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return { status: 200, ok: true, json: async () => ({ data: { ok: true } }) };
  };
  try {
    await run();
  } finally {
    globalThis.fetch = original;
  }
  return calls;
}

test("decideApproval posts approve and reject to the real backend routes", async () => {
  const calls = await captureCalls(async () => {
    await api.decideApproval("t", "a1", "approve", null);
    await api.decideApproval("t", "a1", "reject", "Too expensive");
  });
  assert.equal(calls.length, 2);
  assert.match(calls[0].url, /\/approvals\/a1\/approve$/);
  assert.equal(calls[0].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[0].options.body), { reason: null });
  assert.match(calls[1].url, /\/approvals\/a1\/reject$/);
  assert.deepEqual(JSON.parse(calls[1].options.body), { reason: "Too expensive" });
});

test("decideApproval refuses anything but approve or reject (no /true or /false URLs)", async () => {
  // Regression: the Approvals page used to pass true/false, which built
  // /approvals/{id}/true and /approvals/{id}/false. Those routes do not exist.
  const calls = await captureCalls(async () => {
    await assert.rejects(() => api.decideApproval("t", "a1", true, null), /approve.*reject/);
    await assert.rejects(() => api.decideApproval("t", "a1", false, "no"), /approve.*reject/);
  });
  assert.equal(calls.length, 0);
});

test("approval(id) reads one approval", async () => {
  const calls = await captureCalls(() => api.approval("t", "a1"));
  assert.match(calls[0].url, /\/approvals\/a1$/);
  assert.equal(calls[0].options.method, "GET");
  assert.equal(calls[0].options.headers.Authorization, "Bearer t");
});

test("isSessionExpired is true only for an API 401", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = fakeFetch(
    { error: { code: "TOKEN_EXPIRED", message: "Token has expired", details: null } },
    401,
  );
  let caught;
  try {
    await api.conversations("old-token").catch((error) => {
      caught = error;
    });
  } finally {
    globalThis.fetch = original;
  }
  assert.equal(isSessionExpired(caught), true);
  assert.equal(isSessionExpired(new ApiError("Not allowed", { status: 403 })), false);
  assert.equal(isSessionExpired(new Error("401")), false);
  assert.equal(isSessionExpired(null), false);
  assert.equal(SESSION_EXPIRED_MESSAGE, "Your session expired. Please log in again.");
});

test("request normalizes backend error envelopes", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = fakeFetch(
    { error: { code: "PERMISSION_DENIED", message: "Not allowed", details: null, request_id: "r" } },
    403,
  );
  try {
    await assert.rejects(
      () => request("/approvals"),
      (error) =>
        error instanceof ApiError &&
        error.status === 403 &&
        error.code === "PERMISSION_DENIED" &&
        error.message === "Not allowed",
    );
  } finally {
    globalThis.fetch = original;
  }
});
