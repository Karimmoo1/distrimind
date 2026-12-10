"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError, isSessionExpired } from "@/lib/api";
import {
  approvalStatusLabel,
  approvalStatusTone,
  decisionHint,
  expiresIn,
  summarizeApproval,
} from "@/lib/approvalSummary";
import { formatDateTime, rowsOf, timeAgo } from "@/lib/format";
import { canOpen } from "@/lib/roles";
import { expireSession, readToken, readUser } from "@/lib/session";

const FILTERS = [
  ["", "All requests"],
  ["pending", "Waiting"],
  ["approved", "Approved"],
  ["rejected", "Rejected"],
  ["expired", "Expired"],
];

/** Empty-state text for each filter: say what is empty and what comes next. */
function emptyText(status) {
  if (status === "pending") return "Nothing is waiting for your approval.";
  if (status) return `No ${approvalStatusLabel(status).toLowerCase()} requests.`;
  return "No approval requests yet. Changes proposed in Chat appear here for review.";
}

function StatusPill({ status }) {
  return <span className={`status ${approvalStatusTone(status)}`}>{approvalStatusLabel(status)}</span>;
}

export default function ApprovalsPage() {
  const router = useRouter();
  const [token, setToken] = useState(null);
  const [approvals, setApprovals] = useState([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState(null);
  const [reason, setReason] = useState("");
  const [deciding, setDeciding] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState(null); // { tone, text } after a decision
  const panel = useRef(null);

  const load = useCallback(async (currentToken, currentStatus) => {
    setLoading(true);
    try {
      const data = await api.approvals(currentToken, currentStatus || null);
      setApprovals(rowsOf(data));
    } finally {
      setLoading(false);
    }
  }, []);

  /** Expired session: go to the login page. Otherwise show a readable error. */
  const fail = useCallback(
    (err, fallback) => {
      if (isSessionExpired(err)) {
        expireSession(router);
        return;
      }
      setError(err instanceof ApiError ? err.message : fallback);
    },
    [router],
  );

  useEffect(() => {
    const current = readToken();
    const user = readUser();
    if (!current) {
      router.replace("/login");
      return;
    }
    if (!canOpen(user, "/approvals")) {
      router.replace("/chat");
      return;
    }
    setToken(current);
    load(current, "").catch((err) => fail(err, "Could not load approval requests. Please try again."));
  }, [router, load, fail]);

  // Bring the review panel into view when a request is opened.
  useEffect(() => {
    if (selected) panel.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  function changeFilter(value) {
    setStatus(value);
    setError("");
    if (token) load(token, value).catch((err) => fail(err, "Could not load approval requests. Please try again."));
  }

  function open(item) {
    setSelected(item);
    setReason("");
    setError("");
    setNote(null);
  }

  async function decide(approved) {
    if (!token || !selected || deciding) return;
    if (!approved && !reason.trim()) {
      setError("Please write a reason before rejecting.");
      return;
    }
    setDeciding(true);
    setError("");
    try {
      await api.decideApproval(
        token,
        selected.id,
        approved ? "approve" : "reject",
        reason.trim() || null,
      );
      const label = summarizeApproval(selected).label;
      setNote(
        approved
          ? { tone: "success", text: `${label} approved. The result appears in the conversation that asked for it.` }
          : { tone: "notice", text: `${label} rejected. The change will not be applied.` },
      );
      setSelected(null);
      setReason("");
      await load(token, status);
    } catch (err) {
      fail(err, "The decision could not be sent. Please try again.");
    } finally {
      setDeciding(false);
    }
  }

  const summary = selected ? summarizeApproval(selected) : null;
  const isPending = selected?.status === "pending";
  const expiry = isPending ? expiresIn(selected.expires_at) : "";

  return (
    <main className="shell">
      <div className="page-head">
        <div>
          <h1>Approvals</h1>
          <p className="muted">Review the changes DistriMind proposes before they are applied.</p>
        </div>
        <label className="inline-field">
          Show
          <select value={status} onChange={(e) => changeFilter(e.target.value)}>
            {FILTERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
      </div>
      <section className="card">
        {error && !selected && <div className="error">{error}</div>}
        {note && <div className={note.tone}>{note.text}</div>}

        {loading ? (
          <p className="notice">Loading approval requests…</p>
        ) : approvals.length === 0 ? (
          !error && <p className="notice">{emptyText(status)}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Type</th><th>Summary</th><th>Status</th><th>Created</th><th><span className="sr-only">Action</span></th></tr>
              </thead>
              <tbody>
                {approvals.map((item) => {
                  const rowSummary = summarizeApproval(item);
                  return (
                    <tr key={item.id} className={selected?.id === item.id ? "selected" : ""}>
                      <td className="cell-strong">{rowSummary.label}</td>
                      <td className="cell-summary" title={rowSummary.lines.join("\n")}>{rowSummary.headline}</td>
                      <td><StatusPill status={item.status} /></td>
                      <td className="amount">
                        {formatDateTime(item.created_at)}
                        <span className="cell-sub">{timeAgo(item.created_at)}</span>
                      </td>
                      <td className="cell-action">
                        <button
                          type="button"
                          className={item.status === "pending" ? "small" : "small ghost"}
                          onClick={() => open(item)}
                        >
                          {item.status === "pending" ? "Review" : "View"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selected && summary && (
        <section className="card" ref={panel} aria-label="Approval request">
          <div className="panel-head">
            <h2>{summary.label} request</h2>
            <StatusPill status={selected.status} />
          </div>
          <p className="muted">
            Created {formatDateTime(selected.created_at)} ({timeAgo(selected.created_at)})
            {expiry && `, ${expiry}`}
          </p>
          <ul className="approval-lines">
            {summary.lines.map((line, index) => <li key={index}>{line}</li>)}
          </ul>
          {selected.payload && (
            <details className="details">
              <summary>All request data</summary>
              <pre>{JSON.stringify(selected.payload, null, 2)}</pre>
            </details>
          )}

          {isPending ? (
            <>
              <label>
                Reason (required to reject)
                <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} disabled={deciding} />
              </label>
              {error && <div className="error">{error}</div>}
              <p className="field-hint">{decisionHint()}</p>
              <div className="form-actions">
                <button type="button" className="primary" disabled={deciding} onClick={() => decide(true)}>Approve</button>
                <button type="button" className="danger" disabled={deciding} onClick={() => decide(false)}>Reject</button>
                <button type="button" className="ghost" disabled={deciding} onClick={() => setSelected(null)}>Close</button>
                {deciding && <span className="muted">Sending your decision…</span>}
              </div>
            </>
          ) : (
            <div className="form-actions">
              <span className="muted">This request is {approvalStatusLabel(selected.status).toLowerCase()}; no decision is needed.</span>
              <button type="button" className="ghost" onClick={() => setSelected(null)}>Close</button>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
