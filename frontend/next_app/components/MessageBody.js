import { boldSegments, messageBlocks } from "@/lib/messageText";

// Inline text with **bold**. React escapes every piece, so no HTML is ever injected.
function Inline({ text }) {
  return boldSegments(text).map((part, i) =>
    part.bold ? <strong key={i}>{part.text}</strong> : part.text,
  );
}

/** Shows an assistant answer as paragraphs, lists and tables instead of raw markdown. */
export default function MessageBody({ content }) {
  const blocks = messageBlocks(content);
  return (
    <div className="rich" dir="auto">
      {blocks.map((b, i) => {
        if (b.type === "h") return <h4 key={i}><Inline text={b.text} /></h4>;
        if (b.type === "ul") return <ul key={i}>{b.items.map((t, j) => <li key={j}><Inline text={t} /></li>)}</ul>;
        if (b.type === "ol") return <ol key={i}>{b.items.map((t, j) => <li key={j}><Inline text={t} /></li>)}</ol>;
        if (b.type === "table")
          return (
            <div className="rich-table" key={i}>
              <table>
                <thead><tr>{b.header.map((c, j) => <th key={j}><Inline text={c} /></th>)}</tr></thead>
                <tbody>
                  {b.rows.map((r, j) => (
                    <tr key={j}>{r.map((c, k) => <td key={k}><Inline text={c} /></td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        return <p key={i}><Inline text={b.text} /></p>;
      })}
    </div>
  );
}
