"""Embedding provider, intentionally independent from the chat LLM provider."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.core.errors import DependencyUnavailableError, ValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)


@runtime_checkable
class EmbeddingProvider(Protocol):
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class FastEmbedEmbeddings:
    """FastEmbed multilingual-e5 with the prefixes required by that model family."""

    PASSAGE_PREFIX = "passage: "
    QUERY_PREFIX = "query: "

    def __init__(self, model_name: str, cache_dir: str | None = None) -> None:
        if not model_name.strip():
            raise ValidationError("Embedding model name is required")
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._model: object | None = None
        self.dimension = 0

    # The blueprint names multilingual-e5-small. FastEmbed releases expose the
    # large variant only, so the small name is transparently resolved to the
    # nearest supported multilingual-e5 model with an auditable warning.
    MODEL_ALIASES: dict[str, str] = {
        "intfloat/multilingual-e5-small": "intfloat/multilingual-e5-large"
    }

    def _resolve_model_name(self, text_embedding_cls: type) -> str:
        supported = {
            str(entry["model"]) for entry in text_embedding_cls.list_supported_models()
        }
        if self.model_name in supported:
            return self.model_name
        alias = self.MODEL_ALIASES.get(self.model_name)
        if alias and alias in supported:
            logger.warning(
                "embedding_model_alias_applied",
                extra={"requested": self.model_name, "resolved": alias},
            )
            return alias
        raise DependencyUnavailableError(
            f"Embedding model '{self.model_name}' is not supported by the installed FastEmbed"
        )

    def _load(self) -> object:
        if self._model is None:
            try:
                from fastembed import TextEmbedding
            except ImportError as exc:  # pragma: no cover - dependency is declared
                raise DependencyUnavailableError("FastEmbed is not installed") from exc
            resolved_name = self._resolve_model_name(TextEmbedding)
            options: dict[str, object] = {"model_name": resolved_name}
            if self.cache_dir:
                options["cache_dir"] = self.cache_dir
            try:
                self._model = TextEmbedding(**options)
            except Exception as exc:
                raise DependencyUnavailableError(f"Cannot load embedding model: {exc}") from exc
            logger.info("embedding_model_loaded", extra={"model": resolved_name})
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not text.strip() for text in texts):
            raise ValidationError("Cannot embed empty text")
        model = self._load()
        try:
            vectors = [
                [float(value) for value in vector]
                for vector in model.embed(
                    [f"{self.PASSAGE_PREFIX}{text}" for text in texts]
                )
            ]
        except Exception as exc:
            raise DependencyUnavailableError(f"Embedding failed: {exc}") from exc
        if not vectors:
            raise DependencyUnavailableError("Embedding model returned no vectors")
        self.dimension = len(vectors[0])
        return vectors

    def embed_query(self, query: str) -> list[float]:
        if not query.strip():
            raise ValidationError("Cannot embed an empty query")
        model = self._load()
        try:
            vector = next(iter(model.query_embed(f"{self.QUERY_PREFIX}{query}")))
        except Exception as exc:
            raise DependencyUnavailableError(f"Query embedding failed: {exc}") from exc
        result = [float(value) for value in vector]
        self.dimension = len(result)
        return result
