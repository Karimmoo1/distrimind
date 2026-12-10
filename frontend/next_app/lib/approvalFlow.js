/** Pure helpers for the approval card in the chat page (testable with Node). */

import { ApiError } from "./api.js";

export const WAITING_NOTICE =
  "This conversation is waiting for approval. Decide it first, or start a new conversation.";

// Sales reps and retailers: the chat does not refresh by itself after the decision.
export const WAITING_FOR_MANAGER =
  "Your request was sent to a manager for approval. You'll see the result in this conversation once it's decided; open it again to check.";

export const WAITING_NOTICE_OTHERS =
  "Your earlier request here is still waiting for a manager. You can start a new conversation meanwhile.";

export const APPROVED_NOT_APPLIED =
  "Approved, but the action may not have been applied. Check the Approvals page.";

export const REASON_MAX_CHARS = 1000; // backend DecisionRequest.reason max_length

/**
 * The pending approval of one conversation (newest first), or null.
 * After a reload this is the only way to find it with existing endpoints: the
 * backend saves the user's message without an execution_id, so the messages
 * cannot say which execution is waiting. Skips expired requests.
 */
export function pendingApprovalForConversation(approvals, conversationId, now = new Date()) {
  if (!Array.isArray(approvals) || !conversationId) return null;
  const wanted = String(conversationId);
  const time = (value) => new Date(value).getTime();
  const matches = approvals.filter((item) => {
    if (item?.status !== "pending" || item.is_expired) return false;
    if (String(item.conversation_id ?? item.payload?.conversation_id) !== wanted) return false;
    return !item.expires_at || !(time(item.expires_at) <= now.getTime());
  });
  matches.sort((a, b) => (time(b.created_at) || 0) - (time(a.created_at) || 0));
  return matches[0] ?? null;
}

export function findPendingApproval(approvals, executionId) {
  if (!Array.isArray(approvals) || !executionId) return null;
  return approvals.find((item) => String(item?.execution_id) === String(executionId)) || null;
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Ask for the pending list a few times and match on execution_id. With a Celery
 * worker the approval_required event never reaches the chat stream, so this list
 * is how the card finds its approval. API errors are not caught here.
 */
export async function lookupPendingApproval(
  listPending,
  executionId,
  { tries = 5, delayMs = 1000, sleep = wait, isCancelled = () => false } = {},
) {
  for (let attempt = 1; attempt <= tries; attempt += 1) {
    if (attempt > 1) await sleep(delayMs);
    if (isCancelled()) return null;
    const found = findPendingApproval(await listPending(), executionId);
    if (found) return found;
    if (isCancelled()) return null;
  }
  return null;
}

/** approval_id from an approval_required SSE frame (live or replayed shape). */
export function approvalIdFromFrame(frame) {
  if (frame?.event !== "approval_required") return null;
  const data = frame.data;
  if (!data || typeof data !== "object") return null;
  const id = data.payload?.approval_id ?? data.approval_id;
  return id ? String(id) : null;
}

/** The backend's 409 when another execution of the conversation is still active. */
export function isActiveExecutionConflict(error) {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    /already active/i.test(String(error.message))
  );
}

/** Error text for the form, or null when the decision can be sent. */
export function validateDecision(decision, reason) {
  const text = String(reason ?? "").trim();
  if (decision === "reject" && !text) return "A reason is required to reject.";
  if (text.length > REASON_MAX_CHARS) {
    return `The reason can be at most ${REASON_MAX_CHARS} characters.`;
  }
  return null;
}

/**
 * What to tell the manager after a decision, from the polling result
 * { status, timedOut, errorMessage }. Success is claimed only for "completed".
 */
export function decisionMessage(decision, { status, timedOut, errorMessage } = {}) {
  const approved = decision === "approve";
  if (status === "completed" && !timedOut) {
    return {
      tone: "notice",
      text: approved ? "Approved. The change was applied." : "Rejected. Nothing was changed.",
    };
  }
  if (status === "failed" || status === "cancelled") {
    const detail = errorMessage ? `: ${errorMessage}` : ".";
    return {
      tone: "error",
      text: `${approved ? "Approved" : "Rejected"}, but the execution ${status}${detail}`,
    };
  }
  if (approved) return { tone: "warning", text: APPROVED_NOT_APPLIED };
  return {
    tone: "warning",
    text: "Rejected, but the conversation has not finished updating yet. Reload it in a moment.",
  };
}

/** API errors carry a readable backend message; anything else gets a fallback. */
export function readableError(error, fallback = "Something went wrong. Please try again.") {
  if (error instanceof ApiError && error.message) return error.message;
  return fallback;
}
