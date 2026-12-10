/** Human labels for execution statuses. Mirrors backend app/chat/enums.py. */

const LABELS = {
  queued: "Queued",
  running: "Running",
  awaiting_approval: "Waiting for approval",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

const TONES = {
  queued: "busy",
  running: "busy",
  awaiting_approval: "waiting",
  completed: "done",
  failed: "failed",
  cancelled: "failed",
};

// Event types that set the execution status (backend TERMINAL_BY_EVENT).
const STATUS_BY_EVENT = {
  approval_required: "awaiting_approval",
  completed: "completed",
  error: "failed",
};

const FINISHED = new Set(["completed", "failed", "cancelled"]);

export function statusLabel(status) {
  if (!status) return "";
  return LABELS[status] || String(status).replaceAll("_", " ");
}

export function statusTone(status) {
  return TONES[status] || "busy";
}

/** True when the execution will not change any more (awaiting_approval can). */
export function isFinished(status) {
  return FINISHED.has(status);
}

/** The status after one SSE frame; other frames keep the previous status. */
export function statusFromFrame(frame, previous = null) {
  if (frame?.event === "status") {
    return frame.data?.status ?? frame.data?.payload?.status ?? previous;
  }
  return STATUS_BY_EVENT[frame?.event] ?? previous;
}
