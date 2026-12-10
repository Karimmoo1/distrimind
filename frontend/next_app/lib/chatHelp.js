/**
 * Plain-language helpers for the chat page. Pure functions, tested with Node.
 */
import { ApiError } from "./api.js";

const TITLE_MAX = 60;

/** A conversation title from the first words of the first message. */
export function conversationTitle(text) {
  const words = String(text ?? "").replace(/\s+/g, " ").trim();
  if (!words) return "New conversation";
  if (words.length <= TITLE_MAX) return words;
  const cut = words.slice(0, TITLE_MAX - 1);
  const space = cut.lastIndexOf(" ");
  return `${(space > 20 ? cut.slice(0, space) : cut).trimEnd()}\u2026`;
}

// [slug, plain name, roles]. Roles mirror AGENT_ROLES in backend/app/orchestration/graph.py.
const ASSISTANTS = [
  ["forecasting", "Demand forecast", ["manager", "sales_rep", "retailer"]],
  ["inventory", "Stock and reorders", ["manager", "sales_rep"]],
  ["routing", "Delivery routes", ["manager", "sales_rep"]],
  ["pricing", "Prices and margins", ["manager", "sales_rep"]],
  ["retailer", "Orders and shop help", ["manager", "sales_rep", "retailer"]],
];

/** [slug, label] pairs the role may pick in "Choose an assistant". */
export function assistantsFor(role) {
  const key = typeof role === "string" ? role.trim().toLowerCase() : "";
  return ASSISTANTS.filter(([, , roles]) => roles.includes(key)).map(([slug, label]) => [slug, label]);
}

export const ASSISTANT_BUSY = "The assistant is busy right now. Try again in a few seconds.";
const OFFLINE = "DistriMind cannot be reached. Check your connection and try again.";
const COULD_NOT_ANSWER = "The assistant could not answer this question. Please try again or ask it another way.";

// Messages from an overloaded or unreachable language model provider.
const BUSY_TEXT = /llm provider|provider is unavailable|rate limit|too many requests|\b429\b|\b503\b|overloaded/i;

/** Text for an error thrown while sending; known failures get plain words. */
export function chatErrorText(error, fallback) {
  if (error instanceof ApiError) {
    if (error.status === 429 || error.status === 503) return ASSISTANT_BUSY;
    if (error.code === "RATE_LIMITED" || error.code === "DEPENDENCY_UNAVAILABLE") return ASSISTANT_BUSY;
    if (error.code === "NETWORK_ERROR") return OFFLINE;
    if (BUSY_TEXT.test(error.message)) return ASSISTANT_BUSY;
    if (error.message) return error.message;
  }
  return fallback;
}

/** Text for an answer that ended as "failed" (from the execution's error_message). */
export function failedRunText(errorMessage) {
  return BUSY_TEXT.test(String(errorMessage ?? "")) ? ASSISTANT_BUSY : COULD_NOT_ANSWER;
}
