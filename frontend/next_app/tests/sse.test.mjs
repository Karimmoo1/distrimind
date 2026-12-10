import assert from "node:assert/strict";
import test from "node:test";

import { pollExecution, parseSseBuffer, streamAndRunExecution } from "../lib/sse.js";

/** A fake SSE response that sends `frames` and then stays open, like the real
 * backend stream while a Celery worker pauses the execution for approval. */
function openEndedStream(frames) {
  const encoder = new TextEncoder();
  const pending = [...frames];
  return new Response(
    new ReadableStream({
      pull(controller) {
        if (pending.length) {
          controller.enqueue(encoder.encode(pending.shift()));
          return undefined;
        }
        return new Promise(() => {}); // never sends anything else
      },
    }),
    { status: 200, headers: { "Content-Type": "text/event-stream" } },
  );
}

/** Fails the test instead of hanging forever. */
function within(ms, promise) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`still waiting after ${ms} ms`)), ms);
    }),
  ]).finally(() => clearTimeout(timer));
}

test("parseSseBuffer emits complete JSON frames and keeps partial data", () => {
  const events = [];
  const remainder = parseSseBuffer(
    'id: 1\nevent: status\ndata: {"status":"running"}\n\nevent: token\ndata: {"value":"hi"}\n\n: ping\n\nid: 2\nevent: completed\ndata: {"ok":true}',
    (event) => events.push(event),
  );
  assert.deepEqual(events, [
    { event: "status", data: { status: "running" } },
    { event: "token", data: { value: "hi" } },
  ]);
  assert.equal(remainder, 'id: 2\nevent: completed\ndata: {"ok":true}');
});

test("parseSseBuffer tolerates non-JSON data frames", () => {
  const events = [];
  parseSseBuffer("event: error\ndata: plain failure\n\n", (event) => events.push(event));
  assert.deepEqual(events, [{ event: "error", data: "plain failure" }]);
});

test("streamAndRunExecution dispatches the queued execution once", async () => {
  const frames = [
    'event: status\ndata: {"execution_id":"exec-1","status":"queued"}\n\n',
    'event: status\ndata: {"execution_id":"exec-1","sequence":1,"payload":{"status":"queued"}}\n\n',
    'event: completed\ndata: {"execution_id":"exec-1","status":"completed"}\n\n',
  ];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    assert.match(String(url), /\/chat\/conversations\/conv-1\/stream$/);
    const encoder = new TextEncoder();
    const pending = [...frames];
    return new Response(
      new ReadableStream({
        pull(controller) {
          if (pending.length === 0) {
            controller.close();
            return;
          }
          controller.enqueue(encoder.encode(pending.shift()));
        },
      }),
      { status: 200, headers: { "Content-Type": "text/event-stream" } },
    );
  };

  const received = [];
  const dispatched = [];
  try {
    const executionId = await streamAndRunExecution(
      "token",
      "conv-1",
      { content: "what is the stock for now" },
      (frame) => received.push(frame.event),
      { run: async (id) => dispatched.push(id) },
    );
    assert.equal(executionId, "exec-1");
    assert.deepEqual(dispatched, ["exec-1"]);
    assert.deepEqual(received, ["status", "status", "completed"]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("streamAndRunExecution polls until the queued execution settles", async () => {
  const frames = [
    'event: status\ndata: {"execution_id":"exec-2","status":"queued"}\n\n',
    'event: message_queued\ndata: {"execution_id":"exec-2"}\n\n',
  ];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    assert.match(String(url), /\/chat\/conversations\/conv-2\/stream$/);
    const encoder = new TextEncoder();
    const pending = [...frames];
    return new Response(
      new ReadableStream({
        pull(controller) {
          if (pending.length === 0) {
            controller.close();
            return;
          }
          controller.enqueue(encoder.encode(pending.shift()));
        },
      }),
      { status: 200, headers: { "Content-Type": "text/event-stream" } },
    );
  };

  const dispatched = [];
  const polled = [];
  const statuses = [];
  try {
    await streamAndRunExecution(
      "token",
      "conv-2",
      { content: "forecast demand for next month" },
      ({ event, data }) => {
        if (event === "status") statuses.push(data.status);
      },
      {
        run: async (id) => dispatched.push(id),
        getExecution: async (id) => {
          polled.push(id);
          return polled.length === 1
            ? { status: "running", result_payload: null }
            : { status: "completed", result_payload: { answer: "done" } };
        },
        pollIntervalMs: 1,
      },
    );
    assert.deepEqual(dispatched, ["exec-2"]);
    assert.deepEqual(polled, ["exec-2", "exec-2"]);
    assert.deepEqual(statuses, ["queued", "running", "completed"]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("streamAndRunExecution stops waiting at awaiting_approval while the stream is still open", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    openEndedStream(['event: status\ndata: {"execution_id":"exec-3","status":"queued"}\n\n']);
  const statuses = [];
  const polled = [];
  try {
    const executionId = await within(
      2000,
      streamAndRunExecution(
        "token",
        "conv-3",
        { content: "optimize today's delivery routes" },
        ({ event, data }) => {
          if (event === "status") statuses.push(data.status);
        },
        {
          run: async () => ({ status: "queued" }),
          getExecution: async (id) => {
            polled.push(id);
            return { status: "awaiting_approval", result_payload: null };
          },
          pollIntervalMs: 1,
        },
      ),
    );
    assert.equal(executionId, "exec-3");
    assert.deepEqual(polled, ["exec-3"]);
    assert.deepEqual(statuses, ["queued", "awaiting_approval"]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("streamAndRunExecution stops at an approval_required frame without polling", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    openEndedStream([
      'event: status\ndata: {"execution_id":"exec-4","status":"queued"}\n\n',
      'event: approval_required\ndata: {"execution_id":"exec-4","sequence":3,"payload":{"approval_id":"ap-1"}}\n\n',
    ]);
  const received = [];
  const polled = [];
  try {
    await within(
      2000,
      streamAndRunExecution("token", "conv-4", { content: "x" }, (frame) => received.push(frame.event), {
        run: async () => ({ status: "queued" }),
        getExecution: async (id) => {
          polled.push(id);
          return { status: "running" };
        },
        pollIntervalMs: 500,
      }),
    );
    assert.deepEqual(received, ["status", "approval_required"]);
    assert.deepEqual(polled, []);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("streamAndRunExecution stops and rethrows when starting the execution fails", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    openEndedStream(['event: status\ndata: {"execution_id":"exec-5","status":"queued"}\n\n']);
  const conflict = Object.assign(new Error("Another execution is already active in this conversation"), {
    status: 409,
    code: "CONFLICT",
  });
  const polled = [];
  try {
    await assert.rejects(
      within(
        2000,
        streamAndRunExecution("token", "conv-5", { content: "x" }, () => {}, {
          run: async () => {
            throw conflict;
          },
          getExecution: async (id) => {
            polled.push(id);
            return { status: "queued" };
          },
          pollIntervalMs: 50,
        }),
      ),
      (error) => error === conflict,
    );
    assert.deepEqual(polled, []);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("pollExecution waits for a finished status and reports a timeout", async () => {
  const answers = ["awaiting_approval", "running", "completed"];
  const seen = [];
  const done = await pollExecution(async () => ({ status: answers.shift() }), "exec-6", {
    intervalMs: 1,
    until: new Set(["completed", "failed", "cancelled"]),
    onPoll: (detail) => seen.push(detail.status),
  });
  assert.equal(done.status, "completed");
  assert.equal(done.timedOut, false);
  assert.deepEqual(seen, ["awaiting_approval", "running", "completed"]);

  const stuck = await pollExecution(async () => ({ status: "running" }), "exec-7", {
    intervalMs: 5,
    timeoutMs: 30,
    until: new Set(["completed"]),
  });
  assert.equal(stuck.status, "running");
  assert.equal(stuck.timedOut, true);
});

test("pollExecution stops quickly when its signal is aborted", async () => {
  const controller = new AbortController();
  let calls = 0;
  const started = Date.now();
  setTimeout(() => controller.abort(), 20);
  const result = await pollExecution(
    async () => {
      calls += 1;
      return { status: "running" };
    },
    "exec-8",
    { intervalMs: 5000, timeoutMs: 60000, until: new Set(["completed"]), signal: controller.signal },
  );
  assert.equal(result.stopped, true);
  assert.equal(result.timedOut, false);
  assert.equal(calls, 0);
  assert.ok(Date.now() - started < 1000);
});
