# LangGraph Workflow

```mermaid
stateDiagram-v2
  [*] --> validate_request
  validate_request --> route
  route --> forecasting : demand / forecast
  route --> inventory : stock / reorder
  route --> routing : delivery / route
  route --> pricing : price / margin
  route --> retailer : products / policies / orders
  forecasting --> inventory : combined request
  forecasting --> synthesize
  inventory --> synthesize
  routing --> synthesize
  pricing --> synthesize
  retailer --> synthesize
  synthesize --> approve : action requires approval
  synthesize --> finalize : informational answer
  approve --> finalize : manager approves (Command.resume)
  approve --> rejected : manager rejects
  rejected --> finalize
  finalize --> [*]
```

## State

`AgentState` (TypedDict) holds: `conversation_id`, `thread_id`, `principal`, `user_message`,
`mode`, `selected_agent`, `intent`, `agent_results`, `proposed_actions`, `approval`,
`final_answer`, `errors`, `trace_id`.

Checkpointing uses `AsyncPostgresSaver` with `thread_id = conversation_id`. Conversation
history (messages) is stored in application tables and is conceptually separate from
workflow checkpoints.

## HITL details

1. `approval_node` persists an `approval_requests` row with `thread_id`, `execution_id`,
   proposed payload hash and `status=PENDING`.
2. `interrupt(ApprovalPayload)` pauses the graph. The API returns `approval_required`.
3. Approval endpoint re-checks `Principal.role == MANAGER`, request expiry and idempotency.
4. Graph resumes with `Command(resume={"decision": "APPROVED"|"REJECTED", "reason": ..., "approver_id": ...})`.
5. `execute_node` runs the business-changing service exactly once (unique idempotency key).
6. `finalize_node` writes result/audit records; audit log is append-only.

Failure policy: node exceptions are converted to structured `AgentError` events, retried once
for transient LLM errors, then surfaced as SSE `error` events. Checkpoints survive worker restarts.
