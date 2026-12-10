"""Document model and filesystem extraction for the knowledge base."""

from __future__ import annotations

import json
import uuid
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator


class DocumentVisibility(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    RETAILER = "retailer"


class DocumentCategory(str, Enum):
    POLICY = "policy"
    PRODUCT = "product"
    ORDERING = "ordering"
    FAQ = "faq"
    OTHER = "other"


class Document(BaseModel):
    id: str
    title: str
    text: str
    category: DocumentCategory = DocumentCategory.OTHER
    visibility: DocumentVisibility = DocumentVisibility.PUBLIC
    retailer_id: uuid.UUID | None = None
    source: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("id", "title", "text")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Document id, title and text must not be blank")
        return value

    @field_validator("retailer_id")
    @classmethod
    def retailer_visibility_requires_id(
        cls, value: uuid.UUID | None, info
    ) -> uuid.UUID | None:
        if info.data.get("visibility") == DocumentVisibility.RETAILER and value is None:
            raise ValueError("Retailer-only documents require retailer_id")
        return value


def _from_json(path: Path) -> list[Document]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read document file {path}: {exc}") from exc
    raw_items = payload if isinstance(payload, list) else [payload]
    documents: list[Document] = []
    for index, item in enumerate(raw_items):
        if not isinstance(item, dict):
            raise ValueError(f"Document entry {index} in {path} must be an object")
        entry = dict(item)
        entry.setdefault("id", path.stem)
        entry.setdefault("title", entry["id"])
        entry.setdefault("source", str(path))
        documents.append(Document.model_validate(entry))
    return documents


def _from_text(path: Path) -> Document:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Cannot read document file {path}: {exc}") from exc
    return Document(
        id=path.stem,
        title=path.stem.replace("-", " ").replace("_", " ").title(),
        text=text,
        category=DocumentCategory.FAQ,
        source=str(path),
    )


def load_documents(directory: str | Path) -> list[Document]:
    """Load JSON document definitions plus plain text/Markdown knowledge files."""
    root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"Document directory does not exist: {root}")
    documents: list[Document] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() == ".json":
            documents.extend(_from_json(path))
        elif path.suffix.lower() in {".txt", ".md"}:
            documents.append(_from_text(path))
    if not documents:
        raise ValueError(f"No supported documents found in {root}")
    return documents
