import assert from "node:assert/strict";
import test from "node:test";

import { ApiError } from "../lib/api.js";
import {
  APPROVED_NOT_APPLIED,
  WAITING_NOTICE,
  approvalIdFromFrame,
  decisionMessage,
  findPendingApproval,
  isActiveExecutionConflict,
  lookupPendingApproval,
  pendingApprovalForConversation,
  readableError,
  validateDecision,
} from "../lib/approvalFlow.js";

// Shapes as the backend returns them: GET /chat/conversations/{id}/messages
// (MessageResult) and GET /approvals?status=pending (ApprovalResult).
const NOW = new Date("2026-12-07T12:00:00Z");

function pendingApproval(overrides = {}) {
  return {
    id: "ap-1",
    execution_id: "exec-1",
    conversation_id: "conv-1",
    operation_type: "route_dispatch",
    payload: { execution_id: "exec-1", conversation_id: "conv-1", actions: [] },
    status: "pending",
    reason: null,
    created_at: "2026-12-07T10:00:00Z",
    expires_at: "2026-12-08T10:00:00Z",
    is_expired: false,
    ...overrides,
  };
}

test("bug repro: after F5 the messages cannot tell, the pending list can", () => {
  // A conversation waiting for approval: only the user's message exists, and
  // the backend saves it without an execution_id.
  const messages = [
    {
      id: "m1",
      role: "user",
      content: "Plan delivery routes for today's orders.",
      execution_id: null,
      created_at: "2026-12-07T10:00:00Z",
    },
  ];
  assert.equal(messages.some((message) => message.execution_id), false);

  const found = pendingApprovalForConversation([pendingApproval()], "conv-1", NOW);
  assert.equal(found?.id, "ap-1");
  assert.equal(found.execution_id, "exec-1");
});

test("pendingApprovalForConversation matches on conversation_id only", () => {
  const list = [
    pendingApproval({ id: "ap-other", conversation_id: "conv-2", execution_id: "exec-2" }),
    pendingApproval({ id: "ap-mine" }),
  ];
  assert.equal(pendingApprovalForConversation(list, "conv-1", NOW)?.id, "ap-mine");
  assert.equal(pendingApprovalForConversation(list, "conv-3", NOW), null);
});

test("pendingApprovalForConversation falls back to payload.conversation_id", () => {
  const item = pendingApproval({ conversation_id: undefined });
  assert.equal(pendingApprovalForConversation([item], "conv-1", NOW)?.id, "ap-1");
});

test("pendingApprovalForConversation returns the newest pending approval", () => {
  const list = [
    pendingApproval({ id: "ap-old", created_at: "2026-12-07T08:00:00Z" }),
    pendingApproval({ id: "ap-new", created_at: "2026-12-07T11:00:00Z" }),
    pendingApproval({ id: "ap-mid", created_at: "2026-12-07T09:30:00Z" }),
  ];
  assert.equal(pendingApprovalForConversation(list, "conv-1", NOW)?.id, "ap-new");
});

test("pendingApprovalForConversation ignores expired and decided approvals", () => {
  const list = [
    pendingApproval({ id: "ap-flagged", is_expired: true, created_at: "2026-12-07T11:59:00Z" }),
    pendingApproval({ id: "ap-past", expires_at: "2026-12-07T11:00:00Z", created_at: "2026-12-07T11:58:00Z" }),
    pendingApproval({ id: "ap-approved", status: "approved", created_at: "2026-12-07T11:57:00Z" }),
    pendingApproval({ id: "ap-expired", status: "expired", created_at: "2026-12-07T11:56:00Z" }),
  ];
  assert.equal(pendingApprovalForConversation(list, "conv-1", NOW), null);
  list.push(pendingApproval({ id: "ap-live", created_at: "2026-12-07T09:00:00Z" }));
  assert.equal(pendingApprovalForConversation(list, "conv-1", NOW)?.id, "ap-live");
});

test("pendingApprovalForConversation handles missing input", () => {
  assert.equal(pendingApprovalForConversation(null, "conv-1", NOW), null);
  assert.equal(pendingApprovalForConversation([], "conv-1", NOW), null);
  assert.equal(pendingApprovalForConversation([pendingApproval()], null, NOW), null);
  assert.equal(pendingApprovalForConversation([null, {}], "conv-1", NOW), null);
});

test("findPendingApproval matches on execution_id", () => {
  const list = [
    { id: "ap-1", execution_id: "exec-1", status: "pending" },
    { id: "ap-2", execution_id: "exec-2", status: "pending" },
  ];
  assert.equal(findPendingApproval(list, "exec-2")?.id, "ap-2");
  assert.equal(findPendingApproval(list, "exec-9"), null);
  assert.equal(findPendingApproval(null, "exec-1"), null);
});

test("lookupPendingApproval retries until the approval appears in the pending list", async () => {
  const lists = [[], [{ id: "ap-x", execution_id: "other" }], [{ id: "ap-1", execution_id: "exec-1" }]];
  const sleeps = [];
  let calls = 0;
  const found = await lookupPendingApproval(
    async () => {
      calls += 1;
      return lists.shift() ?? [];
    },
    "exec-1",
    { sleep: async (ms) => sleeps.push(ms) },
  );
  assert.equal(found?.id, "ap-1");
  assert.equal(calls, 3);
  assert.deepEqual(sleeps, [1000, 1000]);
});

test("lookupPendingApproval gives up after 5 tries", async () => {
  let calls = 0;
  const found = await lookupPendingApproval(
    async () => {
      calls += 1;
      return [];
    },
    "exec-1",
    { sleep: async () => {} },
  );
  assert.equal(found, null);
  assert.equal(calls, 5);
});

test("lookupPendingApproval stops when the user leaves the conversation", async () => {
  let calls = 0;
  let left = false;
  const found = await lookupPendingApproval(
    async () => {
      calls += 1;
      left = true; // the user opens another conversation after the first try
      return [];
    },
    "exec-1",
    { sleep: async () => {}, isCancelled: () => left },
  );
  assert.equal(found, null);
  assert.equal(calls, 1);
});

test("lookupPendingApproval lets API errors through (the page shows them)", async () => {
  const boom = new ApiError("Not allowed", { status: 403 });
  await assert.rejects(
    lookupPendingApproval(async () => {
      throw boom;
    }, "exec-1", { sleep: async () => {} }),
    (error) => error === boom,
  );
});

test("approvalIdFromFrame reads live and replayed approval_required frames", () => {
  assert.equal(
    approvalIdFromFrame({ event: "approval_required", data: { payload: { approval_id: "ap-1" } } }),
    "ap-1",
  );
  assert.equal(approvalIdFromFrame({ event: "approval_required", data: { approval_id: "ap-2" } }), "ap-2");
  assert.equal(approvalIdFromFrame({ event: "status", data: { payload: { approval_id: "x" } } }), null);
  assert.equal(approvalIdFromFrame({ event: "approval_required", data: "text" }), null);
});

test("isActiveExecutionConflict recognises only the 'already active' 409", () => {
  const conflict = new ApiError("Another execution is already active in this conversation", {
    status: 409,
    code: "CONFLICT",
  });
  assert.equal(isActiveExecutionConflict(conflict), true);
  assert.equal(
    isActiveExecutionConflict(new ApiError("Execution is already completed", { status: 409, code: "CONFLICT" })),
    false,
  );
  assert.equal(isActiveExecutionConflict(new Error("already active")), false);
  assert.match(WAITING_NOTICE, /^This conversation is waiting for approval\. Decide it first, or start a new conversation\.$/);
});

test("validateDecision: reject needs a reason, approve does not", () => {
  assert.equal(validateDecision("approve", ""), null);
  assert.equal(validateDecision("approve", "ok"), null);
  assert.equal(validateDecision("reject", "   "), "A reason is required to reject.");
  assert.equal(validateDecision("reject", "Too far"), null);
  assert.equal(validateDecision("reject", "x".repeat(1001)), "The reason can be at most 1000 characters.");
});

test("decisionMessage never claims success unless the execution finished", () => {
  assert.deepEqual(decisionMessage("approve", { status: "completed", timedOut: false }), {
    tone: "notice",
    text: "Approved. The change was applied.",
  });
  assert.deepEqual(decisionMessage("reject", { status: "completed", timedOut: false }), {
    tone: "notice",
    text: "Rejected. Nothing was changed.",
  });
  assert.deepEqual(decisionMessage("approve", { status: "running", timedOut: true }), {
    tone: "warning",
    text: APPROVED_NOT_APPLIED,
  });
  assert.equal(
    APPROVED_NOT_APPLIED,
    "Approved, but the action may not have been applied. Check the Approvals page.",
  );
  assert.equal(decisionMessage("reject", { status: "running", timedOut: true }).tone, "warning");
  const failed = decisionMessage("approve", {
    status: "failed",
    timedOut: false,
    errorMessage: "Delivery is already IN_TRANSIT",
  });
  assert.equal(failed.tone, "error");
  assert.match(failed.text, /failed: Delivery is already IN_TRANSIT/);
});

test("readableError shows API messages but hides other details", () => {
  assert.equal(readableError(new ApiError("Not allowed", { status: 403 })), "Not allowed");
  const crash = new TypeError("Cannot read properties of undefined (reading 'id')");
  assert.equal(readableError(crash, "Could not send the decision."), "Could not send the decision.");
  assert.equal(readableError(null), "Something went wrong. Please try again.");
});
