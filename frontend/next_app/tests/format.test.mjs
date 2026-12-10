import assert from "node:assert/strict";
import test from "node:test";

import { formatDateTime, timeAgo } from "../lib/format.js";
import { approvalStatusLabel, approvalStatusTone } from "../lib/approvalSummary.js";

test("formatDateTime: readable date in Cairo time (winter, UTC+2)", () => {
  assert.equal(formatDateTime("2026-12-07T12:05:00Z"), "7 Dec 2026, 14:05");
  // The backend may send microseconds and an explicit offset.
  assert.equal(formatDateTime("2026-12-07T12:05:09.123456+00:00"), "7 Dec 2026, 14:05");
  // No offset at all: read as UTC (never as the browser's local time).
  assert.equal(formatDateTime("2026-12-07T12:05:00"), "7 Dec 2026, 14:05");
});

test("formatDateTime: Egypt summer time (UTC+3)", () => {
  assert.equal(formatDateTime("2026-07-01T12:00:00Z"), "1 Jul 2026, 15:00");
});

test("formatDateTime: midnight and the day change in Cairo", () => {
  assert.equal(formatDateTime("2026-12-31T22:30:00Z"), "1 Jan 2027, 00:30");
});

test("formatDateTime: missing or invalid values show a dash", () => {
  assert.equal(formatDateTime(null), "\u2014");
  assert.equal(formatDateTime(""), "\u2014");
  assert.equal(formatDateTime("not a date"), "\u2014");
});

test("timeAgo: short relative texts", () => {
  const now = new Date("2026-12-07T12:00:00Z");
  assert.equal(timeAgo("2026-12-07T11:59:40Z", now), "just now");
  assert.equal(timeAgo("2026-12-07T11:59:00Z", now), "1 minute ago");
  assert.equal(timeAgo("2026-12-07T11:15:00Z", now), "45 minutes ago");
  assert.equal(timeAgo("2026-12-07T10:00:00Z", now), "2 hours ago");
  assert.equal(timeAgo("2026-12-06T12:00:00Z", now), "1 day ago");
  assert.equal(timeAgo("2026-11-27T12:00:00Z", now), "10 days ago");
});

test("timeAgo: future (clock skew), missing and invalid", () => {
  const now = new Date("2026-12-07T12:00:00Z");
  assert.equal(timeAgo("2026-12-07T12:00:30Z", now), "just now");
  assert.equal(timeAgo(null, now), "");
  assert.equal(timeAgo("nope", now), "");
});

test("approval status: label and pill tone", () => {
  assert.equal(approvalStatusLabel("pending"), "Waiting");
  assert.equal(approvalStatusTone("pending"), "waiting");
  assert.equal(approvalStatusLabel("APPROVED"), "Approved");
  assert.equal(approvalStatusTone("approved"), "done");
  assert.equal(approvalStatusLabel("rejected"), "Rejected");
  assert.equal(approvalStatusTone("rejected"), "failed");
  assert.equal(approvalStatusLabel("expired"), "Expired");
  assert.equal(approvalStatusTone("expired"), "busy");
  assert.equal(approvalStatusLabel("on_hold"), "On hold");
  assert.equal(approvalStatusTone("on_hold"), "busy");
  assert.equal(approvalStatusLabel(null), "\u2014");
});
