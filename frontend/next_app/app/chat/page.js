"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import ApprovalCard from "@/components/ApprovalCard";
import { SESSION_EXPIRED_MESSAGE, api, isSessionExpired } from "@/lib/api";
import {
  WAITING_NOTICE,
  WAITING_NOTICE_OTHERS,
  approvalIdFromFrame,
  decisionMessage,
  isActiveExecutionConflict,
  lookupPendingApproval,
  pendingApprovalForConversation,
} from "@/lib/approvalFlow";
import { assistantsFor, chatErrorText, conversationTitle, failedRunText } from "@/lib/chatHelp";
import { formatDateTime, rowsOf } from "@/lib/format";
import {
  conversationToReopen,
  readRememberedConversation,
  rememberConversation,
} from "@/lib/lastConversation";
import MessageBody from "@/components/MessageBody";
import { examplePrompts, roleLabel } from "@/lib/messageText";
import { normalizeRole } from "@/lib/roles";
import { expireSession, readToken, readUser } from "@/lib/session";
import { pollExecution, streamAndRunExecution } from "@/lib/sse";
import { statusFromFrame, statusLabel, statusTone } from "@/lib/status";

// The chat stops waiting at these statuses (awaiting_approval: paused for a manager).
const TERMINAL = new Set(["completed", "failed", "cancelled", "awaiting_approval"]);
// After a decision, wait for one of these (awaiting_approval is not finished).
const FINISHED = new Set(["completed", "failed", "cancelled"]);
const DECISION_POLL_MS = 1000;
const DECISION_TIMEOUT_MS = 30000;
// After those 30 s, keep checking quietly and update the chat when it finishes.
const WATCH_POLL_MS = 2000;
const WATCH_TIMEOUT_MS = 180000;

function currentUserIsManager() {
  return normalizeRole(readUser()?.role) === "manager";
}

export default function ChatPage() {
  const router = useRouter();
  const [token, setToken] = useState(null);
  const [isManager, setIsManager] = useState(false);
  const [role, setRole] = useState(null); // only for the example questions
  const questionBox = useRef(null);
  const [debug, setDebug] = useState(false);
  const [conversations, setConversations] = useState([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [events, setEvents] = useState([]);
  const [title, setTitle] = useState("");
  const [mode, setMode] = useState("automatic");
  const [agent, setAgent] = useState("forecasting");
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  // { executionId, approval, loading, error, notFound } while the conversation waits for a manager.
  const [pending, setPending] = useState(null);
  const [blocked, setBlocked] = useState(false);
  const [decisionNote, setDecisionNote] = useState(null);
  // The conversation on screen, so late answers for another one are ignored.
  const activeConversation = useRef(null);
  // Stops the background check after a decision when the user leaves the conversation.
  const watcher = useRef(null);
  const messagesBox = useRef(null);

  // Keep the newest message (for example the final answer) in view.
  useEffect(() => {
    const box = messagesBox.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [messages]);

  // Stop the background check when the page closes.
  useEffect(() => () => watcher.current?.abort(), []);

  /** Readable text for an error, or null when it needs no message. */
  const describeError = useCallback(
    (err, fallback) => {
      if (isSessionExpired(err)) {
        setError(SESSION_EXPIRED_MESSAGE);
        expireSession(router);
        return null;
      }
      return chatErrorText(err, fallback);
    },
    [router],
  );

  const guard = useCallback(() => {
    const current = readToken();
    if (!current) {
      router.replace("/login");
      return null;
    }
    return current;
  }, [router]);

  const refreshConversations = useCallback(async (currentToken) => {
    const data = await api.conversations(currentToken);
    const items = data.items || [];
    setConversations(items);
    return items;
  }, []);

  const refreshMessages = useCallback(async (currentToken, id) => {
    const data = await api.messages(currentToken, id);
    const list = Array.isArray(data) ? data : data.items || [];
    if (activeConversation.current === id) setMessages(list);
    return list;
  }, []);

  /** Show the waiting card; managers also get the approval request itself. */
  const showPending = useCallback(
    async (currentToken, conversation, executionId, approvalId) => {
      setStatus("awaiting_approval");
      if (!currentUserIsManager()) {
        setPending({ executionId, approval: null, loading: false, error: "", notFound: false });
        return;
      }
      setPending({ executionId, approval: null, loading: true, error: "", notFound: false });
      let approval = null;
      let problem = "";
      let notFound = false;
      try {
        approval = approvalId
          ? await api.approval(currentToken, approvalId)
          : await lookupPendingApproval(
              async () => rowsOf(await api.approvals(currentToken, "pending")),
              executionId,
              { isCancelled: () => activeConversation.current !== conversation },
            );
        if (activeConversation.current !== conversation) return;
        if (!approval) {
          notFound = true;
        } else if (approval.status !== "pending") {
          problem = `This approval request is already ${approval.status}.`;
          approval = null;
        }
      } catch (err) {
        problem = describeError(err, "Could not load the approval request.");
        if (problem === null) return;
      }
      if (activeConversation.current !== conversation) return;
      setPending({ executionId, approval, loading: false, error: problem, notFound });
    },
    [describeError],
  );

  /**
   * After opening a conversation (or a reload): is it waiting for approval?
   * The messages cannot tell (the backend saves the user's message without an
   * execution_id), so managers ask the pending approvals list (manager-only)
   * and confirm that the execution still waits. Other roles cannot check this.
   */
  const checkConversation = useCallback(async (currentToken, conversation) => {
    if (!currentUserIsManager()) {
      setPending(null);
      return;
    }
    const approval = pendingApprovalForConversation(
      rowsOf(await api.approvals(currentToken, "pending")),
      conversation,
    );
    if (activeConversation.current !== conversation) return;
    if (!approval) {
      setPending(null);
      return;
    }
    const execution = await api.execution(currentToken, approval.execution_id);
    if (activeConversation.current !== conversation) return;
    if (execution.status !== "awaiting_approval") {
      setPending(null);
      return;
    }
    setStatus("awaiting_approval");
    setPending({
      executionId: String(approval.execution_id),
      approval,
      loading: false,
      error: "",
      notFound: false,
    });
  }, []);

  useEffect(() => {
    const current = guard();
    if (!current) return;
    setToken(current);
    setIsManager(currentUserIsManager());
    setRole(normalizeRole(readUser()?.role));
    const params = new URLSearchParams(window.location.search);
    setDebug(params.get("debug") === "1");
    // "/chat?ask=..." (example links on My orders): fill the box only, never send.
    const ask = params.get("ask");
    if (ask) {
      setQuestion(ask.slice(0, 500));
      params.delete("ask");
      const rest = params.toString();
      window.history.replaceState(null, "", `/chat${rest ? `?${rest}` : ""}`);
    }
    refreshConversations(current)
      .then((items) => {
        // After F5: reopen the last conversation of this same user, if still listed
        // and if the user has not already clicked one.
        const id = conversationToReopen(readRememberedConversation(), readUser()?.id, items);
        if (id && activeConversation.current === null) openConversation(id, current);
      })
      .catch((err) => {
        const text = describeError(err, "Could not load your conversations.");
        if (text) setError(text);
      })
      .finally(() => setHistoryLoaded(true));
    // openConversation is a plain function; this effect only runs on page load.
  }, [guard, refreshConversations, describeError]);

  function resetConversationState(id) {
    watcher.current?.abort();
    watcher.current = null;
    activeConversation.current = id;
    setConversationId(id);
    setError("");
    setEvents([]);
    setStatus(null);
    setPending(null);
    setBlocked(false);
    setDecisionNote(null);
  }

  async function openConversation(id, currentToken = token) {
    if (!currentToken) return;
    resetConversationState(id);
    rememberConversation(readUser()?.id, id);
    try {
      await refreshMessages(currentToken, id);
      if (activeConversation.current !== id) return;
      await checkConversation(currentToken, id);
    } catch (err) {
      const text = describeError(err, "Could not load this conversation.");
      if (text && activeConversation.current === id) setError(text);
    }
  }

  /** Creates a conversation with the chosen mode and opens it; its id, or null on error. */
  async function startConversation(titleText) {
    try {
      const created = await api.createConversation(token, {
        title: titleText,
        mode,
        agent_slug: mode === "direct" ? agent : null,
      });
      resetConversationState(created.id);
      rememberConversation(readUser()?.id, created.id);
      setMessages([]);
      setTitle("");
      await refreshConversations(token);
      await refreshMessages(token, created.id);
      return created.id;
    } catch (err) {
      const text = describeError(err, "Could not start a new conversation. Please try again.");
      if (text) setError(text);
      return null;
    }
  }

  async function createConversation(event) {
    event.preventDefault();
    if (!token) return;
    await startConversation(title.trim() || "New conversation");
  }

  async function send(event) {
    event.preventDefault();
    if (!token || !question.trim() || busy || pending) return;
    setBusy(true);
    // No conversation open: start one, titled from the first words of the message.
    let conversation = conversationId;
    if (!conversation) {
      conversation = await startConversation(title.trim() || conversationTitle(question));
      if (!conversation) {
        setBusy(false);
        return;
      }
    }
    let finalStatus = null;
    let approvalId = null;
    setError("");
    setEvents([]);
    setStatus(null);
    setBlocked(false);
    setDecisionNote(null);
    try {
      const executionId = await streamAndRunExecution(
        token,
        conversation,
        { content: question, mode, agent_slug: mode === "direct" ? agent : null },
        (frame) => {
          setEvents((current) => [...current, { name: frame.event, data: frame.data }]);
          finalStatus = statusFromFrame(frame, finalStatus);
          approvalId = approvalIdFromFrame(frame) ?? approvalId;
          setStatus((current) => statusFromFrame(frame, current));
          if (TERMINAL.has(statusFromFrame(frame, null))) setBusy(false);
        },
      );
      setQuestion("");
      await refreshMessages(token, conversation);
      if (finalStatus === "failed" && executionId && activeConversation.current === conversation) {
        // Say why in plain words (the raw error_message is never shown).
        const detail = await api.execution(token, executionId).catch(() => null);
        if (activeConversation.current === conversation) setError(failedRunText(detail?.error_message));
      }
      if (
        finalStatus === "awaiting_approval" &&
        executionId &&
        activeConversation.current === conversation
      ) {
        await showPending(token, conversation, executionId, approvalId);
      }
    } catch (err) {
      if (isActiveExecutionConflict(err)) {
        // The backend refused to start: an earlier execution is still active.
        setBlocked(true);
        setStatus(null);
        try {
          await refreshMessages(token, conversation);
          await checkConversation(token, conversation);
        } catch (inner) {
          const text = describeError(inner, "Could not reload this conversation.");
          if (text) setError(text);
        }
      } else {
        const text = describeError(err, "Sending the message failed. Please try again.");
        if (text) setError(text);
      }
    } finally {
      setBusy(false);
    }
  }

  /** Called by the card; never throws (the card shows pending.error). */
  async function decide(decision, reason) {
    const conversation = conversationId;
    const current = pending;
    if (!token || !current?.approval) return;
    setPending((value) => value && { ...value, error: "" });
    setDecisionNote(null);

    let response;
    try {
      response = await api.decideApproval(token, current.approval.id, decision, reason);
    } catch (err) {
      const text = describeError(err, "Could not send the decision. Please try again.");
      if (text) setPending((value) => value && { ...value, error: text });
      return;
    }

    let result;
    const immediate = response?.execution;
    if (immediate && FINISHED.has(immediate.status)) {
      result = { status: immediate.status, detail: immediate, timedOut: false };
    } else {
      try {
        result = await pollExecution(
          (id) => api.execution(token, id),
          current.executionId,
          {
            until: FINISHED,
            intervalMs: DECISION_POLL_MS,
            timeoutMs: DECISION_TIMEOUT_MS,
            onPoll: (detail) => {
              if (activeConversation.current === conversation) setStatus(detail.status);
            },
          },
        );
      } catch (err) {
        if (describeError(err, "") === null) return;
        result = { status: null, detail: null, timedOut: true };
      }
    }
    if (activeConversation.current !== conversation) return;

    setPending(null);
    setBlocked(false);
    setStatus(result.status);
    setDecisionNote(
      decisionMessage(decision, {
        status: result.status,
        timedOut: result.timedOut,
        errorMessage: result.detail?.error_message,
      }),
    );
    await refreshAfterDecision(conversation);
    if (result.timedOut) watchUntilFinished(conversation, current.executionId, decision);
  }

  /** Reload the messages and the History list; the same conversation stays selected. */
  async function refreshAfterDecision(conversation) {
    if (!token || activeConversation.current !== conversation) return;
    try {
      await Promise.all([refreshMessages(token, conversation), refreshConversations(token)]);
    } catch (err) {
      const text = describeError(err, "Could not reload the messages.");
      if (text) setError(text);
    }
  }

  /**
   * The 30 s wait ran out: keep checking every 2 s for up to 3 more minutes.
   * When the execution finishes, update the status, the note and the messages.
   * Opening another conversation (or leaving the page) stops it.
   */
  async function watchUntilFinished(conversation, executionId, decision) {
    watcher.current?.abort();
    const controller = new AbortController();
    watcher.current = controller;
    let result;
    try {
      result = await pollExecution((id) => api.execution(token, id), executionId, {
        until: FINISHED,
        intervalMs: WATCH_POLL_MS,
        timeoutMs: WATCH_TIMEOUT_MS,
        signal: controller.signal,
      });
    } catch (err) {
      describeError(err, ""); // a 401 still sends the user to the login page
      return;
    } finally {
      if (watcher.current === controller) watcher.current = null;
    }
    if (result.timedOut || result.stopped || activeConversation.current !== conversation) return;
    setStatus(result.status);
    setDecisionNote(
      decisionMessage(decision, {
        status: result.status,
        timedOut: false,
        errorMessage: result.detail?.error_message,
      }),
    );
    await refreshAfterDecision(conversation);
  }

  /** A chip only fills the question box; the user still presses Send. */
  function fillExample(text) {
    setQuestion(text);
    questionBox.current?.focus();
  }

  const examples = examplePrompts(role);
  const assistants = assistantsFor(role);

  const noteClass =
    decisionNote?.tone === "error" ? "error" : decisionNote?.tone === "warning" ? "warning" : "notice";

  return (
    <main className="shell">
      <div className="page-head">
        <div>
          <h1>Chat</h1>
          <p className="muted">Ask a question in your own words.</p>
        </div>
      </div>
      <section className="card">
        <form onSubmit={createConversation}>
          <div className="row">
            <input
              aria-label="Conversation title (optional)"
              placeholder="Title (optional)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
            <select aria-label="Assistant" aria-describedby="mode-hint" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="automatic">Automatic</option>
              <option value="direct">Choose an assistant</option>
            </select>
            {mode === "direct" && (
              <select aria-label="Which assistant" value={agent} onChange={(e) => setAgent(e.target.value)}>
                {assistants.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            )}
            <button type="submit">New conversation</button>
          </div>
          <p id="mode-hint" className="field-hint">
            {mode === "direct"
              ? "Your questions go straight to the assistant you choose."
              : "Automatic picks the right assistant for your question."}
          </p>
        </form>
      </section>
      <div className="two-col">
        <section className="card">
          <h2>History</h2>
          <div className="list">
            {conversations.map((item) => (
              <button
                key={item.id}
                className={conversationId === item.id ? "active" : ""}
                aria-current={conversationId === item.id ? "true" : undefined}
                onClick={() => openConversation(item.id)}
              >
                <span className="conv-title">{item.title}</span>
                <span className="conv-date">{formatDateTime(item.updated_at || item.created_at)}</span>
              </button>
            ))}
            {!historyLoaded && (
              <div className="skeleton" role="status" aria-label="Loading your conversations"><span /><span /><span /></div>
            )}
            {historyLoaded && conversations.length === 0 && (
              <p className="notice">No conversations yet. Your first question starts one.</p>
            )}
          </div>
        </section>
        <section className="card">
          <h2>Messages</h2>
          <div className="messages" ref={messagesBox}>
            {messages.map((item) => {
              const isUser = String(item.role).toLowerCase() === "user";
              return (
                <div key={item.id} className={isUser ? "message user" : "message"}>
                  <span className="message-role">{roleLabel(item.role)}</span>
                  {/* dir="auto": Arabic answers read right to left. */}
                  {isUser ? (
                    <p dir="auto">{item.content}</p>
                  ) : (
                    <MessageBody content={item.content} />
                  )}
                </div>
              );
            })}
            {messages.length === 0 && !busy && (
              <div className="chat-empty">
                <h3>Ask DistriMind</h3>
                <p className="muted">
                  {conversationId
                    ? "Pick an example or type your own question below."
                    : "Type a question below or pick an example. A new conversation starts when you send it."}
                </p>
                {examples.length > 0 && (
                  <div className="chips">
                    {examples.map((text) => (
                      <button key={text} type="button" className="chip" onClick={() => fillExample(text)}>
                        {text}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
          {pending && (
            <ApprovalCard
              key={pending.executionId}
              isManager={isManager}
              approval={pending.approval}
              loading={pending.loading}
              error={pending.error}
              notFound={pending.notFound}
              onDecide={decide}
            />
          )}
          {decisionNote && <div className={noteClass}>{decisionNote.text}</div>}
          {status && (
            <p className={`status ${statusTone(status)}`}>Status: {statusLabel(status)}</p>
          )}
          {isManager && (pending || blocked) && <div className="warning">{WAITING_NOTICE}</div>}
          {!isManager && blocked && !pending && <div className="warning">{WAITING_NOTICE_OTHERS}</div>}
          {error && <div className="error" role="alert">{error}</div>}
          <form onSubmit={send}>
            {/* With no conversation open, Send starts one first. */}
            <textarea
              ref={questionBox}
              placeholder="Ask a question..."
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              rows={3}
              disabled={busy || Boolean(pending)}
            />
            <button className="primary" disabled={busy || Boolean(pending) || !question.trim()} type="submit">
              {busy ? "Running..." : "Send"}
            </button>
          </form>
        </section>
      </div>
      {debug && events.length > 0 && (
        <section className="card">
          <h2>Execution events</h2>
          <div className="list">
            {events.map((item, index) => (
              <div key={`${item.name}-${index}`}><strong>{item.name}</strong> {JSON.stringify(item.data)}</div>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
