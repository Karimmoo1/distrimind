"""Optional OpenTelemetry tracing with a no-op safe fallback."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Tracer

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)
_configured = False


def _provider(settings: Settings) -> TracerProvider:
    provider = TracerProvider(
        resource=Resource.create(
            {
                SERVICE_NAME: "distribmin",
                "service.version": "1.0.0",
                "deployment.environment": settings.environment,
            }
        )
    )
    if settings.otel_exporter_otlp_endpoint:
        exporter = OTLPSpanExporter(
            endpoint=settings.otel_exporter_otlp_endpoint,
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


def configure_tracing(settings: Settings | None = None) -> None:
    """Install an OTLP tracer exactly once when tracing is enabled."""
    global _configured
    config = settings or get_settings()
    if _configured or not config.otel_enabled:
        return
    trace.set_tracer_provider(_provider(config))
    _configured = True
    logger.info(
        "opentelemetry tracing enabled",
        extra={"exporter": config.otel_exporter_otlp_endpoint or "none"},
    )


def get_tracer(name: str) -> Tracer:
    return trace.get_tracer(name)


@contextmanager
def traced_span(
    tracer: Tracer,
    name: str,
    attributes: dict[str, str] | None = None,
) -> Iterator[object]:
    with tracer.start_as_current_span(name) as span:
        for key, value in (attributes or {}).items():
            span.set_attribute(key, value)
        yield span
