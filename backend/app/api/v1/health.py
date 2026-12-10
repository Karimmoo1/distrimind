"""Liveness and readiness endpoints used by Docker health checks."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.config import get_settings
from app.core.responses import success
from app.db.session import get_session
from app.observability.metrics import DB_HEALTH, REDIS_HEALTH

router = APIRouter(tags=["health"])


@router.get("/health/live", summary="Process liveness")
async def health_live(request: Request) -> dict:
    return success(request, {"status": "alive", "version": __version__})


@router.get("/health/ready", summary="Dependency readiness")
async def health_ready(
    request: Request, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    try:
        await session.execute(text("SELECT 1"))
        database = "ok"
        DB_HEALTH.set(1)
    except SQLAlchemyError:
        database = "unavailable"
        DB_HEALTH.set(0)

    redis = "ok"
    client = None
    try:
        from redis.asyncio import Redis

        client = Redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        await client.ping()
        REDIS_HEALTH.set(1)
    except Exception:
        redis = "unavailable"
        REDIS_HEALTH.set(0)
    finally:
        if client is not None:
            await client.aclose()

    ready = database == "ok" and redis == "ok"
    payload = {
        "status": "ready" if ready else "degraded",
        "database": database,
        "redis": redis,
    }
    return JSONResponse(
        content=success(request, payload),
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
    )
