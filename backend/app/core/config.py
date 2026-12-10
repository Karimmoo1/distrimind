"""Centralized, environment-driven application configuration."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
DEFAULT_JWT_SECRET = "development-only-secret-change-me"


class Settings(BaseSettings):
    """Single source of truth for all runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    environment: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    log_json: bool = True
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:8501"]
    )

    database_url: str = (
        "postgresql+psycopg://distribmin:distribmin@localhost:5432/distribmin"
    )
    checkpoint_database_url: str = (
        "postgresql://distribmin:distribmin@localhost:5432/distribmin"
    )
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "distribmin_knowledge"
    qdrant_api_key: str | None = None

    llm_provider: str = "groq"
    llm_model: str = "llama-3.3-70b-versatile"
    llm_temperature: float = 0.0
    llm_timeout_seconds: int = 30
    llm_max_retries: int = 2
    llm_supports_tools: bool | None = None
    llm_supports_structured_output: bool | None = None
    groq_api_key: str | None = None
    openai_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    vllm_base_url: str = "http://localhost:8000/v1"
    vllm_api_key: str | None = None

    embedding_provider: str = "fastembed"
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_cache_dir: str = "./.cache/fastembed"
    rag_chunk_size: int = 900
    rag_chunk_overlap: int = 150
    rag_top_k: int = 5
    memory_window_messages: int = 6
    memory_window_max_chars: int = 3000

    jwt_secret_key: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 604_800

    forecast_horizon_days: int = 30
    forecast_min_history_days: int = 14
    forecast_max_products: int = 20
    low_stock_days: int = 14
    safety_stock_days: int = 7
    inventory_lead_time_days: int = 7
    min_profit_margin_pct: float = 15.0
    max_discount_pct: float = 20.0
    pricing_review_max_products: int = 20
    approval_timeout_hours: int = 24
    route_max_stops: int = 50
    route_solver_time_seconds: int = 2
    chat_stream_heartbeat_seconds: int = 15
    chat_stream_timeout_seconds: int = 900

    langfuse_enabled: bool = False
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: str | None = None
    prometheus_enabled: bool = True
    celery_task_always_eager: bool = False

    synthetic_seed: int = 20240101
    synthetic_anchor_date: str = "2024-01-01"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "Settings":
        if self.environment.lower() in {"prod", "production"}:
            if self.jwt_secret_key == DEFAULT_JWT_SECRET:
                raise ValueError(
                    "JWT_SECRET_KEY must be overridden in production environments"
                )
            if self.debug:
                raise ValueError("DEBUG must be false in production environments")
        if self.rag_chunk_overlap >= self.rag_chunk_size:
            raise ValueError("RAG_CHUNK_OVERLAP must be smaller than RAG_CHUNK_SIZE")
        if self.chat_stream_heartbeat_seconds < 1 or self.chat_stream_timeout_seconds < 1:
            raise ValueError("Chat stream heartbeat and timeout must be positive")
        if self.chat_stream_heartbeat_seconds >= self.chat_stream_timeout_seconds:
            raise ValueError("CHAT_STREAM_HEARTBEAT_SECONDS must be smaller than CHAT_STREAM_TIMEOUT_SECONDS")
        if self.llm_timeout_seconds < 1 or self.llm_max_retries < 0:
            raise ValueError("LLM_TIMEOUT_SECONDS must be positive and LLM_MAX_RETRIES non-negative")
        if self.rag_chunk_size < 50 or self.rag_top_k < 1:
            raise ValueError("RAG_CHUNK_SIZE must be >= 50 and RAG_TOP_K must be positive")
        if not 0 <= self.memory_window_messages <= 50:
            raise ValueError("MEMORY_WINDOW_MESSAGES must be between 0 and 50")
        if not 0 <= self.memory_window_max_chars <= 20_000:
            raise ValueError("MEMORY_WINDOW_MAX_CHARS must be between 0 and 20000")
        positive_rules = {
            "forecast_horizon_days": self.forecast_horizon_days,
            "forecast_min_history_days": self.forecast_min_history_days,
            "forecast_max_products": self.forecast_max_products,
            "low_stock_days": self.low_stock_days,
            "safety_stock_days": self.safety_stock_days,
            "inventory_lead_time_days": self.inventory_lead_time_days,
            "pricing_review_max_products": self.pricing_review_max_products,
            "route_max_stops": self.route_max_stops,
            "route_solver_time_seconds": self.route_solver_time_seconds,
        }
        invalid_rules = [name for name, value in positive_rules.items() if value < 1]
        if invalid_rules:
            raise ValueError(f"Positive value required for: {', '.join(invalid_rules)}")
        if not 0 < self.min_profit_margin_pct < 100:
            raise ValueError("MIN_PROFIT_MARGIN_PCT must be between 0 and 100")
        if not 0 <= self.max_discount_pct < 100:
            raise ValueError("MAX_DISCOUNT_PCT must be between 0 and 100")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"prod", "production"}

    @property
    def sync_database_url(self) -> str:
        """psycopg DSN without the SQLAlchemy driver prefix."""
        if self.database_url.startswith("postgresql+psycopg://"):
            return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance; override with dependency injection in tests."""
    return Settings(_env_file=os.getenv("ENV_FILE", str(ROOT_DIR / ".env")))


settings = get_settings()
