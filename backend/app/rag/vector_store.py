"""Qdrant storage and retrieval with mandatory authorization filtering."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    HasIdCondition,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.auth.dependencies import Principal
from app.core.errors import DependencyUnavailableError, ValidationError
from app.core.logging import get_logger
from app.observability.metrics import (
    RAG_EMPTY,
    RAG_RESULTS,
    RAG_SEARCH_DURATION,
    RAG_SEARCHES,
    RAG_TOP_SCORE,
)
from app.rag.chunking import Chunk
from app.rag.documents import DocumentCategory
from app.rag.embeddings import EmbeddingProvider

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    id: str
    document_id: str
    title: str
    text: str
    category: str
    visibility: str
    source: str
    retailer_id: str | None
    score: float


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return str(value)


class QdrantVectorStore:
    """Synchronous Qdrant client wrapped in async methods for request handlers."""

    def __init__(self, client: QdrantClient, collection_name: str, embeddings: EmbeddingProvider) -> None:
        if not collection_name.strip():
            raise ValidationError("Qdrant collection name is required")
        self.client = client
        self.collection_name = collection_name
        self.embeddings = embeddings

    async def ensure_collection(self, vector_size: int | None = None) -> None:
        size = vector_size or self.embeddings.dimension
        if size < 1:
            raise ValidationError("Vector size is unknown; embed documents before creating the collection")
        await asyncio.to_thread(self._ensure_collection_sync, size)

    def _ensure_collection_sync(self, size: int) -> None:
        try:
            exists = self.client.collection_exists(self.collection_name)
            if not exists:
                self.client.create_collection(
                    collection_name=self.collection_name,
                    vectors_config=VectorParams(size=size, distance=Distance.COSINE),
                )
                logger.info("qdrant_collection_created", extra={"collection": self.collection_name, "size": size})
            for key in ("visibility", "retailer_id", "document_category", "document_id"):
                try:
                    self.client.create_payload_index(
                        collection_name=self.collection_name,
                        field_name=key,
                        field_schema="keyword",
                    )
                except Exception as exc:  # Filtering still works without an index.
                    logger.warning(
                        "qdrant_payload_index_skipped",
                        extra={"field": key, "reason": type(exc).__name__},
                    )
        except Exception as exc:
            raise DependencyUnavailableError(f"Qdrant collection setup failed: {exc}") from exc

    async def recreate_collection(self, vector_size: int) -> None:
        await asyncio.to_thread(self._recreate_collection_sync, vector_size)

    def _recreate_collection_sync(self, vector_size: int) -> None:
        try:
            if self.client.collection_exists(self.collection_name):
                self.client.delete_collection(self.collection_name)
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )
        except Exception as exc:
            raise DependencyUnavailableError(f"Qdrant collection recreation failed: {exc}") from exc

    def _delete_stale_chunks_sync(self, keep_ids_by_document: dict[str, list[str]]) -> None:
        for document_id, keep_ids in keep_ids_by_document.items():
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=FilterSelector(
                    filter=Filter(
                        must=[FieldCondition(key="document_id", match=MatchValue(value=document_id))],
                        must_not=[HasIdCondition(has_id=keep_ids)],
                    )
                ),
                wait=True,
            )

    async def upsert_chunks(self, chunks: list[Chunk]) -> int:
        if not chunks:
            return 0
        vectors = await asyncio.to_thread(
            self.embeddings.embed_documents, [chunk.text for chunk in chunks]
        )
        if len(vectors) != len(chunks):
            raise DependencyUnavailableError("Embedding provider returned an unexpected vector count")
        size = len(vectors[0])
        await self.ensure_collection(size)
        points = [
            PointStruct(
                id=_uuid(chunk.id),
                vector=vector,
                payload={
                    "chunk_id": chunk.id,
                    "text": chunk.text,
                    "sequence": chunk.sequence,
                    **chunk.metadata,
                },
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        for start in range(0, len(points), 128):
            batch = points[start : start + 128]
            try:
                await asyncio.to_thread(
                    self.client.upsert,
                    collection_name=self.collection_name,
                    points=batch,
                    wait=True,
                )
            except Exception as exc:
                raise DependencyUnavailableError(f"Qdrant upsert failed: {exc}") from exc

        # An edited document gets new chunk ids, so delete the old chunks of the same
        # document that were not part of this upsert (otherwise old text stays searchable).
        keep_ids: dict[str, list[str]] = {}
        for chunk in chunks:
            keep_ids.setdefault(chunk.document_id, []).append(_uuid(chunk.id))
        try:
            await asyncio.to_thread(self._delete_stale_chunks_sync, keep_ids)
        except Exception as exc:
            raise DependencyUnavailableError(f"Qdrant stale chunk cleanup failed: {exc}") from exc
        logger.info("qdrant_chunks_upserted", extra={"collection": self.collection_name, "count": len(points)})
        return len(points)

    @staticmethod
    def _visibility_filter(principal: Principal) -> Filter:
        """Build the only legal visibility predicate; it is never caller-supplied."""
        conditions: list[Any] = [
            FieldCondition(key="visibility", match=MatchValue(value="public"))
        ]
        # Internal documents are for managers only (sales reps and retailers never see them).
        if principal.is_manager:
            conditions.append(
                FieldCondition(key="visibility", match=MatchValue(value="internal"))
            )
        allowed_retailers = set(principal.assigned_retailer_ids)
        if principal.retailer_id is not None:
            allowed_retailers.add(principal.retailer_id)
        for retailer_id in allowed_retailers:
            conditions.append(
                Filter(
                    must=[
                        FieldCondition(key="visibility", match=MatchValue(value="retailer")),
                        FieldCondition(key="retailer_id", match=MatchValue(value=str(retailer_id))),
                    ]
                )
            )
        return Filter(should=conditions)

    async def search(
        self,
        query: str,
        principal: Principal,
        *,
        top_k: int = 5,
        category: DocumentCategory | None = None,
    ) -> list[RetrievedChunk]:
        if not query.strip() or top_k < 1:
            raise ValidationError("Search query and top_k must be valid")
        started = time.perf_counter()
        query_vector = await asyncio.to_thread(self.embeddings.embed_query, query)
        visibility = self._visibility_filter(principal)
        query_filter: Filter = visibility
        if category is not None:
            query_filter = Filter(
                must=[
                    FieldCondition(
                        key="document_category", match=MatchValue(value=category.value)
                    ),
                    visibility,
                ]
            )
        try:
            result = await asyncio.to_thread(
                self.client.query_points,
                collection_name=self.collection_name,
                query=query_vector,
                query_filter=query_filter,
                limit=top_k,
                with_payload=True,
            )
        except Exception as exc:
            raise DependencyUnavailableError(f"Qdrant search failed: {exc}") from exc
        chunks: list[RetrievedChunk] = []
        for point in result.points:
            payload = point.payload or {}
            text = str(payload.get("text", ""))
            if not text:
                continue
            chunks.append(
                RetrievedChunk(
                    id=str(payload.get("chunk_id", point.id)),
                    document_id=str(payload.get("document_id", "")),
                    title=str(payload.get("title", "Untitled")),
                    text=text,
                    category=str(payload.get("document_category", "other")),
                    visibility=str(payload.get("visibility", "")),
                    source=str(payload.get("source", "")),
                    retailer_id=(
                        str(payload["retailer_id"]) if payload.get("retailer_id") else None
                    ),
                    score=float(point.score),
                )
            )
        RAG_SEARCHES.labels(category.value if category else "all").inc()
        RAG_SEARCH_DURATION.observe(time.perf_counter() - started)
        RAG_RESULTS.observe(len(chunks))
        if chunks:
            RAG_TOP_SCORE.observe(max(chunk.score for chunk in chunks))
        else:
            RAG_EMPTY.inc()
        logger.info(
            "rag_retrieval",
            extra={"count": len(chunks), "category": category.value if category else "all"},
        )
        return chunks


def build_qdrant_client(url: str, api_key: str | None = None) -> QdrantClient:
    try:
        return QdrantClient(url=url, api_key=api_key, timeout=15)
    except Exception as exc:
        raise DependencyUnavailableError(f"Cannot initialize Qdrant client: {exc}") from exc
