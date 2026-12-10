import assert from "node:assert/strict";
import test from "node:test";

import { ApiError } from "../lib/api.js";
import { WAITING_FOR_MANAGER, WAITING_NOTICE_OTHERS } from "../lib/approvalFlow.js";
import {
  ASSISTANT_BUSY,
  assistantsFor,
  chatErrorText,
  conversationTitle,
  failedRunText,
} from "../lib/chatHelp.js";

test("conversationTitle: first words of the message, at most 60 characters", () => {
  assert.equal(conversationTitle("  Which products   are low\non stock? "), "Which products are low on stock?");
  const long = "Plan delivery routes for every order that was placed today in the Cairo and Giza areas";
  const title = conversationTitle(long);
  assert.ok(title.length <= 60, title);
  assert.ok(title.endsWith("\u2026"));
  assert.ok(long.startsWith(title.slice(0, -1)));
  assert.equal(conversationTitle(""), "New conversation");
  assert.equal(conversationTitle("x".repeat(80)).length, 60);
});

test("assistantsFor: plain names, only the assistants the role may use", () => {
  assert.deepEqual(
    assistantsFor("MANAGER").map(([slug]) => slug),
    ["forecasting", "inventory", "routing", "pricing", "retailer"],
  );
  assert.deepEqual(assistantsFor("sales_rep"), assistantsFor("manager"));
  assert.deepEqual(assistantsFor("retailer").map(([slug]) => slug), ["forecasting", "retailer"]);
  assert.deepEqual(assistantsFor(null), []);
  for (const [, label] of assistantsFor("manager")) assert.doesNotMatch(label, /agent/i);
});

test("chatErrorText: busy assistant for 429/503 and provider errors", () => {
  assert.equal(chatErrorText(new ApiError("Too many requests", { status: 429, code: "RATE_LIMITED" }), "x"), ASSISTANT_BUSY);
  assert.equal(chatErrorText(new ApiError("LLM provider is unavailable", { status: 503, code: "DEPENDENCY_UNAVAILABLE" }), "x"), ASSISTANT_BUSY);
  assert.equal(ASSISTANT_BUSY, "The assistant is busy right now. Try again in a few seconds.");
});

test("chatErrorText: no technical text for network failures; backend text otherwise", () => {
  const offline = new ApiError("Cannot reach the API: Failed to fetch", { code: "NETWORK_ERROR" });
  assert.equal(chatErrorText(offline, "x"), "DistriMind cannot be reached. Check your connection and try again.");
  assert.equal(chatErrorText(new ApiError("Conversation not found", { status: 404 }), "x"), "Conversation not found");
  assert.equal(chatErrorText(new Error("boom"), "Sending failed."), "Sending failed.");
});

test("waiting texts for sales reps and retailers: no manager actions, no jargon", () => {
  assert.match(WAITING_FOR_MANAGER, /^Your request was sent to a manager for approval\./);
  for (const text of [WAITING_FOR_MANAGER, WAITING_NOTICE_OTHERS]) {
    assert.doesNotMatch(text, /decide it|approve|reject|execution|agent/i);
  }
});

test("failedRunText: friendly text for a failed answer, never the raw error", () => {
  assert.equal(failedRunText("LLM provider is unavailable"), ASSISTANT_BUSY);
  assert.equal(failedRunText("429 Too Many Requests from provider"), ASSISTANT_BUSY);
  assert.equal(
    failedRunText("KeyError: 'sku' in node pricing"),
    "The assistant could not answer this question. Please try again or ask it another way.",
  );
  assert.equal(failedRunText(null), failedRunText("anything else"));
});
