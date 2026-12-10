/** POST-based SSE client; EventSource cannot send the message payload itself. */

import { API_BASE_URL, ApiError, api } from "./api.js";
import { statusFromFrame } from "./status.js";

/**
 * The chat stops waiting at these statuses: finished, or paused for a manager.
 * The backend stream only closes for finished statuses, and with a Celery worker
 * it never hears about awaiting_approval, so the client must stop by itself.
 */
export const STOP_STATUSES = new Set(["completed", "failed", "cancelled", "awaiting_approval"]);

export function parseSseBuffer(buffer, onEvent) {
  const frames = buffer.split("\n\n");
  const remainder = frames.pop() || "";
  for (const frame of frames) {
    let event = "message";
    let data = "";
    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data += `${line.slice(5).trim()}\n`;
      else if (line.startsWith(":")) continue;
    }
    if (!data.trim()) continue;
    try {
      onEvent({ event, data: JSON.parse(data.trim()) });
    } catch {
      onEvent({ event, data: data.trim() });
    }
  }
  return remainder;
}

export async function streamExecution(
  token,
  conversationId,
  payload,
  onEvent,
  { signal } = {},
) {
  const response = await fetch(
    `${API_BASE_URL}/chat/conversations/${conversationId}/stream`,
    {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
      signal,
    },
  );
  if (!response.ok || !response.body) {
    let message = `Stream failed (HTTP ${response.status})`;
    let code = "API_ERROR";
    try {
      const body = await response.json();
      message = body?.error?.message || message;
      code = body?.error?.code || code;
    } catch {
      // The error frame below keeps the UI informative without hiding status.
    }
    throw new ApiError(message, { status: response.status, code });
  }

  const reader = response.body.getReader();
  // Cancelling the reader ends the read loop below when the caller stops waiting.
  const stop = () => {
    reader.cancel().catch(() => {});
  };
  if (signal?.aborted) stop();
  else signal?.addEventListener("abort", stop, { once: true });

  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = parseSseBuffer(buffer, onEvent);
    }
  } catch (error) {
    if (signal?.aborted) return;
    throw error;
  } finally {
    signal?.removeEventListener("abort", stop);
  }
  if (signal?.aborted) return;
  buffer += decoder.decode();
  if (buffer) parseSseBuffer(`${buffer}\n\n`, onEvent);
}

/** Wait `ms`, or less if `signal` is aborted first. */
function sleep(ms, signal) {
  return new Promise((resolve) => {
    if (signal?.aborted) {
      resolve();
      return;
    }
    const finish = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, ms);
    signal?.addEventListener("abort", finish, { once: true });
  });
}

/**
 * Ask for the execution every `intervalMs` until its status is in `until`.
 * Returns { status, detail, timedOut, stopped }; it never throws a timeout.
 */
export async function pollExecution(
  getExecution,
  executionId,
  { until = STOP_STATUSES, intervalMs = 700, timeoutMs = 120000, signal, onPoll } = {},
) {
  const deadline = Date.now() + timeoutMs;
  let detail = null;
  while (Date.now() < deadline) {
    await sleep(intervalMs, signal);
    if (signal?.aborted) return { status: detail?.status ?? null, detail, timedOut: false, stopped: true };
    detail = await getExecution(executionId);
    if (signal?.aborted) return { status: detail?.status ?? null, detail, timedOut: false, stopped: true };
    onPoll?.(detail);
    if (until.has(detail.status)) return { status: detail.status, detail, timedOut: false, stopped: false };
  }
  return { status: detail?.status ?? null, detail, timedOut: true, stopped: false };
}

/**
 * Send a message, subscribe to its SSE events and dispatch the queued execution
 * as soon as the first frame exposes its id. Streaming starts before the
 * dispatch, so no durable event is missed, and callers still receive every frame.
 * While the stream is open the execution is also polled, so the call returns as
 * soon as the status is finished or awaiting_approval, even if the stream stays open.
 */
export async function streamAndRunExecution(
  token,
  conversationId,
  payload,
  onEvent,
  {
    signal,
    run = (executionId) => api.runExecution(token, executionId),
    getExecution = (executionId) => api.execution(token, executionId),
    pollIntervalMs = 700,
    pollTimeoutMs = 120000,
  } = {},
) {
  const stopAll = new AbortController();
  const stop = () => stopAll.abort();
  if (signal?.aborted) stop();
  else signal?.addEventListener("abort", stop, { once: true });

  let executionId = null;
  let lastStatus = null;
  let dispatch = null;
  let poller = null;
  let failure = null;

  const fail = (error) => {
    if (failure === null) failure = error;
    stop();
  };

  try {
    await streamExecution(
      token,
      conversationId,
      payload,
      (frame) => {
        if (stopAll.signal.aborted) return;
        if (!executionId && frame.data?.execution_id) {
          executionId = String(frame.data.execution_id);
          dispatch = Promise.resolve()
            .then(() => run(executionId))
            .catch(fail);
          poller = pollExecution(getExecution, executionId, {
            intervalMs: pollIntervalMs,
            timeoutMs: pollTimeoutMs,
            signal: stopAll.signal,
            onPoll: (detail) => {
              if (detail.status === lastStatus) return;
              lastStatus = detail.status;
              onEvent({
                event: "status",
                data: {
                  execution_id: executionId,
                  status: detail.status,
                  result_payload: detail.result_payload ?? null,
                },
              });
            },
          })
            .then((result) => {
              if (!result.stopped) stop(); // finished, paused or timed out
            })
            .catch(fail);
        }
        lastStatus = statusFromFrame(frame, lastStatus);
        onEvent(frame);
        if (STOP_STATUSES.has(lastStatus)) stop();
      },
      { signal: stopAll.signal },
    );
    // The stream may close before the execution settles (it is still queued or
    // running): keep polling until the poller decides.
    if (dispatch) await dispatch;
    if (poller) await poller;
  } finally {
    stop();
    signal?.removeEventListener("abort", stop);
  }
  if (failure) throw failure;
  return executionId;
}
