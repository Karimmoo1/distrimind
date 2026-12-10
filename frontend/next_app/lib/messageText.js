/**
 * Display helpers for chat messages. Pure functions, tested with Node.
 *
 * boldSegments() supports only **bold**. It never builds HTML: it returns
 * plain text pieces, and React escapes each piece when it renders it, so
 * "<script>" in a message is shown as text.
 */

const ROLE_LABELS = { user: "You", assistant: "Assistant" };

export function roleLabel(role) {
  if (!role) return "";
  const key = String(role).toLowerCase();
  if (ROLE_LABELS[key]) return ROLE_LABELS[key];
  return key.charAt(0).toUpperCase() + key.slice(1);
}

const PLANNING_EXAMPLES = [
  "Which products are low on stock?",
  "Plan delivery routes for today's orders.",
  "Which products violate the minimum margin?",
  "Forecast demand for next week.",
];

const RETAILER_EXAMPLES = [
  "How can I avoid the small-order fee?",
  "Show my recent orders",
  "What do I buy most often?",
  "What is the price of BAK-002?",
];

/** Example questions for the empty chat, by role ("MANAGER" or "manager"). */
export function examplePrompts(role) {
  const key = typeof role === "string" ? role.trim().toLowerCase() : "";
  if (key === "manager" || key === "sales_rep") return [...PLANNING_EXAMPLES];
  if (key === "retailer") return [...RETAILER_EXAMPLES];
  return [];
}

// **text**: text must start and end with a non-space ("2 ** 3 ** 4" is not bold).
const BOLD = /\*\*(\S(?:[\s\S]*?\S)?)\*\*/g;

/** Splits text into [{ text, bold }] pieces. Unclosed or empty ** stay as text. */
export function boldSegments(text) {
  if (!text) return [];
  const source = String(text);
  const segments = [];
  let last = 0;
  for (const match of source.matchAll(BOLD)) {
    if (match.index > last) segments.push({ text: source.slice(last, match.index), bold: false });
    segments.push({ text: match[1], bold: true });
    last = match.index + match[0].length;
  }
  if (last < source.length) segments.push({ text: source.slice(last), bold: false });
  return segments;
}

/**
 * messageBlocks(): turns assistant markdown-like text into display blocks.
 * Supports: paragraphs, "-", "*", "•" bullets, "1." numbered lists, "#" headings,
 * and "| a | b |" tables. Returns plain data only (never HTML), so React escapes it.
 *   { type: "p", text } | { type: "h", text }
 *   { type: "ul" | "ol", items: [text] }
 *   { type: "table", header: [text], rows: [[text]] }
 */
const BULLET = /^\s*(?:[-*•])\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;
const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

export function messageBlocks(text) {
  if (!text) return [];
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }

    if (TABLE_ROW.test(line) && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
      const header = splitRow(line);
      const rows = [];
      i += 2;
      while (i < lines.length && TABLE_ROW.test(lines[i])) { rows.push(splitRow(lines[i])); i += 1; }
      blocks.push({ type: "table", header, rows });
      continue;
    }
    const heading = line.match(HEADING);
    if (heading) { blocks.push({ type: "h", text: heading[1].trim() }); i += 1; continue; }

    const kind = BULLET.test(line) ? "ul" : NUMBERED.test(line) ? "ol" : null;
    if (kind) {
      const rx = kind === "ul" ? BULLET : NUMBERED;
      const items = [];
      while (i < lines.length) {
        const m = lines[i].match(rx);
        if (m) { items.push(m[1].trim()); i += 1; continue; }
        // an indented line continues the previous item
        if (items.length && /^\s{2,}\S/.test(lines[i]) && !BULLET.test(lines[i]) && !NUMBERED.test(lines[i])) {
          items[items.length - 1] += " " + lines[i].trim(); i += 1; continue;
        }
        // blank lines between items: keep the same list if the next text line is another item
        if (!lines[i].trim()) {
          let next = i + 1;
          while (next < lines.length && !lines[next].trim()) next += 1;
          if (next < lines.length && rx.test(lines[next])) { i = next; continue; }
        }
        break;
      }
      blocks.push({ type: kind, items });
      continue;
    }

    const para = [];
    while (
      i < lines.length && lines[i].trim() && !BULLET.test(lines[i]) && !NUMBERED.test(lines[i]) &&
      !HEADING.test(lines[i]) && !(TABLE_ROW.test(lines[i]) && TABLE_SEP.test(lines[i + 1] || ""))
    ) { para.push(lines[i].trim()); i += 1; }
    blocks.push({ type: "p", text: para.join("\n") });
  }
  return blocks;
}
