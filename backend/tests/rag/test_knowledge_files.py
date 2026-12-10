"""Checks on the knowledge document files in backend/knowledge.

These tests protect three things:
1. Only .json files are in the folder (the loader treats .md/.txt as PUBLIC FAQ).
2. Only the internal rules document is internal; everything else is public.
3. The internal rules document repeats the real default settings of the platform.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from app.core.config import Settings
from app.rag.chunking import chunk_document
from app.rag.documents import load_documents

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
INTERNAL_FILE = "internal-operating-rules.json"


def _documents():
    return load_documents(KNOWLEDGE_DIR)


def test_folder_contains_only_json_files() -> None:
    extra = [
        path.name
        for path in KNOWLEDGE_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() != ".json"
    ]
    assert extra == [], f"Only .json files belong in the knowledge folder, found: {extra}"


def test_document_ids_are_unique() -> None:
    counts = Counter(document.id for document in _documents())
    assert [doc_id for doc_id, count in counts.items() if count > 1] == []


def test_only_the_internal_rules_file_is_internal() -> None:
    for path in sorted(KNOWLEDGE_DIR.glob("*.json")):
        expected = "internal" if path.name == INTERNAL_FILE else "public"
        for item in json.loads(path.read_text(encoding="utf-8")):
            assert item["visibility"] == expected, f"{path.name}: {item['id']}"


def test_every_document_fits_in_one_chunk() -> None:
    settings = Settings(_env_file=None)
    for document in _documents():
        chunks = chunk_document(
            document,
            chunk_size=settings.rag_chunk_size,
            overlap=settings.rag_chunk_overlap,
        )
        assert len(chunks) == 1, f"{document.id} would be split into {len(chunks)} chunks"


def test_arabic_faq_is_present() -> None:
    arabic = [
        document
        for document in _documents()
        if document.id.startswith("retailer-faq-ar")
        and any("\u0600" <= char <= "\u06ff" for char in document.text)
    ]
    assert len(arabic) >= 5


def test_public_documents_do_not_mention_internal_rules() -> None:
    forbidden = ["profit margin", "price floor", "approval request", "safety stock", "reorder point"]
    for document in _documents():
        if document.visibility.value == "public":
            text = document.text.lower()
            for phrase in forbidden:
                assert phrase not in text, f"{document.id} mentions '{phrase}'"


def test_internal_rules_match_the_default_settings() -> None:
    settings = Settings(_env_file=None)
    internal_text = " ".join(
        document.text for document in _documents() if document.visibility.value == "internal"
    )
    expected_phrases = [
        f"{int(settings.min_profit_margin_pct)} percent",
        f"{int(settings.max_discount_pct)} percent",
        f"{settings.forecast_horizon_days} days",
        f"at least {settings.forecast_min_history_days} days",
        f"lead time of {settings.inventory_lead_time_days} days",
        f"safety stock of {settings.safety_stock_days} days",
        f"times {settings.inventory_lead_time_days + settings.safety_stock_days} days",
        f"{settings.route_max_stops} stops",
        f"{settings.route_solver_time_seconds} seconds",
        f"{settings.approval_timeout_hours} hours",
        f"{settings.forecast_max_products} products",
    ]
    missing = [phrase for phrase in expected_phrases if phrase not in internal_text]
    assert missing == [], f"internal-operating-rules.json is out of date for: {missing}"
