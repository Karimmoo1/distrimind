import assert from "node:assert/strict";
import test from "node:test";

import {
  conversationToReopen,
  forgetConversation,
  readRememberedConversation,
  rememberConversation,
} from "../lib/lastConversation.js";

function fakeStorage() {
  const data = new Map();
  return {
    data,
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

const brokenStorage = {
  getItem() {
    throw new Error("SecurityError: storage is disabled");
  },
  setItem() {
    throw new Error("QuotaExceededError");
  },
  removeItem() {
    throw new Error("SecurityError: storage is disabled");
  },
};

const conversations = [{ id: "conv-1" }, { id: "conv-2" }];

test("remember, read and forget the last opened conversation", () => {
  const store = fakeStorage();
  rememberConversation("user-a", "conv-2", store);
  assert.deepEqual(readRememberedConversation(store), { userId: "user-a", conversationId: "conv-2" });
  forgetConversation(store);
  assert.equal(readRememberedConversation(store), null);
});

test("reopen only for the same user and only if it is still in the list", () => {
  const saved = { userId: "user-a", conversationId: "conv-2" };
  assert.equal(conversationToReopen(saved, "user-a", conversations), "conv-2");
  // Another user signs in: never reopen the previous user's conversation.
  assert.equal(conversationToReopen(saved, "user-b", conversations), null);
  // The conversation was deleted or is no longer listed.
  assert.equal(conversationToReopen(saved, "user-a", [{ id: "conv-1" }]), null);
  assert.equal(conversationToReopen(saved, "user-a", []), null);
  assert.equal(conversationToReopen(null, "user-a", conversations), null);
  assert.equal(conversationToReopen(saved, null, conversations), null);
});

test("storage errors never break the page", () => {
  assert.doesNotThrow(() => rememberConversation("user-a", "conv-1", brokenStorage));
  assert.equal(readRememberedConversation(brokenStorage), null);
  assert.doesNotThrow(() => forgetConversation(brokenStorage));
  // No storage at all (server-side render).
  assert.doesNotThrow(() => rememberConversation("user-a", "conv-1", null));
  assert.equal(readRememberedConversation(null), null);
});

test("bad stored values are ignored", () => {
  const store = fakeStorage();
  for (const raw of ["not json", "42", "null", '{"userId":"user-a"}', '{"conversationId":"conv-1"}']) {
    store.setItem("distribmin_last_conversation", raw);
    assert.equal(readRememberedConversation(store), null, raw);
  }
});

test("nothing is saved without a user or a conversation", () => {
  const store = fakeStorage();
  rememberConversation(null, "conv-1", store);
  rememberConversation("user-a", null, store);
  assert.equal(store.data.size, 0);
});
