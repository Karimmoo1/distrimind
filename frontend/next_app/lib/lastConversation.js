/**
 * Remembers the last opened chat conversation so it can reopen after F5.
 * Stored with the user's id: it is only reopened for the same user, and only if
 * that conversation is still in their list. Sign-out forgets it.
 * Every storage call is wrapped: private mode or a full quota must never break the page.
 */

const KEY = "distribmin_last_conversation";

function browserStorage() {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function rememberConversation(userId, conversationId, store = browserStorage()) {
  if (!store || !userId || !conversationId) return;
  try {
    store.setItem(KEY, JSON.stringify({ userId: String(userId), conversationId: String(conversationId) }));
  } catch {
    // Not saved: the page simply will not reopen it after F5.
  }
}

export function readRememberedConversation(store = browserStorage()) {
  try {
    const raw = store?.getItem(KEY);
    if (!raw) return null;
    const value = JSON.parse(raw);
    if (!value || typeof value !== "object" || !value.userId || !value.conversationId) return null;
    return { userId: String(value.userId), conversationId: String(value.conversationId) };
  } catch {
    return null;
  }
}

export function forgetConversation(store = browserStorage()) {
  try {
    store?.removeItem(KEY);
  } catch {
    // Nothing to do: the user check in conversationToReopen still protects other users.
  }
}

/** The conversation id to reopen, or null. */
export function conversationToReopen(saved, userId, conversations) {
  if (!saved || !userId || String(saved.userId) !== String(userId)) return null;
  if (!Array.isArray(conversations)) return null;
  const id = String(saved.conversationId);
  return conversations.some((item) => String(item?.id) === id) ? id : null;
}
