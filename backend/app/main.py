"""FastAPI application entry point for the modular monolith."""

from __future__ import annotations

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, logger
from app.core.middleware import metrics_response, register_middleware
from app.db.session import dispose_engine
from app.observability.langfuse import flush_langfuse
from app.observability.tracing import configure_tracing


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    configure_tracing(settings)
    logger.info(
        "application startup",
        extra={"environment": settings.environment, "version": __version__},
    )
    try:
        yield
    finally:
        await dispose_engine()
        flush_langfuse()
        logger.info("application shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="DistriMin API",
        version=__version__,
        description="Multi-Agent Retail & Distribution Management Platform",
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    register_middleware(app)
    register_exception_handlers(app)
    app.include_router(api_router)
    if settings.prometheus_enabled:
        app.add_api_route("/metrics", metrics_response, methods=["GET"], include_in_schema=False)
    return app


app = create_app()
