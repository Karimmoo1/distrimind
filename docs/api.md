# API overview

The authoritative schema is generated at `/docs` (OpenAPI) when the backend runs.
This page groups endpoints and states the shared contract; it is not a duplicate
implementation.

## Envelope

- Success: `{ "data": ..., "meta": { "request_id", "timestamp" } }`
- Error: `{ "error": { "code", "message", "details", "request_id" } }`

All protected endpoints require `Authorization: Bearer <access_token>`.

## Groups

### Health and metrics

- `GET /api/v1/health/live` — process liveness
- `GET /api/v1/health/ready` — PostgreSQL and Redis readiness
- `GET /metrics` — Prometheus exposition

### Authentication and users (manager only unless noted)

- `POST /auth/signup` (public, retailer only)
- `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`
- `POST /auth/forgot-password`, `POST /auth/reset-password`
- `POST /auth/invitations`, `GET /auth/invitations`
- `GET /users`, `POST /users/assignments`, `POST /users/{id}/deactivate`

### Business reads

`GET /business/categories`, `/business/products`, `/business/products/{id}`,
`/business/retailers`, `/business/orders`, `/business/sales`,
`/business/inventory`, `/business/warehouses`, `/business/vehicles`,
`/business/deliveries`, `/business/products/{id}/pricing-history`.

Retailers only receive their own orders/sales; managers see all data; sales
representatives see assigned retailers. Inventory, warehouses, vehicles,
deliveries, and pricing history are analyst-only.

### Chat, execution and approvals

- `POST /chat/conversations`, `GET /chat/conversations`, `GET /chat/conversations/{id}`,
  `PATCH`, `DELETE`
- `GET /chat/conversations/{id}/messages`
- `POST /chat/conversations/{id}/messages` — returns message + queued execution
- `POST /chat/conversations/{id}/stream` — SSE; `?snapshot=true` replays durable events
- `POST /chat/executions/{id}/run` — dispatches orchestration inline (eager) or via Celery
- `GET /chat/executions/{id}` — status, result, durable events
- `GET /approvals`, `GET /approvals/{id}`, `POST /approvals/{id}/approve`,
  `POST /approvals/{id}/reject` — manager only

Approve/reject bodies contain only `reason`; the decision is determined by the path.
A decision resumes the persisted LangGraph checkpoint. Approved reorder, price,
and dispatch actions are applied exactly once and audited.

### Agents

- `POST /agents/retailer/ask` — hybrid Qdrant retrieval + scoped SQL, with citations
- `POST /agents/forecasting/ask`, `/agents/inventory/ask`, `/agents/routing/ask`,
  `/agents/pricing/ask` — deterministic services wrapped in the same agent contract

Request body: `{ "question": "...", "metadata": { ... } }`. Response `data` contains
`agent`, `answer`, `citations`, `data`, and `metadata`.
