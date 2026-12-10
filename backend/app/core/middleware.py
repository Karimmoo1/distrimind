"""Request ID, correlation, access logging and Prometheus middleware."""

from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from app.core.logging import logger, request_id_var, user_id_var

REQUESTS = Counter(
    "distribmin_http_requests_total",
    "HTTP requests",
    ["method", "path", "status"],
)
LATENCY = Histogram(
    "distribmin_http_request_duration_seconds",
    "HTTP request duration",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
ACTIVE = Gauge("distribmin_http_requests_active", "In-flight HTTP requests")
ERRORS = Counter(
    "distribmin_http_errors_total", "HTTP 5xx responses", ["method", "path"]
)


def register_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def observability(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        ACTIVE.inc()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception:
            ERRORS.labels(request.method, request.url.path).inc()
            raise
        finally:
            ACTIVE.dec()
            duration = time.perf_counter() - start
            REQUESTS.labels(request.method, request.url.path, str(status_code)).inc()
            LATENCY.labels(request.method, request.url.path).observe(duration)
            logger.info(
                "http request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": round(duration * 1000, 2),
                },
            )
            request_id_var.reset(token)
            user_id_var.set("-")


async def metrics_response() -> Response:
    # Refresh the health gauges on every scrape, so they are right even when nobody
    # has opened /health/ready since the API started. Each check has a 1-second
    # limit and any error just sets the gauge to 0, so /metrics never fails or hangs.
    import asyncio

    from sqlalchemy import text

    from app.core.config import get_settings
    from app.db.session import get_session_factory
    from app.observability.metrics import DB_HEALTH, REDIS_HEALTH

    async def check_database() -> None:
        async with get_session_factory()() as session:
            await session.execute(text("SELECT 1"))

    async def check_redis() -> None:
        from redis.asyncio import Redis

        client = Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        try:
            await client.ping()
        finally:
            await client.aclose()

    try:
        await asyncio.wait_for(check_database(), timeout=1)
        DB_HEALTH.set(1)
    except Exception:
        DB_HEALTH.set(0)

    try:
        await asyncio.wait_for(check_redis(), timeout=1)
        REDIS_HEALTH.set(1)
    except Exception:
        REDIS_HEALTH.set(0)

    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
