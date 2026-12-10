# System Architecture

Modular monolith. FastAPI is the only entry point for both frontends.

```mermaid
flowchart TB
  subgraph Clients
    ST[Streamlit]
    NX[Next.js]
  end
  subgraph Backend[FastAPI backend]
    API[API v1 / RBAC / SSE]
    APP[Application services / use cases]
    ORCH[LangGraph orchestrator]
    AG[Specialized agents]
    BIZ[Deterministic business services]
    REPO[SQLAlchemy repositories]
    OBS[Observability: logs, metrics, traces]
  end
  subgraph Workers
    CW[Celery worker + beat]
  end
  subgraph Data
    PG[(PostgreSQL)]
    QD[(Qdrant)]
    RD[(Redis)]
  end
  LF[Langfuse Cloud]
  PR[Prometheus] --> GR[Grafana]

  ST --> API
  NX --> API
  API --> APP
  APP --> ORCH
  APP --> REPO
  ORCH --> AG
  AG --> BIZ
  AG --> QD
  REPO --> PG
  ORCH --> PG
  APP --> CW
  CW --> RD
  CW --> REPO
  CW --> AG
  API --> OBS
  OBS --> LF
  OBS --> PR
```

## Layers

| Layer | Package | Responsibility |
|---|---|---|
| API | `app/api/v1` | HTTP contracts, validation, auth dependencies, SSE |
| Auth and authorization | `app/auth`, `app/core/security.py` | JWT, refresh rotation, RBAC policies |
| Application / use case | `app/services`, `app/chat/service.py`, `app/approvals/service.py` | Transaction orchestration |
| Agent orchestration | `app/agents/orchestrator` | Routing, shared state, retries, HITL |
| Specialized agents | `app/agents/{forecasting,inventory,routing,pricing,retailer}` | Intent → tool/service calls → structured results |
| Business logic | `app/business` | Deterministic calculations and rules |
| Data access | `app/repositories`, `app/*/repository.py` | Scoped queries and unit of work |
| Infrastructure | `app/core`, `app/db`, `app/services/llm`, `app/services/rag` | Config, DB, LLM providers, vector store |
| Workers | `app/workers` | Celery tasks and beat schedule |
| Observability | `app/observability` | JSON logs, correlation IDs, metrics, tracing |

## Request flow (chat message)

1. Frontend POSTs to `/api/v1/chat/conversations/{id}/messages` with a bearer token.
2. API validates token → `Principal(user_id, role, retailer_id)` and conversation ownership.
3. Message is persisted; an `agent_execution` row is created.
4. Orchestrator receives `{principal, message, conversation_id, mode}`; never receives raw DB sessions from HTTP.
5. Graph routes to one or more agents. Deterministic agents call business services.
6. If a business-changing action is proposed, graph interrupts; an approval request is persisted and an SSE `approval_required` event is emitted.
7. Manager approves via `/approvals/{id}/approve`; API verifies role, then resumes graph with `Command(resume=...)`.
8. Final answer is persisted as an assistant message and streamed as SSE completion events.

See `docs/architecture/langgraph-workflow.md` and `docs/architecture/agent-interaction.md`.
