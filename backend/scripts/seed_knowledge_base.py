"""Ingest the knowledge base documents into Qdrant.

The documents are JSON files in backend/knowledge/ (a different folder can be
given with --documents-dir). Keep only .json files in that folder: the loader
treats .md and .txt files as PUBLIC FAQ documents.

Usage (from backend/, with Qdrant running):
    python -m scripts.seed_knowledge_base --recreate
    python -m scripts.seed_knowledge_base --documents-dir ./other-folder
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.rag.chunking import chunk_document
from app.rag.documents import Document, load_documents
from app.rag.dependencies import get_embedding_provider
from app.rag.vector_store import QdrantVectorStore, build_qdrant_client

logger = get_logger(__name__)

DEFAULT_DOCUMENTS_DIR = Path(__file__).resolve().parents[1] / "knowledge"


def load_knowledge_documents(directory: str | Path | None = None) -> list[Document]:
    """Load the knowledge documents (backend/knowledge by default)."""
    folder = Path(directory) if directory else DEFAULT_DOCUMENTS_DIR
    if not folder.is_dir():
        raise SystemExit(
            f"Knowledge folder not found: {folder}. "
            "Put the .json document files there or pass --documents-dir."
        )
    return load_documents(folder)


async def ingest(
    settings: Settings,
    documents: list[Document],
    *,
    recreate: bool = False,
) -> int:
    embeddings = get_embedding_provider(settings)
    client = build_qdrant_client(settings.qdrant_url, settings.qdrant_api_key)
    store = QdrantVectorStore(client, settings.qdrant_collection, embeddings)
    chunks = [
        chunk
        for document in documents
        for chunk in chunk_document(
            document,
            chunk_size=settings.rag_chunk_size,
            overlap=settings.rag_chunk_overlap,
        )
    ]
    if not chunks:
        raise ValueError("No chunks were produced from the supplied documents")
    vectors = embeddings.embed_documents([chunk.text for chunk in chunks])
    if recreate:
        await store.recreate_collection(len(vectors[0]))
    return await store.upsert_chunks(chunks)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the Qdrant knowledge base")
    parser.add_argument("--documents-dir", help="Folder with .json documents (default: backend/knowledge)")
    parser.add_argument("--recreate", action="store_true", help="Recreate the collection first")
    parser.add_argument("--collection", help="Override QDRANT_COLLECTION")
    parser.add_argument("--url", help="Override QDRANT_URL")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    settings = get_settings()
    if args.collection:
        settings.qdrant_collection = args.collection
    if args.url:
        settings.qdrant_url = args.url
    documents = load_knowledge_documents(args.documents_dir)
    count = await ingest(settings, documents, recreate=args.recreate)
    logger.info("knowledge_base_seeded", extra={"documents": len(documents), "chunks": count})


if __name__ == "__main__":
    configure_logging()
    asyncio.run(main())
