"""
Multi-format document ingestion for DistriMind.

Supported formats:
    PDF, TXT, MD, DOCX, PPTX, XLSX, XLS, CSV, HTML, JSON

Storage:
    Qdrant Server

Embedding:
    Sentence Transformers

Environment variables:
    DISTMIND_KNOWLEDGE_DIR
    QDRANT_URL
    QDRANT_API_KEY
    QDRANT_COLLECTION
    EMBEDDING_MODEL

Note:
    - No OCR or image processing.
    - PostgreSQL business data should be queried directly through lookup.py.
"""

from __future__ import annotations

import csv
import json
import os
import re
import uuid

from html.parser import HTMLParser
from pathlib import Path
from typing import Any


# ==========================================
# Configuration
# ==========================================

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".md",
    ".docx",
    ".pptx",
    ".xlsx",
    ".xls",
    ".csv",
    ".html",
    ".htm",
    ".json",
}

DEFAULT_EMBEDDING_MODEL = (
    "sentence-transformers/all-MiniLM-L6-v2"
)

DEFAULT_COLLECTION = "retailer_knowledge"

DEFAULT_QDRANT_URL = "http://localhost:6333"

# Stable namespace for deterministic Qdrant point IDs.
POINT_NAMESPACE = uuid.UUID(
    "cbb6a1a4-16e4-4c87-9b15-84b6c60d2f18"
)


# ==========================================
# HTML Text Extraction
# ==========================================

class HTMLTextExtractor(HTMLParser):
    """Extract visible text from HTML without processing images."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip_content = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self.skip_content = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self.skip_content = False

    def handle_data(self, data: str) -> None:
        if not self.skip_content and data.strip():
            self.parts.append(data.strip())

    def get_text(self) -> str:
        return " ".join(self.parts)


# ==========================================
# Text Chunking
# ==========================================

def chunk_text(
    text: str,
    chunk_size: int = 800,
    overlap: int = 100,
) -> list[str]:
    """
    Split text into overlapping character-based chunks.
    """

    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero")

    if overlap < 0:
        raise ValueError("overlap cannot be negative")

    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    normalized = " ".join(text.split())

    if not normalized:
        return []

    chunks: list[str] = []

    start = 0

    while start < len(normalized):

        end = min(start + chunk_size, len(normalized))

        chunks.append(normalized[start:end])

        if end == len(normalized):
            break

        start = end - overlap

    return chunks


# ==========================================
# Document Loading Utilities
# ==========================================

def _read_pdf(path: Path) -> list[dict]:
    """Extract selectable text from PDF pages. No OCR."""

    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError(
            "PyMuPDF is required to read PDF files. "
            "Install it using: uv pip install PyMuPDF"
        ) from exc

    documents = []

    with fitz.open(path) as pdf:

        for page_number, page in enumerate(pdf, start=1):

            text = page.get_text("text").strip()

            if text:
                documents.append({
                    "text": text,
                    "metadata": {
                        "page": str(page_number),
                    },
                })

    return documents


def _read_text_file(path: Path) -> list[dict]:
    """Read TXT and Markdown files."""

    text = path.read_text(encoding="utf-8")

    return [{
        "text": text,
        "metadata": {},
    }] if text.strip() else []


def _read_html(path: Path) -> list[dict]:
    """Extract text from HTML files."""

    html = path.read_text(encoding="utf-8")

    parser = HTMLTextExtractor()
    parser.feed(html)

    text = parser.get_text()

    return [{
        "text": text,
        "metadata": {},
    }] if text else []


def _read_json(path: Path) -> list[dict]:
    """Read JSON and convert its structure into searchable text."""

    data = json.loads(path.read_text(encoding="utf-8"))

    text = json.dumps(
        data,
        ensure_ascii=False,
        indent=2,
    )

    return [{
        "text": text,
        "metadata": {
            "format": "json",
        },
    }]


def _read_csv(path: Path) -> list[dict]:
    """Convert CSV rows into readable text records."""

    documents = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as file:

        reader = csv.DictReader(file)

        for row_number, row in enumerate(reader, start=2):

            text = ". ".join(
                f"{key}: {value}"
                for key, value in row.items()
                if key and value is not None and str(value).strip()
            )

            if text:
                documents.append({
                    "text": text,
                    "metadata": {
                        "row": str(row_number),
                    },
                })

    return documents


def _read_excel(path: Path) -> list[dict]:
    """
    Read XLSX/XLS worksheets and convert each row into a text record.
    """

    try:
        import pandas as pd
    except ImportError as exc:
        raise RuntimeError(
            "Pandas is required for Excel files. "
            "Install it using: uv pip install pandas openpyxl xlrd"
        ) from exc

    documents = []

    sheets = pd.read_excel(
        path,
        sheet_name=None,
        dtype=str,
        keep_default_na=False,
    )

    for sheet_name, dataframe in sheets.items():

        for row_number, (_, row) in enumerate(
            dataframe.iterrows(),
            start=2,
        ):

            fields = []

            for column, value in row.items():

                if value is None or not str(value).strip():
                    continue

                fields.append(f"{column}: {value}")

            if fields:

                documents.append({
                    "text": ". ".join(fields),
                    "metadata": {
                        "sheet": str(sheet_name),
                        "row": str(row_number),
                    },
                })

    return documents


def _read_docx(path: Path) -> list[dict]:
    """Extract paragraphs and table contents from Word documents."""

    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "python-docx is required for DOCX files. "
            "Install it using: uv pip install python-docx"
        ) from exc

    document = Document(path)

    parts = []

    for paragraph in document.paragraphs:

        if paragraph.text.strip():
            parts.append(paragraph.text.strip())

    for table_number, table in enumerate(document.tables, start=1):

        for row_number, row in enumerate(table.rows, start=1):

            values = [
                cell.text.strip()
                for cell in row.cells
                if cell.text.strip()
            ]

            if values:
                parts.append(
                    f"Table {table_number}, row {row_number}: "
                    + " | ".join(values)
                )

    text = "\n".join(parts)

    return [{
        "text": text,
        "metadata": {},
    }] if text.strip() else []


def _read_pptx(path: Path) -> list[dict]:
    """Extract text from PowerPoint slides."""

    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError(
            "python-pptx is required for PPTX files. "
            "Install it using: uv pip install python-pptx"
        ) from exc

    presentation = Presentation(path)

    documents = []

    for slide_number, slide in enumerate(
        presentation.slides,
        start=1,
    ):

        parts = []

        for shape in slide.shapes:

            if shape.has_text_frame and shape.text.strip():
                parts.append(shape.text.strip())

            if shape.has_table:

                for row in shape.table.rows:

                    values = [
                        cell.text.strip()
                        for cell in row.cells
                        if cell.text.strip()
                    ]

                    if values:
                        parts.append(" | ".join(values))

        text = "\n".join(parts)

        if text.strip():
            documents.append({
                "text": text,
                "metadata": {
                    "slide": str(slide_number),
                },
            })

    return documents


# ==========================================
# Unified Document Loader
# ==========================================

def load_supported_documents(
    document_dir: str | os.PathLike[str],
) -> list[dict]:
    """
    Load supported files from a directory recursively.

    Each returned item contains:
        path
        text
        metadata
        file_type
    """

    directory = Path(document_dir)

    if not directory.exists():
        raise FileNotFoundError(
            f"Knowledge directory not found: {directory}"
        )

    if not directory.is_dir():
        raise NotADirectoryError(
            f"Not a directory: {directory}"
        )

    documents: list[dict] = []

    for path in sorted(directory.rglob("*")):

        if not path.is_file():
            continue

        extension = path.suffix.lower()

        if extension not in SUPPORTED_EXTENSIONS:
            continue

        if extension == ".pdf":
            extracted = _read_pdf(path)

        elif extension in {".txt", ".md"}:
            extracted = _read_text_file(path)

        elif extension in {".html", ".htm"}:
            extracted = _read_html(path)

        elif extension == ".json":
            extracted = _read_json(path)

        elif extension == ".csv":
            extracted = _read_csv(path)

        elif extension in {".xlsx", ".xls"}:
            extracted = _read_excel(path)

        elif extension == ".docx":
            extracted = _read_docx(path)

        elif extension == ".pptx":
            extracted = _read_pptx(path)

        else:
            continue

        relative_path = str(path.relative_to(directory))

        for item in extracted:

            text = item["text"].strip()

            if not text:
                continue

            documents.append({
                "path": relative_path,
                "text": text,
                "file_type": extension.lstrip("."),
                "metadata": item.get("metadata", {}),
            })

    return documents


# ==========================================
# Qdrant Connection
# ==========================================

def get_qdrant_client():
    """Create a connection to the Qdrant Server."""

    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:
        raise RuntimeError(
            "qdrant-client is missing. "
            "Install it using: uv pip install qdrant-client"
        ) from exc

    url = os.getenv(
        "QDRANT_URL",
        DEFAULT_QDRANT_URL,
    )

    api_key = os.getenv("QDRANT_API_KEY")

    return QdrantClient(
        url=url,
        api_key=api_key or None,
        timeout=30,
    )


# ==========================================
# Collection Management
# ==========================================

def ensure_collection(
    client,
    collection_name: str,
    vector_size: int,
) -> None:
    """Create the Qdrant collection if it does not exist."""

    from qdrant_client import models

    if not client.collection_exists(collection_name):

        client.create_collection(
            collection_name=collection_name,
            vectors_config=models.VectorParams(
                size=vector_size,
                distance=models.Distance.COSINE,
            ),
        )

        return

    collection = client.get_collection(collection_name)

    existing_vectors = collection.config.params.vectors

    if isinstance(existing_vectors, dict):
        raise ValueError(
            "The existing collection uses named vectors. "
            "This ingestion module expects a single unnamed vector."
        )

    existing_size = existing_vectors.size

    if existing_size != vector_size:

        raise ValueError(
            f"Embedding dimension mismatch. "
            f"Collection has {existing_size}, "
            f"but the model produces {vector_size}. "
            "Use a different collection or recreate the collection "
            "after confirming its data can be deleted."
        )


# ==========================================
# Document Preparation
# ==========================================

def prepare_chunks(
    documents: list[dict],
    chunk_size: int = 800,
    overlap: int = 100,
) -> list[dict]:
    """Convert loaded documents into chunks with source metadata."""

    chunks = []

    for document in documents:

        text_chunks = chunk_text(
            document["text"],
            chunk_size=chunk_size,
            overlap=overlap,
        )

        for chunk_number, text in enumerate(text_chunks):

            chunks.append({
                "text": text,
                "source": document["path"],
                "file_type": document["file_type"],
                "chunk_index": chunk_number,
                "metadata": document["metadata"],
            })

    return chunks


# ==========================================
# Qdrant Ingestion
# ==========================================

def build_index(
    document_dir: str | os.PathLike[str] | None = None,
    *,
    collection_name: str | None = None,
    embedding_model: str | None = None,
    chunk_size: int = 800,
    overlap: int = 100,
    batch_size: int = 32,
) -> dict:
    """
    Load documents, generate embeddings and upsert them into Qdrant.

    The function does not ingest PostgreSQL business tables.
    Those should be accessed through lookup.py.
    """

    if batch_size <= 0:
        raise ValueError("batch_size must be greater than zero")

    source_dir = Path(
        document_dir
        or os.getenv(
            "DISTMIND_KNOWLEDGE_DIR",
            "data/knowledge",
        )
    )

    collection = (
        collection_name
        or os.getenv(
            "QDRANT_COLLECTION",
            DEFAULT_COLLECTION,
        )
    )

    model_name = (
        embedding_model
        or os.getenv(
            "EMBEDDING_MODEL",
            DEFAULT_EMBEDDING_MODEL,
        )
    )

    try:
        from sentence_transformers import SentenceTransformer
        from qdrant_client import models

    except ImportError as exc:
        raise RuntimeError(
            "Install sentence-transformers and qdrant-client first."
        ) from exc

    # 1. Load documents.

    documents = load_supported_documents(source_dir)

    if not documents:
        return {
            "status": "empty",
            "document_count": 0,
            "chunk_count": 0,
            "message": "No supported documents with extractable text were found.",
        }

    # 2. Create chunks.

    chunks = prepare_chunks(
        documents,
        chunk_size=chunk_size,
        overlap=overlap,
    )

    if not chunks:
        return {
            "status": "empty",
            "document_count": len(documents),
            "chunk_count": 0,
            "message": "No text chunks were generated.",
        }

    # 3. Load embedding model on CPU.

    model = SentenceTransformer(
        model_name,
        device="cpu",
    )

    vector_size = model.get_sentence_embedding_dimension()

    # 4. Connect to Qdrant.

    client = get_qdrant_client()

    # Verify server connectivity.

    client.get_collections()

    # 5. Create or validate collection.

    ensure_collection(
        client,
        collection,
        vector_size,
    )

    # 6. Group chunks by source.

    sources = {
        chunk["source"]
        for chunk in chunks
    }

    # Remove old chunks for the same source before inserting
    # the updated version.

    for source in sources:

        client.delete(
            collection_name=collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="source",
                            match=models.MatchValue(value=source),
                        )
                    ]
                )
            ),
            wait=True,
        )

    # 7. Generate and upload embeddings in batches.

    total_uploaded = 0

    for start in range(0, len(chunks), batch_size):

        batch = chunks[start:start + batch_size]

        texts = [
            item["text"]
            for item in batch
        ]

        embeddings = model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )

        points = []

        for item, vector in zip(batch, embeddings):

            unique_value = (
                item["source"]
                + "|"
                + json.dumps(
                    item["metadata"],
                    sort_keys=True,
                    ensure_ascii=False,
                )
                + "|"
                + str(item["chunk_index"])
                + "|"
                + item["text"]
            )

            point_id = str(
                uuid.uuid5(
                    POINT_NAMESPACE,
                    unique_value,
                )
            )

            payload = {
                "text": item["text"],
                "source": item["source"],
                "file_type": item["file_type"],
                "chunk_index": item["chunk_index"],
                **item["metadata"],
            }

            points.append(
                models.PointStruct(
                    id=point_id,
                    vector=vector.tolist(),
                    payload=payload,
                )
            )

        client.upsert(
            collection_name=collection,
            points=points,
            wait=True,
        )

        total_uploaded += len(points)

    return {
        "status": "completed",
        "document_count": len(documents),
        "chunk_count": len(chunks),
        "uploaded_points": total_uploaded,
        "collection": collection,
        "embedding_model": model_name,
        "vector_size": vector_size,
        "qdrant_url": os.getenv(
            "QDRANT_URL",
            DEFAULT_QDRANT_URL,
        ),
    }


# ==========================================
# Rebuild Index
# ==========================================

def rebuild_index(*args, **kwargs) -> dict:
    """Rebuild the documents index using the same ingestion pipeline."""

    return build_index(*args, **kwargs)


# ==========================================
# Semantic Search
# ==========================================

def search_knowledge(
    question: str,
    *,
    collection_name: str | None = None,
    embedding_model: str | None = None,
    limit: int = 5,
    source: str | None = None,
) -> list[dict]:
    """
    Search Qdrant for relevant knowledge chunks.

    Optional source filters restrict the search to one document.
    """

    if not question.strip():
        raise ValueError("Question cannot be empty")

    if limit <= 0:
        raise ValueError("limit must be greater than zero")

    from qdrant_client import models
    from sentence_transformers import SentenceTransformer

    collection = (
        collection_name
        or os.getenv(
            "QDRANT_COLLECTION",
            DEFAULT_COLLECTION,
        )
    )

    model_name = (
        embedding_model
        or os.getenv(
            "EMBEDDING_MODEL",
            DEFAULT_EMBEDDING_MODEL,
        )
    )

    client = get_qdrant_client()

    if not client.collection_exists(collection):
        raise FileNotFoundError(
            f"Qdrant collection '{collection}' does not exist. "
            "Run build_index() first."
        )

    model = SentenceTransformer(
        model_name,
        device="cpu",
    )

    query_vector = model.encode(
        question,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )

    query_filter = None

    if source:
        query_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="source",
                    match=models.MatchValue(value=source),
                )
            ]
        )

    results = client.search(
        collection_name=collection,
        query_vector=query_vector.tolist(),
        query_filter=query_filter,
        limit=limit,
        with_payload=True,
    )

    return [
        {
            "score": result.score,
            **(result.payload or {}),
        }
        for result in results
    ]