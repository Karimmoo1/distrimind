"use client";

/** "Show all 20" under a long table, "Show fewer" once it is open. Hidden when nothing is hidden. */
export default function MoreToggle({ hidden, total, expanded, onToggle }) {
  if (hidden === 0) return null;
  return (
    <button type="button" className="link table-toggle" aria-expanded={expanded} onClick={onToggle}>
      {expanded ? "Show fewer" : `Show all ${total}`}
    </button>
  );
}
