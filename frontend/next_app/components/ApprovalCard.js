"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { REASON_MAX_CHARS, WAITING_FOR_MANAGER, validateDecision } from "@/lib/approvalFlow";
import { decisionHint, expiresIn, summarizeApproval } from "@/lib/approvalSummary";

/**
 * Approval card shown in the chat while an execution is awaiting_approval.
 * Managers can approve or reject; everyone else only sees that it is waiting.
 * `onDecide(decision, reason)` must not throw: the page shows its own errors
 * through `error`.
 */
export default function ApprovalCard({ isManager, approval, loading, error, notFound, onDecide }) {
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  // A ref changes at once, so a fast double click cannot send two requests
  // before React re-renders the disabled buttons.
  const inFlight = useRef(false);

  if (!isManager) {
    return (
      <div className="approval-card">
        <p className="approval-waiting">{WAITING_FOR_MANAGER}</p>
      </div>
    );
  }

  async function decide(decision) {
    if (inFlight.current || !approval) return;
    const problem = validateDecision(decision, reason);
    setFormError(problem || "");
    if (problem) return;
    inFlight.current = true;
    setSubmitting(true);
    try {
      await onDecide(decision, reason.trim() || null);
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  const summary = approval ? summarizeApproval(approval) : null;
  const expiry = approval ? expiresIn(approval.expires_at) : "";

  return (
    <div className="approval-card">
      <div className="approval-head">
        <strong>{summary ? summary.label : "Approval needed"}</strong>
        <span className="status waiting">Waiting for approval</span>
        {expiry && <span className="muted">{expiry}</span>}
      </div>
      {loading && <p className="muted">Loading the approval request...</p>}
      {notFound && !loading && (
        <p className="approval-missing">
          The approval request could not be loaded here.{" "}
          <Link href="/approvals">Open the Approvals page</Link> to decide it.
        </p>
      )}
      {summary && (
        <>
          <ul className="approval-lines">
            {summary.lines.map((line, index) => (
              <li key={index}>{line}</li>
            ))}
          </ul>
          {summary.details && (
            <details>
              <summary>Details</summary>
              <pre>{JSON.stringify(summary.details, null, 2)}</pre>
            </details>
          )}
          <label>
            Reason (required to reject)
            <textarea
              rows={2}
              maxLength={REASON_MAX_CHARS}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              disabled={submitting}
            />
          </label>
          {(formError || error) && <div className="error">{formError || error}</div>}
          <p className="field-hint">{decisionHint()}</p>
          <div className="row">
            <button className="primary" type="button" disabled={submitting} onClick={() => decide("approve")}>
              Approve
            </button>
            <button className="danger" type="button" disabled={submitting} onClick={() => decide("reject")}>
              Reject
            </button>
          </div>
          {submitting && <p className="muted">Sending your decision and waiting for the result...</p>}
        </>
      )}
      {!summary && !loading && error && <div className="error">{error}</div>}
    </div>
  );
}
