# Project: Multi-Agent Retail & Distribution Management Platform

## 1. Your Role

Act as a Senior AI Architect, Backend Engineer, Agentic AI Engineer, DevOps Engineer, and Software Architect.

Your responsibility is to design and implement a complete, production-oriented Multi-Agent AI Business Operations Platform.

This is not a simple chatbot project. It is a complete application with:
- A multi-agent system using LangChain and LangGraph.
- A FastAPI backend.
- Authentication and role-based authorization.
- PostgreSQL and Qdrant.
- Background task processing.
- Human-in-the-Loop workflows.
- LLM and infrastructure observability.
- Two frontend applications.
- Docker-based deployment.

Build a maintainable, modular, secure, and extensible application following software engineering best practices.

Do not implement everything as one large Python file or put all business logic inside LangGraph nodes.

---

## 2. Business Overview

The application is a Retail and Distribution Management Platform powered by multiple specialized AI agents.

The system helps managers, sales representatives, and retailers interact with business data through natural-language conversations.

It supports:
- Demand forecasting.
- Inventory management.
- Delivery route optimization.
- Product pricing optimization.
- Retailer analytics and information retrieval.
- Multi-agent collaboration.
- Business recommendations.
- Approval-based business operations.

The application uses synthetic business data initially. It must not depend on external ERP or CRM systems.

## 3. User Roles and Permissions

Implement Role-Based Access Control (RBAC) with three roles.

### Manager
- Access all business analytics.
- Interact with all specialized agents.
- View forecasting results.
- Manage inventory.
- Review pricing recommendations.
- Optimize delivery routes.
- Access all retailer information.
- Approve or reject business operations.
- Manage sales representatives and retailer assignments.
- View audit logs.

### Sales Representative
- Access assigned retailers only.
- View assigned retailer information.
- Access permitted order and sales information.
- Request recommendations.
- Interact with permitted agents.
- View assigned delivery and sales information.

### Retailer
- Access their own profile.
- View their own orders.
- View purchase history.
- Browse available products.
- Ask questions about products and policies.
- Interact with the Retailer Agent.

Security requirements:
- Never trust frontend role information.
- Enforce authorization in the backend.
- Validate resource ownership.
- Prevent cross-user and cross-role data access.
- Never expose sensitive business data through agent tools.

## 4. Technology Stack

Use the following technologies.

### Backend
- Python
- FastAPI
- Pydantic
- SQLAlchemy 2.x
- Alembic
- PostgreSQL
- JWT authentication
- Argon2 password hashing

### Agentic AI
- LangChain
- LangGraph
- Groq API as the initial LLM provider
- Provider-independent model integration
- Structured outputs and tool calling
- LangGraph checkpointing

### Databases
- PostgreSQL: Primary transactional database.
- Qdrant: Vector database for RAG and semantic retrieval.
- Redis: Caching and task broker.

Do not introduce FAISS unless a specific technical requirement justifies it.

### Background Processing
- Celery
- Redis

### Observability
- Langfuse Cloud: LLM and agent observability.
- Prometheus: Metrics collection.
- Grafana: Monitoring dashboards and alerting.
- Python structured logging.
- OpenTelemetry where appropriate.

### Frontend
- Streamlit: Initial Python dashboard and chat interface.
- React / Next.js: Independent web frontend.
- Both frontends must communicate with the same FastAPI backend.

### Deployment
- Docker
- Docker Compose
- Persistent volumes
- Health checks
- Environment-based configuration

Do not introduce Kubernetes into the initial implementation.

---

## 5. Overall System Architecture

Design the application using a Modular Monolith architecture.

Maintain clear separation between:

1. API Layer
2. Authentication and Authorization
3. Application / Use Case Layer
4. Agent Orchestration Layer
5. Specialized Agent Layer
6. Business Logic Layer
7. Data Access Layer
8. Infrastructure Layer
9. Background Worker Layer
10. Observability Layer
11. Frontend Applications

The FastAPI backend should be the central entry point for both frontends.

The LangGraph orchestrator should be responsible for agent coordination, workflow execution, routing, and human approval.

Do not tightly couple FastAPI endpoints to individual agent implementations.

Define clear interfaces between the API, application services, agents, and business services.

---

## 6. Multi-Agent Architecture

Build five specialized agents.

### 6.1 Forecasting Agent

Responsibilities:
- Analyze historical sales data.
- Forecast future product demand.
- Identify seasonal trends.
- Generate demand predictions.
- Provide forecasting explanations.

Technology:
- Python
- XGBoost
- Pandas
- Scikit-learn where appropriate
- PostgreSQL

This agent should primarily use deterministic forecasting logic rather than relying on an LLM to calculate predictions.

### 6.2 Inventory Agent

Responsibilities:
- Monitor inventory levels.
- Identify low-stock products.
- Calculate reorder quantities.
- Analyze inventory turnover.
- Recommend replenishment.
- Coordinate with the Forecasting Agent.

Implement inventory calculations using Python business logic and configurable business rules.

### 6.3 Routing Agent

Responsibilities:
- Optimize delivery routes.
- Analyze delivery locations.
- Minimize total delivery distance or cost.
- Consider vehicle capacity and delivery constraints.
- Generate optimized delivery plans.

Technology:
- Python
- Google OR-Tools

Use synthetic geographic and delivery data. Do not require paid mapping APIs for the initial implementation.

### 6.4 Pricing Agent

Responsibilities:
- Analyze product prices.
- Calculate profit margins.
- Analyze pricing rules.
- Generate pricing recommendations.
- Evaluate proposed price changes.

Implement calculations using deterministic Python business logic.

### 6.5 Retailer Agent

Responsibilities:
- Answer retailer questions.
- Retrieve product information.
- Retrieve company policies and documentation.
- Analyze retailer purchase history.
- Retrieve order information.
- Perform authorized business analytics.

Implement a hybrid RAG and SQL architecture.

Use:
- Qdrant for semantic retrieval.
- PostgreSQL for structured business queries.
- LangChain for tool integration.
- Appropriate authorization checks before every retrieval operation.

Never allow arbitrary unrestricted SQL execution.

---

## 7. LangGraph Orchestration

Build a central LangGraph orchestrator.

Responsibilities:
- Understand user intent.
- Identify the appropriate agent.
- Route requests to specialized agents.
- Coordinate multiple agents.
- Maintain shared workflow state.
- Handle tool execution.
- Apply business rules.
- Handle errors and retries.
- Manage human approvals.
- Generate final responses.

Support two interaction modes.

### Automatic Mode
The orchestrator automatically identifies which agent or agents should handle the request.

Example:

"Analyze next month's demand and recommend inventory replenishment."

Workflow:
1. Orchestrator identifies the required agents.
2. Forecasting Agent predicts demand.
3. Inventory Agent calculates reorder quantities.
4. Orchestrator evaluates the results.
5. Approval is requested if a business-changing operation is proposed.
6. The workflow resumes after approval.
7. The user receives the final response.

### Direct Agent Mode
Users can explicitly select:
- Forecasting Agent.
- Inventory Agent.
- Routing Agent.
- Pricing Agent.
- Retailer Agent.

Direct agent access must still respect user permissions.

### Agent Implementation Strategy

Use a hybrid implementation:
- LangGraph subgraphs or specialized agent workflows for complex multi-step reasoning.
- Python services and deterministic tools for forecasting, inventory calculations, route optimization, and pricing calculations.

Do not force every business operation through an LLM.

Use structured input and output schemas between agents.

---

## 8. Human-in-the-Loop (HITL)

Implement approval workflows using LangGraph interrupts and persistent checkpoints.

Business-changing operations must not execute without the required approval.

Examples:
- Purchase/reorder execution.
- Product price changes.
- Delivery route execution or dispatch.
- Other operations configured as approval-required.

Workflow:
1. Agent proposes an action.
2. Business rules validate the proposal.
3. LangGraph pauses the workflow.
4. The approval request is persisted.
5. Manager receives the pending approval.
6. Manager approves or rejects.
7. Backend verifies the manager's authorization.
8. LangGraph resumes from its checkpoint.
9. Approved operations execute.
10. The final result is persisted and returned.

Requirements:
- Persistent checkpoints using PostgreSQL.
- Approval status management.
- Approval history.
- Rejection reasons.
- Workflow resumption.
- Protection against duplicate execution.
- Audit logging.
- Timeout and failure handling.

Do not rely on in-memory workflow state.

---

## 9. Authentication and Authorization

Implement complete authentication APIs.

Required endpoints:
- POST /api/v1/auth/signup
- POST /api/v1/auth/login
- POST /api/v1/auth/refresh
- POST /api/v1/auth/logout
- GET /api/v1/auth/me
- POST /api/v1/auth/forgot-password
- POST /api/v1/auth/reset-password

Authentication requirements:
- JWT access tokens.
- Refresh tokens.
- Argon2 password hashing.
- Secure token handling.
- Token expiration.
- Refresh token rotation.
- Token revocation.
- Role-based authorization.

Account creation:
- Managers are provisioned by a system administrator or seed process.
- Sales Representatives are created or invited by Managers.
- Retailers can self-register or be invited by Managers.
- Public registration must never allow Manager privileges.

---

## 10. Chat and Conversation Management

Implement a complete chat API.

Required capabilities:
- Create conversations.
- List conversations.
- Retrieve conversation history.
- Delete conversations.
- Rename conversations.
- Send messages.
- Stream responses using SSE.
- Support automatic and direct agent modes.
- Persist messages and execution metadata.
- Maintain conversation ownership.
- Support follow-up questions.

Use PostgreSQL for persistent conversation history.

Use LangGraph checkpointing for workflow state.

Keep conversation history and workflow checkpoints conceptually separate.

Implement appropriate context management and memory strategies.

### Suggested APIs

- POST /api/v1/chat/conversations
- GET /api/v1/chat/conversations
- GET /api/v1/chat/conversations/{conversation_id}
- DELETE /api/v1/chat/conversations/{conversation_id}
- POST /api/v1/chat/conversations/{conversation_id}/messages
- GET /api/v1/chat/conversations/{conversation_id}/messages
- POST /api/v1/chat/conversations/{conversation_id}/stream

Design the SSE protocol to communicate:
- Message tokens.
- Agent execution updates.
- Workflow status.
- Approval-required events.
- Completion events.
- Error events.

Ensure users only access their own conversations.

---

## 11. Approval APIs

Implement endpoints for approval management.

Suggested endpoints:

- GET /api/v1/approvals
- GET /api/v1/approvals/{approval_id}
- POST /api/v1/approvals/{approval_id}/approve
- POST /api/v1/approvals/{approval_id}/reject

Only authorized Managers can approve or reject operations.

Approval APIs must safely resume the correct LangGraph execution.

---

## 12. Database Design

Use PostgreSQL as the primary source of truth.

Design normalized database models with SQLAlchemy 2.x.

Include models for:

### Identity
- users
- roles
- user invitations
- refresh tokens
- password reset tokens

### Business
- retailers
- sales representatives
- retailer assignments
- products
- product categories
- warehouses
- inventory
- orders
- order items
- sales transactions
- deliveries
- vehicles
- pricing history

### Chat
- conversations
- messages

### Agent Execution
- agent executions
- execution events
- approval requests
- audit logs

### Other
- application configuration where appropriate.

Design appropriate:
- Primary keys.
- Foreign keys.
- Unique constraints.
- Indexes.
- Relationships.
- Timestamps.
- Status fields.

Use Alembic for all database schema migrations.

Do not rely on automatic table creation in production.

Use PostgreSQL-backed LangGraph checkpointing with an appropriate persistence schema.

Avoid duplicating LangGraph checkpoint data in custom application tables.

---

## 13. Qdrant and RAG

Use Qdrant for unstructured information.

Initial document categories:
- Product descriptions.
- Product documentation.
- Company policies.
- Retailer FAQs.
- Business documentation.

Implement:
- Document ingestion.
- Text extraction.
- Chunking.
- Embedding generation.
- Vector storage.
- Semantic retrieval.
- Metadata filtering.
- Retrieval evaluation.

Use an appropriate multilingual embedding model that supports English and Arabic.

Keep embedding provider and model configuration independent from the LLM provider.

Implement metadata filtering and user authorization where document access is restricted.

Use PostgreSQL for structured information such as orders, sales, inventory, and retailer records.

The Retailer Agent should combine SQL and vector retrieval when appropriate.

---

## 14. LLM Provider Abstraction

Groq API will be the initial inference provider.

However, the application must support switching between:
- Groq.
- OpenAI.
- Ollama.
- vLLM.
- Other compatible providers where practical.

Implement a dedicated LLM provider/configuration layer.

Requirements:
- Provider selection through environment variables.
- Model selection through environment variables.
- Centralized API key management.
- Timeouts and retries.
- Rate-limit handling.
- Structured output support.
- Tool calling support.
- Model-specific configuration.

Avoid hardcoding the Groq implementation throughout the agents.

Do not assume all providers support identical model capabilities.

---

## 15. Background Tasks and Redis

Implement a hybrid execution architecture.

### Short-running operations
Execute through FastAPI's asynchronous application flow.

### Long-running operations
Use Celery workers and Redis.

Examples:
- Large forecasting jobs.
- Large route optimization jobs.
- Long-running multi-agent workflows.
- Document ingestion.
- Batch processing.

Requirements:
- Task status tracking.
- Retry policies.
- Failure handling.
- Idempotency.
- Background execution monitoring.

Do not block FastAPI request workers with long-running business operations.

Ensure approval workflows can resume after a worker restart.

---

## 16. Observability

### Langfuse Cloud

Integrate Langfuse for:
- LLM traces.
- Agent execution traces.
- LangGraph node visibility where supported.
- Prompt tracking.
- Token usage.
- Cost tracking.
- Latency.
- Errors.
- Model evaluation.

Use the supported LangChain/LangGraph integration or instrumentation appropriate to the installed versions.

### Prometheus

Expose application metrics.

Monitor:
- API request count.
- API latency.
- Error rates.
- Active requests.
- Background task execution.
- Agent execution duration.
- Agent failure rates.
- Database connection health.
- Redis health.

### Grafana

Provide dashboards for:
- Backend API performance.
- Infrastructure health.
- Background workers.
- Agent execution metrics.
- System resource utilization.

### Logging and Tracing

Implement:
- Structured JSON logs.
- Correlation IDs.
- Request IDs.
- Error context.
- Distributed tracing where appropriate.

Never log passwords, authentication tokens, or sensitive business information.

Langfuse will be cloud-hosted. Prometheus and Grafana will run locally in Docker Compose.

---

## 17. Synthetic Data Generation

Create a dedicated data generation and seeding module.

Generate realistic datasets for:
- Products.
- Product categories.
- Retailers.
- Sales representatives.
- Retailer assignments.
- Historical sales.
- Orders.
- Inventory.
- Warehouses.
- Pricing.
- Delivery locations.
- Vehicles.

Requirements:
- Realistic relationships.
- Consistent foreign keys.
- Meaningful historical sales patterns.
- Seasonal demand patterns.
- Products with different inventory levels.
- Retailers with different purchasing behaviors.
- Reproducible random seeds.
- Separate development/demo seed commands.

Include demo users for each role with clearly documented development-only credentials.

Never include production credentials in the repository.

---

## 18. Frontend Applications

Build two independent frontend implementations.

### Streamlit

Provide:
- Login and registration screens.
- Chat interface.
- Conversation history.
- Automatic/direct agent selection.
- Agent execution status.
- Approval management.
- Manager dashboard.
- Forecasting charts.
- Inventory dashboards.
- Route visualization.
- Pricing analytics.
- Retailer views.

### React / Next.js

Provide a separate frontend using the same FastAPI backend.

Implement:
- Authentication.
- Role-aware navigation.
- Chat interface.
- SSE streaming.
- Conversation history.
- Agent selection.
- Approval screens.
- Business dashboards.
- Charts and data visualizations.

Do not duplicate business logic in either frontend.

Both frontends must consume the same API contracts.

---

## 19. Docker and Deployment

Use Docker Compose to orchestrate the application.

Expected services include:
- FastAPI backend.
- Celery worker.
- Celery scheduler if needed.
- Streamlit frontend.
- React/Next.js frontend.
- PostgreSQL.
- Qdrant.
- Redis.
- Prometheus.
- Grafana.

Langfuse Cloud is external and should not be deployed locally.

Requirements:
- Individual Dockerfiles where appropriate.
- Persistent volumes.
- Health checks.
- Restart policies.
- Internal service networking.
- Environment variables.
- `.env.example`.
- Database initialization and migrations.
- Service dependency management.
- Graceful shutdown.

Create separate development and production Docker configurations where appropriate.

Never commit `.env` files containing real credentials.

---

## 20. Project Structure

Design a clean project structure with clear boundaries.

A suggested starting structure:

project-root/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   ├── core/
│   │   ├── auth/
│   │   ├── users/
│   │   ├── chat/
│   │   ├── approvals/
│   │   ├── business/
│   │   ├── agents/
│   │   │   ├── orchestrator/
│   │   │   ├── forecasting/
│   │   │   ├── inventory/
│   │   │   ├── routing/
│   │   │   ├── pricing/
│   │   │   └── retailer/
│   │   ├── services/
│   │   ├── repositories/
│   │   ├── db/
│   │   ├── workers/
│   │   ├── observability/
│   │   └── main.py
│   ├── migrations/
│   ├── tests/
│   └── Dockerfile
│
├── frontend/
│   ├── streamlit/
│   └── web/
│
├── infrastructure/
│   ├── docker/
│   ├── prometheus/
│   └── grafana/
│
├── scripts/
│   ├── seed_database.py
│   └── generate_synthetic_data.py
│
├── docs/
│   ├── architecture/
│   ├── api/
│   ├── database/
│   └── development/
│
├── docker-compose.yml
├── docker-compose.dev.yml
├── .env.example
├── .gitignore
└── README.md

This structure is a starting point, not a restriction. Improve it when justified, while maintaining modular boundaries.

---

## 21. Testing and Quality

Implement a comprehensive testing strategy.

### Unit tests
- Business logic.
- Forecasting.
- Inventory calculations.
- Pricing rules.
- Route optimization.
- Authorization policies.

### Integration tests
- FastAPI endpoints.
- PostgreSQL repositories.
- Authentication.
- Qdrant retrieval.
- Celery task execution.
- LangGraph workflows.

### Agent tests
- Intent routing.
- Agent tool execution.
- Multi-agent coordination.
- Structured outputs.
- Error handling.
- Approval and rejection.
- Workflow resumption.

### Security tests
- Unauthorized access.
- Cross-user data access.
- Role escalation.
- Invalid tokens.
- Approval authorization.
- Tool permission boundaries.

Use pytest and appropriate test fixtures.

External LLM calls should be mocked in unit tests. Provide separate integration tests that can run against configured real providers.

Do not mark tests as passing without actually executing them.

---

## 22. Documentation

Create a comprehensive README containing:

- Project overview.
- Architecture diagram.
- Technology stack.
- Main features.
- Repository structure.
- Prerequisites.
- Environment configuration.
- Docker setup.
- Database migrations.
- Synthetic data generation.
- Running the application.
- API documentation.
- Frontend access.
- Observability setup.
- Testing instructions.
- Troubleshooting.

Also provide:
- System architecture diagrams.
- Database ER diagram.
- Agent interaction diagram.
- LangGraph workflow diagram.
- API documentation.
- Environment variable reference.

---

## 23. Engineering Standards

Follow these principles throughout the project:

1. Clean Architecture and separation of concerns.
2. SOLID principles where appropriate.
3. Dependency injection.
4. Strong typing.
5. Pydantic validation.
6. Async programming where beneficial.
7. Centralized exception handling.
8. Structured logging.
9. Secure secrets management.
10. Database transaction management.
11. Idempotent business operations.
12. Reusable services.
13. Consistent API responses.
14. Versioned APIs.
15. Comprehensive testing.

Avoid:
- Monolithic Python files.
- Duplicated business logic.
- Hardcoded credentials.
- Unrestricted SQL tools.
- Unnecessary LLM calls.
- In-memory-only persistence.
- Fake integrations.
- Placeholder implementations presented as completed features.
- Unnecessary microservices.
- Unnecessary abstraction layers.

---

## 24. Implementation Instructions

I want a full implementation rather than a sequence of isolated tutorials.

Follow this execution strategy:

### Step 1: Architecture
Before implementation:
- Analyze all requirements.
- Design the complete architecture.
- Identify service boundaries.
- Design the database schema.
- Define API contracts.
- Define agent interfaces.
- Define execution and approval workflows.
- Document important architectural decisions.

### Step 2: Complete Application Implementation
Implement the complete application and all required integrations.

You may organize implementation internally into phases, but the objective is the complete working application.

Do not stop after generating a project skeleton.

### Step 3: Integration
Ensure all components communicate correctly:
- Both frontends with FastAPI.
- FastAPI with LangGraph.
- LangGraph with specialized agents.
- Agents with PostgreSQL and Qdrant.
- FastAPI with Redis and Celery.
- Application with Langfuse.
- Application metrics with Prometheus.
- Prometheus with Grafana.

### Step 4: Validation
Run:
- Database migrations.
- Unit tests.
- Integration tests.
- API tests.
- Agent workflow tests.
- Docker Compose validation.
- Application health checks.

Fix issues discovered during validation.

### Step 5: Final Deliverables
Provide:
- Complete source code.
- Docker Compose configuration.
- Database migrations.
- Synthetic data generators.
- Environment template.
- Tests.
- Architecture documentation.
- API documentation.
- Setup instructions.

---

## 25. Important Final Requirements

- Treat this as a serious portfolio-level AI engineering project.
- Prioritize maintainability, security, correctness, and observability.
- Use real integrations with the specified technologies.
- Keep the application runnable locally using Docker Compose.
- Ensure that all three roles work correctly.
- Ensure both frontend applications use the same backend.
- Ensure approval workflows persist across restarts.
- Ensure agents cannot bypass business permissions.
- Ensure the LLM provider can be changed through configuration.
- Ensure all business-changing operations are auditable.
- Use synthetic data for the initial demonstration.
- Do not introduce Kubernetes or unnecessary external services.

If a technical detail is unspecified, make a sensible engineering decision, document it, and proceed rather than repeatedly asking for minor decisions.

If a requested integration requires credentials, provide the correct environment variables and setup instructions instead of pretending the integration is working.

**The final objective is a complete, runnable, well-structured Multi-Agent Retail & Distribution Management Platform that demonstrates strong skills in Agentic AI, Backend Engineering, Data Engineering, and AI Infrastructure.**

---

## [IMPLEMENTATION_STATUS]

Status: COMPLETE — all 10 blueprint milestones implemented and verified. Python 3.14 venv at `DistriMind/.venv`; all blueprint dependencies installed. M10 verified: the full Compose stack built and started with `--wait`; API live/ready/metrics/docs, Streamlit health, Next.js, Prometheus and Grafana all returned 200; readiness reported `{"status":"ready","database":"ok","redis":"ok"}`. Seeded PostgreSQL held 17 users, 40 products, 12 retailers, 52,560 sales and LangGraph checkpoint tables; manager inventory was 200 while retailer inventory and approval access were 403. A manager execution dispatched through `/api/v1/chat/executions/{id}/run` reached `awaiting_approval`, was approved, resumed from PostgreSQL checkpoints to `completed`, and its approval row was unchanged after `docker compose restart api worker`. The one-shot migrate service is idempotent via `--if-empty` and logged `{"seeded": false, "reason": "database already contains users"}` on rerun. Backend tests 47/47, Next.js tests 6/6, compileall clean; the Next.js chat page dispatches queued executions from the first SSE status frame and polls until a terminal state so prompts start and finish visibly; `.env` is gitignored and `.dockerignore` excludes secrets/build artifacts. M9 verified: the Next.js console uses the same FastAPI contracts as Streamlit, with localStorage sessions, role-aware navigation, SSE chat streaming with automatic dispatch and durable status polling, manager approvals, agent dashboards and retailer views; `npm test` and `npm run build` pass with no duplicated business logic. M8 verified: the Streamlit console authenticates against the same FastAPI auth contract, offers role-filtered chat/approvals/dashboards/retailer screens, polls durable execution status, and visualizes agent results without duplicating business logic. M7 verified: Celery/Redis execute long jobs off the FastAPI path with idempotent retry-aware tasks, queue routing and beat sweeping; HTTP dispatch is inline in tests/eager mode and via Celery otherwise, with task IDs persisted on executions. Prometheus metrics cover HTTP, workers, agents, LLM, DB and Redis; Langfuse/OTel hooks are credential-gated and never enabled with fake credentials. M6 verified: LangGraph StateGraph orchestrates intent detection, scoped agent execution, durable HITL interrupts via PostgreSQL checkpoints, manager-only approval APIs, exactly-once business mutations, rejection/expiry handling and final SSE/audit persistence. M4's live vendor inference remains untested because no API credentials are present. Alembic revisions 0001/0002 remain verified on SQLite and PostgreSQL (checkpoint setup runs through the official saver).

## [FILES_CREATED]

### Milestone 0 — Foundation & Architecture
- `.gitignore`, `.env.example`
- `docs/architecture/decisions.md`, `docs/architecture/system-architecture.md`, `docs/architecture/agent-interaction.md`, `docs/architecture/langgraph-workflow.md`, `docs/database/er-diagram.md`
- `backend/requirements.txt`, `backend/requirements-dev.txt`, `backend/pyproject.toml`, `backend/alembic.ini`
- `backend/app/__init__.py`, `backend/app/main.py`
- `backend/app/core/{__init__,config,logging,errors,responses,middleware}.py`
- `backend/app/db/{__init__,base,session,checkpoint}.py`
- `backend/app/api/__init__.py`, `backend/app/api/v1/{__init__,health,router}.py`
- `backend/migrations/env.py`, `backend/migrations/script.py.mako`

### Milestone 1 — Identity, Authentication, RBAC
- `backend/app/auth/{__init__,enums,models,schemas,security,repository,dependencies,service,router}.py`
- `backend/app/business/{__init__,enums,models}.py` (identity-linked tables: retailers, sales representatives, assignments)
- `backend/app/users/{__init__,schemas,repository,service,router}.py`
- `backend/app/api/v1/router.py` (registers auth + users)
- `backend/tests/{__init__,conftest}.py`, `backend/tests/security/__init__.py`, `backend/tests/security/test_auth_flows.py`

### Milestone 2 — Business domain & synthetic data
- `backend/app/business/models.py` (extended: products, categories, warehouses, inventory, orders, order items, sales, deliveries, vehicles, pricing history, app config)
- `backend/app/business/{repository,schemas,service,router}.py` (scoped read APIs shared by frontends and agents)
- `backend/app/api/v1/router.py` (registers business router)
- `backend/scripts/{__init__,generate_synthetic_data,seed_database}.py`
- `backend/tests/business/{__init__,test_generator,test_scoped_service}.py`
- `.env.example` (synthetic seed/anchor date and development-only demo password variables)

### Milestone 3 — Chat, conversations, SSE, execution & audit
- `backend/app/chat/{__init__,enums,models,schemas,events,service,router}.py` (ownership-scoped persistence, event bus, SSE protocol)
- `backend/app/approvals/{__init__,enums,models}.py` (agent executions, durable events, approval requests, audit logs)
- `backend/app/api/v1/router.py` (registers chat router)
- `backend/app/core/config.py`, `.env.example` (SSE heartbeat/timeout configuration)
- `backend/app/db/checkpoint.py` (existing helper now referenced by the checkpoint migration)
- `backend/migrations/env.py` (checkpoint-aware autogenerate filter)
- `backend/migrations/versions/27e12f5a54d0_initial_application_schema.py` (initial app tables)
- `backend/migrations/versions/c4f9a1b2d3e7_langgraph_checkpoint_tables.py` (official `PostgresSaver.setup()`; skipped on SQLite)
- `backend/tests/chat/{__init__,test_chat_api,test_execution_events}.py`, `backend/tests/conftest.py` (registers chat/approval models)
- `backend/pyproject.toml` (explicit pytest-asyncio fixture loop scope)

### Milestone 4 — LLM abstraction, Qdrant RAG & Retailer Agent
- `backend/app/llm/{__init__,provider,factory}.py` (normalized messages/tool calls, explicit capability registry, bounded retry/rate-limit handling, Groq/OpenAI/Ollama/vLLM factory)
- `backend/app/rag/{__init__,documents,chunking,embeddings,vector_store,dependencies}.py` (document extraction, overlap chunking, FastEmbed embeddings, mandatory Qdrant visibility filters, cached clients)
- `backend/app/agents/{__init__,base}.py` (shared `AgentRequest` / `AgentResult` / `BaseAgent` contract)
- `backend/app/agents/retailer/{__init__,agent,tools,router}.py` (hybrid RAG + scoped SQL tools, grounded answers with citations)
- `backend/app/api/v1/router.py` (registers `/api/v1/agents/retailer/ask`)
- `backend/app/core/config.py`, `.env.example` (LLM capability overrides; embeddings and RAG settings)
- `backend/requirements.txt` (FastEmbed version floor; embedded-model alias documented in implementation)
- `backend/scripts/seed_knowledge_base.py` (curated public/internal knowledge ingestion CLI)
- `backend/tests/llm/{__init__,test_provider}.py`, `backend/tests/rag/{__init__,test_vector_store}.py`, `backend/tests/agents/{__init__,test_retailer_agent,test_retailer_api}.py`

### Milestone 5 — Deterministic Forecasting / Inventory / Routing / Pricing agents
- `backend/app/agents/forecasting/{__init__,schemas,service,agent}.py` (XGBoost demand model, seasonal baseline fallback, explicit method/MAE/interval metadata)
- `backend/app/agents/inventory/{__init__,schemas,service,agent}.py` (forecast-driven reorder points, safety stock, lead-time and costed replenishment proposals)
- `backend/app/agents/routing/{__init__,schemas,service,agent}.py` (OR-Tools CVRP with capacity constraints, haversine distances, greedy deterministic fallback, scoped stops)
- `backend/app/agents/pricing/{__init__,schemas,service,agent}.py` (configured margin/discount rules, min-price floor, proposal viability checks, revenue projection)
- `backend/app/agents/router.py` and `backend/app/api/v1/router.py` (direct-mode `/api/v1/agents/{slug}/ask` for the four deterministic agents)
- `backend/app/business/{repository,service}.py` (scoped `order_items_for_orders` used by route demand calculation)
- `backend/app/core/config.py`, `.env.example` (forecast history/max-products, inventory lead time, pricing review limit, route solver time)
- `backend/tests/agents/{test_forecasting_agent,test_inventory_agent,test_routing_agent,test_pricing_agent,test_deterministic_api}.py`

### Milestone 6 — LangGraph orchestrator, HITL checkpoints & approvals
- `backend/app/orchestration/{__init__,state,agents,dependencies,graph,actions,service}.py` (serializable state, injectable agent factory, deterministic intent routing, interrupt-based approval node, exactly-once action executor and execution lifecycle)
- `backend/app/approvals/{schemas,service,router}.py` (approval payload hashing/expiry, manager-only decision APIs, audited state transitions, idempotent decisions)
- `backend/app/approvals/{enums,models}.py` (approval payload hash, execution result/timestamp and mixed-operation support)
- `backend/app/chat/{enums,models,schemas,service,router}.py` (assistant message linkage to executions, new audit actions, permission snapshot email and explicit run trigger)
- `backend/app/api/v1/router.py` (registers approval APIs alongside chat and agent routes)
- `backend/migrations/versions/27e12f5a54d0_initial_application_schema.py` (approval idempotency columns/index and message execution linkage, including SQLite-compatible circular FK handling)
- `backend/tests/orchestration/{__init__,test_hitl_orchestrator}.py`

### Milestone 7 — Celery workers, Redis & observability
- `backend/app/workers/{__init__,celery_app,dispatch,tasks}.py` (Redis broker/backend, queue routes, beat sweep, retry-aware idempotent tasks and inline/Celery dispatch abstraction)
- `backend/app/observability/{__init__,metrics,tracing,langfuse}.py` (Prometheus instruments, credential-gated Langfuse tracing and OTLP HTTP tracing)
- `backend/app/api/v1/health.py`, `backend/app/main.py` (DB/Redis readiness and tracing/Langfuse lifespan wiring)
- `backend/app/orchestration/graph.py`, `backend/app/llm/provider.py` (agent/LLM duration, failure and token-usage instrumentation)
- `backend/app/approvals/models.py`, `backend/app/chat/schemas.py`, `backend/app/chat/router.py`, `backend/app/approvals/router.py` (persisted Celery task IDs and dispatcher-based run/resume)
- `backend/migrations/versions/27e12f5a54d0_initial_application_schema.py` (`celery_task_id` column)
- `backend/tests/conftest.py` (eager Celery mode for inline tests), `backend/tests/workers/{__init__,test_workers}.py`
- `deployments/monitoring/prometheus.yml`, `deployments/monitoring/grafana/provisioning/datasources/prometheus.yml`, `deployments/monitoring/grafana/provisioning/dashboards/dashboards.yml`, `deployments/monitoring/grafana/dashboards/distribmin.json`

### Milestone 8 — Streamlit manager console
- `frontend/__init__.py`, `frontend/streamlit_app/{__init__,config,api,session,components,app}.py` (env-driven configuration, shared FastAPI client, session helpers, presentation components and entry point)
- `frontend/streamlit_app/screens/{__init__,auth,chat,approvals,dashboards,retailer}.py` (login/registration, conversation + execution polling, manager approvals, analytics charts and retailer views)
- `.env.example` (Streamlit API/poll configuration)
- `backend/tests/frontend/{__init__,test_streamlit.py}` (client envelope/error handling, bearer token reuse, config overrides and `AppTest` auth-gate smoke)

### Milestone 9 — React / Next.js frontend
- `frontend/next_app/{package.json,package-lock.json,next.config.mjs,jsconfig.json}` (ESM Next.js 15 + React 19 project, env-based API URL, no UI framework dependency)
- `frontend/next_app/lib/{api,sse,session,format}.js` (shared FastAPI client with `{data,meta}` enforcement, SSE frame parser, localStorage session helpers and table formatting)
- `frontend/next_app/components/Nav.js`, `frontend/next_app/app/{layout,page,error,globals.css}.js` (role-aware navigation and plain-CSS shell; `globals.css` is a stylesheet)
- `frontend/next_app/app/{login,chat,approvals,dashboards,retailer}/page.js` (auth, SSE chat with execution events, manager approvals, agent analytics and retailer views)
- `frontend/next_app/tests/{api,sse}.test.mjs` (envelope/bearer/error normalization and SSE frame parsing)
- `.env.example` (`NEXT_PUBLIC_API_BASE_URL` documentation)

### Milestone 10 — Docker Compose, documentation & final validation
- `backend/Dockerfile` (Python 3.14 slim backend image for API/migrate/worker/beat/Streamlit; installed wheels bundle native libraries, so no apt/compiler layer is needed)
- `frontend/next_app/Dockerfile`, `frontend/next_app/public/.gitkeep` (production Next.js image and public directory)
- `.dockerignore` (excludes `.env`, VCS/agent state, virtualenvs, caches, `node_modules`, `.next` and local DB/data from build contexts)
- `docker-compose.yml` (PostgreSQL, Redis, Qdrant, idempotent migrate, API, Celery worker/beat, Streamlit, Next.js, Prometheus and Grafana; shared backend env with `STREAMLIT_API_BASE_URL`; Streamlit `/app` working directory)
- `backend/scripts/seed_database.py` (`--if-empty` guard so repeated one-shot migrations do not duplicate demo data)
- `README.md`, `docs/api.md` (quick start, service URLs, demo credentials, env/config reference, architecture map, response envelopes, test commands, approval persistence and production notes)

## [COMPLETED_MILESTONES]

- M0 — Foundation & Architecture: VERIFIED (`python -m compileall app` clean; `GET /api/v1/health/live` → 200 with `{data,meta}` envelope and `X-Request-ID`; `/metrics` → 200 with `distribmin_http_requests_total`).
- M1 — Identity, Authentication, RBAC: VERIFIED (5/5 auth & security tests pass: public signup forced to RETAILER, login, refresh rotation with reuse-family revocation, password reset + refresh invalidation, manager invitations + RBAC denial).
- M2 — Business domain & synthetic data: VERIFIED (10/10 tests pass: deterministic year of seasonal sales, referential integrity, low/high inventory variety, same-seed reproducibility, duplicate-generation guard, manager/rep/retailer service scoping, HTTP 403 on cross-retailer access and retailer inventory; `python -m compileall` clean; CLI `python -m scripts.seed_database --mode demo --create-tables` produced 17 users, 40 products, 12 retailers, 52,560 sales, 96 orders, 120 inventory rows against SQLite). Demo credentials are development-only and documented in `scripts/seed_database.py` + `.env.example`.
- M3 — Chat, conversations, SSE, execution & audit: VERIFIED (15/15 tests pass: conversation CRUD/rename/delete with cross-user 404, direct-mode validation, message enqueue with permission snapshot and 2 durable events, execution detail ownership, audit entries, live event publication/terminal state transitions, SSE replay of `status`/`message_queued`/`status` frames; `python -m compileall` clean; OpenAPI exposes all 9 chat endpoints). Alembic `upgrade head` + `check` clean on SQLite and on a real PostgreSQL 16 container (all app tables plus `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations` created via the official saver; checkpoint objects excluded from autogenerate comparisons). Messages are durably queued with a LangGraph-compatible thread id; agent execution is wired in M6, not faked here.
- M4 — LLM abstraction, Qdrant RAG & Retailer Agent: VERIFIED (29/29 tests pass: provider factory mapping and explicit capability overrides, rate-limit retry with bounded backoff, capability denial, tool-call normalization, chunk overlap/Arabic handling, in-memory Qdrant visibility filtering for public/internal/retailer/assigned documents, scoped SQL tool authorization and invalid-argument rejection, scripted two-round retailer tool loop with citations and no SQL/file/HTTP tool exposure, HTTP envelope for `/api/v1/agents/retailer/ask`; `python -m compileall` clean; OpenAPI exposes the route; SQLite Alembic `upgrade head` + `check` clean). Real Qdrant v1.15.5 container verified: 5 curated documents/5 chunks ingested into a 1024-dimension cosine collection and `returns-policy` retrieved as the top result (score 0.828) with role-based filters. FastEmbed does not expose `multilingual-e5-small` in supported releases, so the configured blueprint model is transparently aliased to `multilingual-e5-large` with an auditable warning; no live LLM provider credentials are available, so vendor inference is honestly untested while the agent loop is proven with an injected provider.
- M5 — Deterministic Forecasting / Inventory / Routing / Pricing agents: VERIFIED (35/35 tests pass: repeatable XGBoost forecasts with scoped sales, seasonal-baseline fallback metadata, retailer ownership scoping, replenishment math with configured safety stock/lead time and analyst-only access, OR-Tools routes respecting vehicle capacity and sales-rep assignment scope, margin/discount rule evaluation and rejected price proposals, HTTP envelope and 422 for unknown agent slugs; `python -m compileall` clean; SQLite Alembic `upgrade head` + `check` clean). Demo-data smoke test against 52,560 sales rows produced 20 XGBoost product forecasts (9,602 units over 30 days), a costed inventory review, a real OR-Tools route (233.69 km) and 20 pricing reviews with no rule violations; authenticated HTTP calls to forecasting and routing endpoints returned 200 with standard envelopes.
- M6 — LangGraph orchestrator, HITL checkpoints & approvals: VERIFIED (39/39 tests pass, including 4 new orchestration tests: reorder approval gate with exactly-once execution and replay idempotency, pricing rejection with no business mutation, duplicate proposal reuse plus expiry handling, and `ActionExecutor` idempotency; `python -m compileall` clean; SQLite Alembic `upgrade head` + `check` clean; OpenAPI exposes the four approval endpoints and the owner-checked execution run trigger). A real PostgreSQL 16 container verified the full HITL path with `checkpoint_saver()`: 6 checkpoints persisted for `conversation:<id>` after `interrupt()`, approval decided by a manager, resume with a fresh saver instance reached COMPLETED, `Inventory.quantity_on_hand` changed 2→9, `ApprovalRequest.executed_at` and `execution_result` were persisted, and the execute node was idempotent on replay. Rejected proposals finalize without mutating `Product.base_price`; expired requests transition to EXPIRED with `ConflictError`.
- M7 — Celery workers, Redis & observability: VERIFIED (43/43 tests pass, including 4 new worker tests for dispatcher selection/routes/beat, `/metrics` exposure, task counter increments and stale-execution sweeping; `python -m compileall` clean; SQLite Alembic `upgrade head` + `check` clean). A real Redis 7 container verified `/api/v1/health/ready` → `{"status":"ready","database":"ok","redis":"ok"}` and a live Celery 5.7 worker on the `maintenance` queue executed `app.workers.tasks.sweep_stale_executions`, returning `{'swept': 0}`. Long-running orchestration, knowledge ingestion and synthetic-data generation are routed to dedicated queues with retries; approval resume remains checkpoint-backed so it survives worker restarts. Grafana datasource/dashboard provisioning and Prometheus scrape configuration are included; Langfuse and OTLP exporters stay disabled without real credentials.
- M8 — Streamlit manager console: VERIFIED (47/47 tests pass, including 4 new frontend contract tests for env-driven config, `{data,meta}` envelope parsing, normalized `ApiError` handling, bearer-token reuse and `AppTest` auth-gate rendering; `python -m compileall -q app scripts tests ../frontend` clean). A headless Streamlit server started on port 8599 and `/_stcore/health` returned `ok`. The console uses only `DistriMinClient` for all data: login/registration via public auth endpoints, role-filtered navigation, conversation CRUD and message sending, execution dispatch/status polling, manager approval decisions, forecasting/inventory/routing/pricing charts, and retailer Q&A/orders/sales views. No business rules or credentials are duplicated in the frontend.
- M9 — React / Next.js frontend: VERIFIED (`npm install --no-audit --no-fund` installed 28 packages; `npm test` → 6/6 node:test cases covering `{data,meta}` unwrapping, bearer headers, `ApiError` normalization, SSE frame parsing, one-time execution dispatch from the first status frame and polling to a terminal state when the stream closes early; `npm run build` → Next.js 15.5.29 production build succeeded with all 9 static pages generated: `/`, `/_not-found`, `/approvals`, `/chat`, `/dashboards`, `/login`, `/retailer`). The console uses only `lib/api.js` and `lib/sse.js` for backend data: localStorage sessions, role-filtered navigation, SSE chat execution events, manager approval decisions, agent result charts/tables and retailer Q&A. The chat page dispatches `/chat/executions/{id}/run` on the first SSE status frame and polls `/chat/executions/{id}` until a terminal state, so a sent message starts immediately and visibly leaves `queued` even when the SSE stream closes early. No forecasting, pricing, routing or authorization logic is duplicated in JavaScript.

- M10 — Docker Compose, documentation & final validation: VERIFIED (`docker compose config --quiet` clean; full stack built and started with `docker compose up -d --build --wait`; backend 47/47 tests, Next.js 6/6 tests and `python -m compileall -q app scripts tests ../frontend` all pass). Live smoke: API `/api/v1/health/live`, `/api/v1/health/ready`, `/metrics`, `/docs`, Streamlit `/_stcore/health`, Next.js `:3000`, Prometheus `/-/ready` and Grafana `/api/health` returned 200; readiness body `{"status":"ready","database":"ok","redis":"ok"}`. PostgreSQL held 17 users, 40 products, 12 retailers and 52,560 sales; manager inventory was 200 while retailer inventory and approvals were 403. After deliberately zeroing BEV-002 inventory, a manager message was dispatched via `/chat/executions/{id}/run`, reached `awaiting_approval`, was approved, resumed from PostgreSQL checkpoints to `completed`, added 1,282 units exactly once, and the persisted approval row was unchanged across `docker compose restart api worker` (16 checkpoints for the conversation thread). `migrate` reruns are idempotent via `--if-empty`; the rerun logged `{"seeded": false, "reason": "database already contains users"}` and preserved all demo data. The local `.env` is gitignored, and the backend image builds without apt/gcc because the installed wheels bundle their native libraries. No real LLM provider credentials are present, so vendor inference remains untested while the provider factory and agent loop are covered by injected tests.

## [ORPHANS & PENDING]

- None — all 10 blueprint milestones are implemented and verified. The only untested external path is live third-party LLM inference because no provider credentials were supplied; provider/factory behavior is covered by injected-provider tests.
