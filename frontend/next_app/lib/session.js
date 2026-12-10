"use client";

import { forgetConversation } from "./lastConversation";

const TOKEN_KEY = "distribmin_access_token";
const USER_KEY = "distribmin_user";

export function saveSession(tokens, user) {
  localStorage.setItem(TOKEN_KEY, tokens.access_token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function readToken() {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function readUser() {
  if (typeof window === "undefined") return null;
  try {
    const value = localStorage.getItem(USER_KEY);
    return value ? JSON.parse(value) : null;
  } catch {
    return null;
  }
}

export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  forgetConversation(); // the next user must not reopen this user's conversation
}

/** Forget the expired session and go to the login page, which explains why. */
export function expireSession(router) {
  clearSession();
  router.replace("/login?expired=1");
}

export function userRole() {
  return readUser()?.role || null;
}
