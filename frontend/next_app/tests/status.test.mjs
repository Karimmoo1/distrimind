import assert from "node:assert/strict";
import test from "node:test";

import { isFinished, statusFromFrame, statusLabel, statusTone } from "../lib/status.js";

test("statusLabel gives a clear label for every execution status", () => {
  assert.equal(statusLabel("queued"), "Queued");
  assert.equal(statusLabel("running"), "Running");
  assert.equal(statusLabel("awaiting_approval"), "Waiting for approval");
  assert.equal(statusLabel("completed"), "Completed");
  assert.equal(statusLabel("failed"), "Failed");
  assert.equal(statusLabel("cancelled"), "Cancelled");
});

test("statusLabel never shows an empty or raw value", () => {
  assert.equal(statusLabel(null), "");
  assert.equal(statusLabel(undefined), "");
  assert.equal(statusLabel("something_new"), "something new");
});

test("statusTone groups statuses for styling", () => {
  assert.equal(statusTone("queued"), "busy");
  assert.equal(statusTone("running"), "busy");
  assert.equal(statusTone("awaiting_approval"), "waiting");
  assert.equal(statusTone("completed"), "done");
  assert.equal(statusTone("failed"), "failed");
  assert.equal(statusTone("cancelled"), "failed");
  assert.equal(statusTone("something_new"), "busy");
});

test("isFinished is true only for completed, failed and cancelled", () => {
  for (const status of ["completed", "failed", "cancelled"]) assert.equal(isFinished(status), true);
  for (const status of ["queued", "running", "awaiting_approval", null]) {
    assert.equal(isFinished(status), false);
  }
});

test("statusFromFrame reads the backend's real SSE frame shapes", () => {
  // First frame of the stream: status at the top level.
  assert.equal(statusFromFrame({ event: "status", data: { status: "queued" } }, null), "queued");
  // Stored or live status event: status inside payload.
  assert.equal(
    statusFromFrame({ event: "status", data: { payload: { status: "running" } } }, "queued"),
    "running",
  );
  // Event types that imply a status (backend TERMINAL_BY_EVENT).
  assert.equal(statusFromFrame({ event: "approval_required", data: {} }, "running"), "awaiting_approval");
  assert.equal(statusFromFrame({ event: "completed", data: {} }, "running"), "completed");
  assert.equal(statusFromFrame({ event: "error", data: "boom" }, "running"), "failed");
});

test("statusFromFrame keeps the previous status for other frames", () => {
  assert.equal(statusFromFrame({ event: "token", data: { value: "hi" } }, "running"), "running");
  assert.equal(statusFromFrame({ event: "agent_update", data: {} }, "running"), "running");
  assert.equal(statusFromFrame({ event: "status", data: {} }, "running"), "running");
  assert.equal(statusFromFrame({ event: "message_queued", data: {} }, null), null);
});
