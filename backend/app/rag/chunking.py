"""Deterministic chunking with overlap, safe for Arabic and English text."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.errors import ValidationError
from app.rag.documents import Document


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    document_id: str
    text: str
    sequence: int
    metadata: dict[str, str]


def chunk_text(
    text: str,
    *,
    chunk_size: int = 900,
    overlap: int = 150,
) -> list[str]:
    if chunk_size < 50 or overlap < 0 or overlap >= chunk_size:
        raise ValidationError("Invalid chunk size or overlap configuration")
    normalized = " ".join(text.split())
    if not normalized:
        return []
    chunks: list[str] = []
    start = 0
    length = len(normalized)
    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            window = normalized[start:end]
            boundary = max(window.rfind(". "), window.rfind("؟ "), window.rfind("? "))
            if boundary >= chunk_size // 2:
                end = start + boundary + 1
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= length:
            break
        start = max(start + 1, end - overlap)
    return chunks


def chunk_document(
    document: Document,
    *,
    chunk_size: int = 900,
    overlap: int = 150,
) -> list[Chunk]:
    """Build stable chunk IDs so re-ingesting a document replaces its vectors."""
    namespace = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")
    chunks: list[Chunk] = []
    for sequence, text in enumerate(
        chunk_text(document.text, chunk_size=chunk_size, overlap=overlap)
    ):
        metadata = {
            "document_id": document.id,
            "title": document.title,
            "document_category": document.category.value,
            "visibility": document.visibility.value,
            "source": document.source or "",
            **{f"meta_{key}": value for key, value in document.metadata.items()},
        }
        if document.retailer_id is not None:
            metadata["retailer_id"] = str(document.retailer_id)
        chunks.append(
            Chunk(
                id=str(uuid.uuid5(namespace, f"{document.id}:{sequence}:{text}")),
                document_id=document.id,
                text=text,
                sequence=sequence,
                metadata=metadata,
            )
        )
    return chunks
