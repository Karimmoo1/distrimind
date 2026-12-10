"""Cached RAG dependencies shared by request handlers and workers."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import Settings, get_settings
from app.rag.embeddings import FastEmbedEmbeddings
from app.rag.vector_store import QdrantVectorStore, build_qdrant_client


@lru_cache
def _embedding_provider(model_name: str, cache_dir: str | None) -> FastEmbedEmbeddings:
    return FastEmbedEmbeddings(model_name, cache_dir)


def get_embedding_provider(settings: Settings | None = None) -> FastEmbedEmbeddings:
    config = settings or get_settings()
    if config.embedding_provider.lower() != "fastembed":
        raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {config.embedding_provider}")
    return _embedding_provider(config.embedding_model, config.embedding_cache_dir)


@lru_cache
def _vector_store(
    url: str,
    collection: str,
    api_key: str | None,
    model_name: str,
    cache_dir: str | None,
) -> QdrantVectorStore:
    client = build_qdrant_client(url, api_key)
    embeddings = _embedding_provider(model_name, cache_dir)
    return QdrantVectorStore(client, collection, embeddings)


def get_vector_store(settings: Settings | None = None) -> QdrantVectorStore:
    config = settings or get_settings()
    if config.embedding_provider.lower() != "fastembed":
        raise ValueError(f"Unsupported EMBEDDING_PROVIDER: {config.embedding_provider}")
    return _vector_store(
        config.qdrant_url,
        config.qdrant_collection,
        config.qdrant_api_key,
        config.embedding_model,
        config.embedding_cache_dir,
    )
