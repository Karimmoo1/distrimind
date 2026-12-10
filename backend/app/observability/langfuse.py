"""Langfuse tracing that stays inert unless real cloud credentials are configured."""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from typing import Any, TypeVar

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
F = TypeVar("F", bound=Callable[..., Any])
_client: Any | None = None
_configured = False


def langfuse_enabled(settings: Settings | None = None) -> bool:
    config = settings or get_settings()
    return bool(
        config.langfuse_enabled
        and config.langfuse_public_key
        and config.langfuse_secret_key
    )


def configure_langfuse(settings: Settings | None = None) -> None:
    """Configure Langfuse once. Missing credentials disable tracing cleanly."""
    global _configured, _client
    config = settings or get_settings()
    if _configured:
        return
    _configured = True
    if not langfuse_enabled(config):
        if config.langfuse_enabled:
            logger.warning(
                "Langfuse enabled without credentials; tracing remains disabled"
            )
        os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
        return

    os.environ["LANGFUSE_PUBLIC_KEY"] = config.langfuse_public_key or ""
    os.environ["LANGFUSE_SECRET_KEY"] = config.langfuse_secret_key or ""
    os.environ["LANGFUSE_HOST"] = config.langfuse_host
    os.environ["LANGFUSE_TRACING_ENABLED"] = "true"
    try:
        from langfuse import Langfuse

        _client = Langfuse(
            public_key=config.langfuse_public_key,
            secret_key=config.langfuse_secret_key,
            host=config.langfuse_host,
            tracing_enabled=True,
        )
        logger.info("Langfuse tracing enabled", extra={"host": config.langfuse_host})
    except Exception as exc:  # observability must never break the application
        _client = None
        os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
        logger.warning("Langfuse initialization failed", extra={"error": str(exc)})


def trace_id(seed: str) -> str:
    """Deterministic 32-hex trace id shared with OTEL and Langfuse."""
    return uuid.uuid5(uuid.NAMESPACE_URL, f"distribmin:{seed}").hex


def observed(
    *,
    name: str,
    as_type: str = "span",
) -> Callable[[F], F]:
    """Decorator that records safe metadata only (never prompts or payloads)."""
    def decorator(func: F) -> F:
        if not langfuse_enabled():
            return func
        from langfuse import observe

        return observe(
            name=name,
            as_type=as_type,  # type: ignore[arg-type]
            capture_input=True,
            capture_output=True,
        )(func)

    return decorator


def record_generation_usage(
    *,
    model: str,
    usage: dict[str, int] | None,
    latency_ms: float,
    error: str | None = None,
) -> None:
    """Attach token usage and latency to the active Langfuse generation."""
    if _client is None or not langfuse_enabled():
        return
    try:
        _client.update_current_generation(
            model=model,
            usage=usage or {},
            metadata={"latency_ms": round(latency_ms, 2), "error": error},
            level="ERROR" if error else None,
            status_message=error,
        )
    except Exception as exc:
        logger.debug("Langfuse usage update skipped", extra={"error": str(exc)})


def flush_langfuse() -> None:
    if _client is not None:
        try:
            _client.flush()
        except Exception as exc:
            logger.warning("Langfuse flush failed", extra={"error": str(exc)})


# Decorators are bound at import time, so credentials must be configured early.
configure_langfuse()
