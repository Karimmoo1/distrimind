# Architecture Decisions (Step 1 of the Blueprint)

All decisions below implement gaps left unspecified by `PROJECT_MAP.md`; the blueprint's
architecture, stack and flows are unchanged.

| # | Decision | Rationale |
|---|----------|-----------|
| ADR-01 | `uv`/pip-compatible `requirements.txt` plus `pyproject.toml` for tool config; no Poetry. | Keeps Docker images simple and works on Python 3.11+. |
| ADR-02 | SQLAlchemy generic `Uuid` and `JSON` (with PostgreSQL `JSONB` variant) types. | Domain tests can run on in-memory SQLite; production uses PostgreSQL. |
| ADR-03 | One Alembic initial revision owns all application tables. Checkpoint tables are created by a second Alembic revision calling `PostgresSaver.setup()` — never duplicated as application models. | Blueprint: alembic for all migrations; no duplicated LangGraph checkpoint data. |
| ADR-04 | All API responses use `{data, meta}`; failures use `{error: {code, message, details, request_id}}`. | Consistent API contracts for both frontends. |
| ADR-05 | Access tokens are stateless JWT; refresh tokens are opaque random strings stored hashed in `refresh_tokens` with rotation and reuse detection. | Token revocation and rotation without exposing secrets in the database. |
| ADR-06 | Authorization is a dependency plus repository-level scoping: every query takes an explicit `Principal` and filters by owner/assignment. | Blueprint: never trust frontend roles; validate resource ownership. |
| ADR-07 | Deterministic business math lives in pure service functions (forecasting, inventory, routing, pricing). Agents only translate intent, call services and explain results. | Blueprint: do not force business operations through LLMs. |
| ADR-08 | Embeddings use local FastEmbed `intfloat/multilingual-e5-small` (English + Arabic). Provider/model configured independently from the LLM. | No paid embedding API; multilingual support; Provider independence. |
| ADR-09 | Groq via `langchain-groq`; OpenAI via `langchain-openai`; Ollama and vLLM via the OpenAI-compatible endpoint with configurable `base_url`. | One interface for all configured providers. |
| ADR-10 | LangGraph `StateGraph` with an `AsyncPostgresSaver` checkpointer; HITL via `interrupt()` + `Command(resume=...)`. `thread_id` = conversation id. | Blueprint: persistent checkpoints, resumable approvals. |
| ADR-11 | Approval requests are application records linked by `thread_id`/`execution_id`, while workflow state lives only in LangGraph checkpoints. | No duplicated checkpoint state; approvals remain queryable/auditable. |
| ADR-12 | Idempotency keys on approval resolution and business execution; a unique constraint prevents double dispatch. | Blueprint: protection against duplicate execution. |
| ADR-13 | Celery for long jobs; short jobs run inside FastAPI. Chat streaming is SSE from the API process which advances the graph. | Blueprint: hybrid execution; SSE protocol. |
| ADR-14 | Langfuse is wired through callbacks when keys are present; otherwise tracing is disabled without fake data. Prometheus middleware and custom collectors are always local. | Blueprint: no pretending integrations work without credentials. |
| ADR-15 | Synthetic generator uses deterministic seeds (`SYNTHETIC_SEED`) and creates dated history relative to a fixed anchor date for reproducible demo data. | Blueprint: reproducible random seeds and seasonal patterns. |
| ADR-16 | Integration tests are marked `integration` and skipped with an explicit reason when external services are absent; unit/security/agent tests always run with mocked providers. | Blueprint: never claim unexecuted tests pass. |
