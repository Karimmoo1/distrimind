import assert from "node:assert/strict";
import test from "node:test";

import { boldSegments, roleLabel } from "../lib/messageText.js";

test("roleLabel: friendly names for chat roles", () => {
  assert.equal(roleLabel("user"), "You");
  assert.equal(roleLabel("assistant"), "Assistant");
  assert.equal(roleLabel("USER"), "You");
  assert.equal(roleLabel("system"), "System");
  assert.equal(roleLabel(""), "");
  assert.equal(roleLabel(undefined), "");
});

test("boldSegments: plain text is one normal segment", () => {
  assert.deepEqual(boldSegments("Hello"), [{ text: "Hello", bold: false }]);
});

test("boldSegments: **text** becomes a bold segment", () => {
  assert.deepEqual(boldSegments("Price: **3.47 per kg** today"), [
    { text: "Price: ", bold: false },
    { text: "3.47 per kg", bold: true },
    { text: " today", bold: false },
  ]);
});

test("boldSegments: several bold parts, also at the start and end", () => {
  assert.deepEqual(boldSegments("**BAK-002** and **BAK-001**"), [
    { text: "BAK-002", bold: true },
    { text: " and ", bold: false },
    { text: "BAK-001", bold: true },
  ]);
});

test("boldSegments: an unclosed ** stays as plain text", () => {
  assert.deepEqual(boldSegments("2 ** 3 is not bold"), [
    { text: "2 ** 3 is not bold", bold: false },
  ]);
  assert.deepEqual(boldSegments("**a** then **b"), [
    { text: "a", bold: true },
    { text: " then **b", bold: false },
  ]);
});

test("boldSegments: empty **** is kept as text, not an empty bold", () => {
  assert.deepEqual(boldSegments("a **** b"), [{ text: "a **** b", bold: false }]);
});

test("boldSegments: HTML stays text (React escapes it; nothing is parsed)", () => {
  assert.deepEqual(boldSegments("**<b>x</b>** <script>"), [
    { text: "<b>x</b>", bold: true },
    { text: " <script>", bold: false },
  ]);
});

test("boldSegments: Arabic text and empty input", () => {
  assert.deepEqual(boldSegments("\u0627\u0644\u0633\u0639\u0631 **3.47**"), [
    { text: "\u0627\u0644\u0633\u0639\u0631 ", bold: false },
    { text: "3.47", bold: true },
  ]);
  assert.deepEqual(boldSegments(""), []);
  assert.deepEqual(boldSegments(null), []);
});

import { messageBlocks } from "../lib/messageText.js";

test("messageBlocks: bullets, numbered list and paragraph", () => {
  const out = messageBlocks("Prices:\n- **BAK-001**: 3.47\n- BAK-002: 5.10\n\n1. First\n2. Second");
  assert.deepEqual(out, [
    { type: "p", text: "Prices:" },
    { type: "ul", items: ["**BAK-001**: 3.47", "BAK-002: 5.10"] },
    { type: "ol", items: ["First", "Second"] },
  ]);
});

test("messageBlocks: blank lines between items keep one list", () => {
  assert.deepEqual(messageBlocks("1. A\n\n2. B\n\n3. C"), [
    { type: "ol", items: ["A", "B", "C"] },
  ]);
  // a blank line followed by normal text still ends the list
  assert.deepEqual(messageBlocks("1. A\n\nSome text"), [
    { type: "ol", items: ["A"] },
    { type: "p", text: "Some text" },
  ]);
});

test("messageBlocks: markdown table", () => {
  const out = messageBlocks("| Product | Price |\n|---|---|\n| BAK-001 | 3.47 |\n| BAK-002 | 5.10 |");
  assert.deepEqual(out, [
    { type: "table", header: ["Product", "Price"], rows: [["BAK-001", "3.47"], ["BAK-002", "5.10"]] },
  ]);
});

test("messageBlocks: heading, empty input, html stays plain text", () => {
  assert.deepEqual(messageBlocks(""), []);
  assert.deepEqual(messageBlocks("## Title\n<b>x</b>"), [
    { type: "h", text: "Title" },
    { type: "p", text: "<b>x</b>" },
  ]);
});
