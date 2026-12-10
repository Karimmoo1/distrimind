<div align="center">

# DistriMind

**Multi-agent AI platform for FMCG distribution and retail.**
AI prepares the decision. A manager approves it. It is applied exactly once.

![Python](https://img.shields.io/badge/Python-3.14-2B2D31)
![FastAPI](https://img.shields.io/badge/FastAPI-modular_monolith-6B7F4E)
![LangGraph](https://img.shields.io/badge/LangGraph-orchestrator-B07A3B)
![Next.js](https://img.shields.io/badge/Next.js-15-2B2D31)
![Docker](https://img.shields.io/badge/Docker_Compose-one_command-4F6272)

DEPI capstone · AI & Data Science track · Team **NHA-5-073**

</div>

![DistriMind infographic](docs/images/infographic.png)

---

## Contents

[Overview](#overview) · [Features](#features) · [The five agents](#the-five-agents) · [Architecture](#architecture) · [Tech stack](#tech-stack) · [Screenshots](#screenshots) · [Quick start](#quick-start) · [Configuration](#configuration) · [Tests](#tests) · [Repository layout](#repository-layout) · [Team](#team) · [My contribution](#my-contribution-karim-mohamed-saeed-tohamy) · [Deliverables](#deliverables) · [Known limitations](#known-limitations) · [Working rules](#working-rules)

---

## Overview

FMCG distributors supply beverages, snacks, dairy and household goods to many small retailers. Stock, demand, prices, delivery routes and retailer questions usually live in separate places. The result is stock-outs, overstock, margin mistakes and slow answers.

DistriMind brings these decisions into one system. A manager, sales representative or retailer asks a question in natural language (**English or Arabic**). A LangGraph orchestrator picks the right agents. Any business change they propose (a stock reorder, a price change, a delivery route) **waits for a manager to approve it** before it is applied, and it is applied only once.

## Features

- **Demand forecasting** for the next 30 days, with a seasonal fallback when history is short.
- **Inventory control**: low-stock detection with reorder point, safety stock and a suggested quantity.
- **Pricing checks** against minimum-margin and maximum-discount rules.
- **Route planning** under vehicle capacity (OR-Tools).
- **Retailer assistant** that answers from a bilingual knowledge base (91 entries) with `[S1]` source citations, short-term memory and long-term memory.
- **Human approval** for every change: manager-only, 24-hour expiry, SHA-256 payload hash, idempotent executor, full audit log.
- **Role-based access** (`MANAGER`, `SALES_REP`, `RETAILER`). The role filter is applied inside the vector search, so internal documents never reach other roles.
- **Live progress** in the chat (server-sent events with polling fallback) and **monitoring** with Prometheus and Grafana.
- **One-command deployment** with Docker Compose.

## The five agents

| Agent | Job | How it works | Uses an LLM |
|---|---|---|---|
| Forecasting | 30-day demand forecast | XGBoost with seasonal fallback | No |
| Inventory | Low stock and reorder quantity | Reorder point and safety stock | No |
| Pricing | Price and discount checks | Margin and discount rules | No |
| Routing | Delivery routes | OR-Tools vehicle routing | No |
| Retailer assistant | Answers retailer questions | RAG over Qdrant, 3 scoped tools, memory | **Yes** (the only one) |

Four of the five agents are deterministic, so their numbers are testable and never invented by a model. The orchestrator routes by English and Arabic keywords plus the user's role, and falls back to the Retailer assistant when nothing matches.

## Architecture

```mermaid
flowchart LR
  subgraph Clients
    WEB[Next.js web console]
    ST[Streamlit console]
  end
  subgraph Backend
    API[FastAPI API<br/>auth, chat, approvals]
    W[Celery worker<br/>LangGraph orchestrator + 5 agents]
    B[Celery beat<br/>stale-execution sweep]
  end
  PG[(PostgreSQL 16<br/>data, audit, checkpoints)]
  R[(Redis 7<br/>broker)]
  Q[(Qdrant<br/>knowledge base)]
  LLM[Groq LLM<br/>GPT-OSS 20B]
  EMB[FastEmbed<br/>multilingual E5]
  PR[Prometheus] --> API
  GF[Grafana] --> PR
  WEB --> API
  ST --> API
  API --> PG
  API --> R
  R --> W
  B --> R
  W --> PG
  W --> Q
  W --> LLM
  W --> EMB
```

**One request, end to end**

1. The browser posts a message. The API stores it with a snapshot of the user's permissions and queues an execution.
2. A Celery worker runs the LangGraph graph: `validate_request → route → run_agents → propose_actions → approval_request → execute_approved_actions → finalize`.
3. If agents propose changes, the graph **pauses** (`interrupt`). The state is saved in PostgreSQL, so it survives restarts.
4. A manager approves or rejects. On approval the graph resumes, applies the change once and writes the audit log. Rejection never changes business data.

Design notes are in [`docs/architecture/`](docs/architecture/) and [`docs/database/`](docs/database/).

## Tech stack

| Area | Technologies |
|---|---|
| Backend | Python, FastAPI, Celery, Redis |
| AI | LangGraph, Groq (GPT-OSS 20B), XGBoost, OR-Tools, FastEmbed (multilingual E5) |
| Data | PostgreSQL 16 (with LangGraph checkpoints), Qdrant |
| Frontend | Next.js 15, Streamlit |
| Operations | Docker Compose, Prometheus, Grafana |

## Screenshots

| Login | Chat |
|---|---|
| ![Login](docs/images/demo-login.jpg) | ![Chat](docs/images/demo-chat.jpg) |

| Approvals | Dashboard |
|---|---|
| ![Approvals](docs/images/demo-approvals.jpg) | ![Dashboard](docs/images/demo-dashboard.jpg) |

## Quick start

Requirements: Docker with Docker Compose.

```bash
cp .env.example .env
# Edit .env: set a real JWT_SECRET_KEY and your GROQ_API_KEY
docker compose up --build
```

`docker compose up` runs the database migrations and seeds deterministic demo data. To load the knowledge base (downloads the embedding model on first run):

```bash
docker compose --profile seed run --rm seed-kb
```

| URL | Service |
|---|---|
| http://localhost:3000 | Next.js web console (main UI) |
| http://localhost:8501 | Streamlit console |
| http://localhost:8000/docs | API documentation (Swagger) |
| http://localhost:8000/api/v1/health/ready | Readiness check |
| http://localhost:6333 | Qdrant dashboard |
| http://localhost:9090 | Prometheus |
| http://localhost:3001 | Grafana (`admin` / `admin` by default) |

Stop and remove all data: `docker compose down -v`

### Demo accounts (development only)

| Role | Email | Password |
|---|---|---|
| Manager | `manager@distrimin.local` | `DemoManager!2024` |
| Sales representative | `salesrep01@distrimin.local` | `DemoRep!2024` |
| Retailer | `retailer01@distrimin.local` | `DemoRetailer!2024` |

The data is **synthetic and deterministic** (Egyptian cities, fixed seed). The seed command refuses to run when `ENVIRONMENT=production`.

> The project was renamed to DistriMind late in development. Some code, Docker and API names still say `distrimin` or `distribmin`.

## Configuration

Everything comes from environment variables. See `.env.example` for the full list.

| Group | Main variables |
|---|---|
| LLM | `LLM_PROVIDER` (`groq`), `LLM_MODEL` (we use `openai/gpt-oss-20b`), `GROQ_API_KEY` |
| Security | `JWT_SECRET_KEY` (the app refuses to start in production with the default) |
| Data | `DATABASE_URL`, `REDIS_URL`, `QDRANT_URL` |
| RAG | `EMBEDDING_MODEL`, chunking and top-k settings |
| Monitoring | `PROMETHEUS_ENABLED`, `LANGFUSE_ENABLED`, `OTEL_ENABLED` |

Never commit `.env`. API keys stay on your machine.

## Tests

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests -q

# Frontend
cd frontend/next_app
npm install && npm test
```

The default test suite does not call a live LLM. Agent orchestration is tested with injected providers.

## Repository layout

```
backend/
  app/
    api/            versioned FastAPI routers, response envelopes
    auth/ users/    JWT, refresh tokens, roles
    business/       commercial data and scoped queries
    agents/         forecasting, inventory, pricing, routing, retailer
    orchestration/  LangGraph graph, approvals, exactly-once executor
    approvals/ chat/ audit trail, SSE events, approval APIs
    rag/ llm/ memory/  retrieval, provider interfaces, memory
    workers/        Celery tasks and dispatch
    observability/  Prometheus, Langfuse, OpenTelemetry
  knowledge/        9 JSON files, 91 bilingual entries
  scripts/          synthetic data and seeding
  migrations/       Alembic revisions
  tests/            tests grouped by area
frontend/
  next_app/         web console
  streamlit_app/    Streamlit console
deployments/        Prometheus config and Grafana dashboard
docs/               architecture, database, API notes, images
DEPI_Deliverables/  presentation, documentation and infographic (PDF)
docker-compose.yml
```

## Team

**Team number: NHA-5-073** · Supervised by **Eng. Noor El-Deen Magdy**

| Member | Area |
|---|---|
| Ahmed Shawly | Data and forecasting |
| Moataz Adel Mohamed | Inventory and routing |
| Ahmed Elsaid Taha | RAG, memory and pricing |
| Karim Mohamed Saeed Tohamy | Retailer assistant (RAG and memory), web UI |

The orchestrator, architecture and integration were shared work.

## My contribution (Karim Mohamed Saeed Tohamy)

This is my own copy of the team project (team repository: [nhahub/NHA-5-073](https://github.com/nhahub/NHA-5-073)). It was built by a team of four. This section lists what I worked on.

**Retailer assistant: RAG and memory (my main work)**
- The Retailer assistant, the only agent that uses an LLM (GPT-OSS 20B on Groq). It answers from the knowledge base with `[S1]`-style source citations and uses three scoped tools: product lookup, purchase history and orders.
- RAG: the knowledge base (bilingual, English and Arabic), retrieval from Qdrant and role-based filtering, so internal documents never reach retailers or sales representatives (branch `feature/rag-knowledge-memory`).
- Memory: short-term memory (recent chat messages) and long-term memory ("remember that ..."), so the assistant keeps a retailer's preferences across conversations (branch `feature/long-term-memory`).
- RAG evaluation: [`notebooks/rag_evaluation.ipynb`](notebooks/rag_evaluation.ipynb), with RAGAS scores measured on a small sample of two questions (the judge model was GPT-OSS 20B): faithfulness 1.00, answer relevancy 0.92, context precision 0.96, context recall 1.00. The sample is tiny, so treat these as a first check, not a full benchmark. The scores are also on the infographic: [`docs/DistriMind_Infographic_RAGAS.pdf`](docs/DistriMind_Infographic_RAGAS.pdf).

**Web UI**
- Worked on the web UI of the platform.

**Testing and release readiness**
- End-to-end testing of the demo flows for all three roles (manager, sales representative, retailer): retrieval, memory, tool calls and the approve/reject flow.
- A pre-flight notebook, [`notebooks/Module13_Session2_Lab_Notebook_DistriMind.ipynb`](notebooks/Module13_Session2_Lab_Notebook_DistriMind.ipynb), that checks the running system and ends with one GO / NO-GO verdict.
- Contributed to the final presentation, project documentation and infographic (see [Deliverables](#deliverables)).

## Deliverables

All final DEPI deliverables are in [`DEPI_Deliverables/`](DEPI_Deliverables/):

- [Project documentation](DEPI_Deliverables/DistriMind_Project_Documentation.pdf)
- [Final presentation](DEPI_Deliverables/DistriMind_Presentation.pdf)
- [Infographic](DEPI_Deliverables/DistriMind_Infographic.pdf)

## Known limitations

We prefer to say what is not done:

- Routing uses keywords, so a heavily paraphrased question can be missed.
- Search always returns the top five chunks. There is no score threshold or reranker yet.
- Worker events reach the web console by polling, and Prometheus does not scrape the worker yet.
- No CI pipeline, rate limiting or dependency security scan.
- Data is synthetic. Success metrics are defined but not yet measured on real cases.

## Working rules

1. One repository. Work on a feature branch and merge through pull requests. Never commit directly to `main`.
2. Never commit `.env` or any secret.
3. No invented data. Synthetic data is labelled as synthetic.
4. Report status honestly: implemented, tested, evaluated or deployed only when it is true.
5. Record team decisions in `docs/architecture/decisions.md`.
