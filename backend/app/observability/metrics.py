"""Prometheus instruments for background work, agents and dependencies."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

TASKS_STARTED = Counter(
    "distribmin_celery_tasks_started_total",
    "Celery tasks started",
    ["task"],
)
TASKS_SUCCEEDED = Counter(
    "distribmin_celery_tasks_succeeded_total",
    "Celery tasks completed successfully",
    ["task"],
)
TASKS_FAILED = Counter(
    "distribmin_celery_tasks_failed_total",
    "Celery tasks that raised",
    ["task"],
)
TASK_DURATION = Histogram(
    "distribmin_celery_task_duration_seconds",
    "Celery task duration",
    ["task"],
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300),
)
AGENT_DURATION = Histogram(
    "distribmin_agent_execution_duration_seconds",
    "Agent execution duration",
    ["agent"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
AGENT_FAILURES = Counter(
    "distribmin_agent_failures_total",
    "Agent execution failures",
    ["agent"],
)
LLM_CALLS = Counter("distribmin_llm_calls_total", "LLM invocations", ["provider"])
LLM_FAILURES = Counter("distribmin_llm_failures_total", "LLM invocation failures", ["provider"])
LLM_DURATION = Histogram(
    "distribmin_llm_duration_seconds",
    "LLM invocation duration",
    ["provider"],
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60),
)
DB_HEALTH = Gauge("distribmin_database_healthy", "Database connectivity (1=healthy)")
REDIS_HEALTH = Gauge("distribmin_redis_healthy", "Redis connectivity (1=healthy)")

# --- RAG retrieval (recorded in the worker, where the Retailer Agent runs) ---
RAG_SEARCHES = Counter("distribmin_rag_searches_total", "RAG retrieval requests", ["category"])
RAG_EMPTY = Counter("distribmin_rag_empty_results_total", "RAG retrievals that returned no chunk")
RAG_SEARCH_DURATION = Histogram(
    "distribmin_rag_search_duration_seconds",
    "RAG retrieval time (embedding the question plus the Qdrant search)",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
RAG_RESULTS = Histogram(
    "distribmin_rag_results_count",
    "Chunks returned per retrieval",
    buckets=(0, 1, 2, 3, 4, 5, 8, 10),
)
RAG_TOP_SCORE = Histogram(
    "distribmin_rag_top_score",
    "Similarity score of the best chunk per retrieval (cosine, higher = closer)",
    buckets=(0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0),
)
