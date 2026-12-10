export function valueOrDash(value) {
  return value === undefined || value === null || value === "" ? "—" : String(value);
}

export function rowsOf(data) {
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.items)) return data.items;
  return [];
}

// The business runs in Egypt: show every time in Cairo time (with summer time).
const TIME_ZONE = "Africa/Cairo";

const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  timeZone: TIME_ZONE,
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

// "2026-12-07T12:05:00" with no Z or offset: treat it as UTC.
const NO_OFFSET = /T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

function toDate(value) {
  if (value === null || value === undefined || value === "") return null;
  const text = String(value);
  const date = new Date(NO_OFFSET.test(text) ? `${text}Z` : text);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "7 Dec 2026, 14:05" in Cairo time, or a dash when missing or invalid. */
export function formatDateTime(value) {
  const date = toDate(value);
  if (!date) return "—";
  // Built from parts so the result does not depend on the ICU punctuation.
  const part = Object.fromEntries(DATE_TIME.formatToParts(date).map((p) => [p.type, p.value]));
  return `${part.day} ${part.month} ${part.year}, ${part.hour}:${part.minute}`;
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MONTH_YEAR = (timeZone) =>
  new Intl.DateTimeFormat("en-GB", { timeZone, day: "numeric", month: "short", year: "numeric" });
const CAIRO_DAY = DAY_MONTH_YEAR(TIME_ZONE);
const PLAIN_DAY = DAY_MONTH_YEAR("UTC");

/** "8 Nov 2026" in Cairo time; a plain date ("2026-11-08") keeps its own day. */
export function formatDate(value) {
  const date = toDate(value);
  if (!date) return "\u2014";
  const format = DATE_ONLY.test(String(value)) ? PLAIN_DAY : CAIRO_DAY;
  const part = Object.fromEntries(format.formatToParts(date).map((p) => [p.type, p.value]));
  return `${part.day} ${part.month} ${part.year}`;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** "just now", "5 minutes ago", "2 hours ago", "3 days ago"; "" when unknown. */
export function timeAgo(value, now = new Date()) {
  const date = toDate(value);
  if (!date) return "";
  const minutes = Math.floor((now.getTime() - date.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${plural(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${plural(hours, "hour")} ago`;
  return `${plural(Math.floor(hours / 24), "day")} ago`;
}
