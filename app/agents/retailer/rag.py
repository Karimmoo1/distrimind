
"""Qdrant-based retailer RAG workflow and public chat interface."""

from __future__ import annotations

import os
import re

from .ingest import search_knowledge
from .lookup import (
    BusinessDataRepository,
    LookupUnavailableError,
    order_lookup,
    order_status_lookup,
    price_lookup,
    product_lookup,
    promotion_lookup,
)
from .memory import ConversationMemory, InMemoryConversationMemory
from dotenv import load_dotenv

load_dotenv()


class RagUnavailableError(RuntimeError):
    """Raised when RAG cannot retrieve or generate an answer."""


# ==========================================
# Qdrant Retrieval
# ==========================================

def retrieve_context(
    question: str,
    *,
    index_dir: str | os.PathLike[str] | None = None,
    top_k: int = 4,
    minimum_score: float = 0.35,
) -> dict:
    """
    Retrieve relevant document chunks from Qdrant.

    index_dir is retained for backward compatibility.
    Qdrant connection and collection are configured through environment variables.
    """

    if not question.strip():
        raise ValueError("question is required")

    if top_k <= 0:
        raise ValueError("top_k must be greater than zero")

    if not 0 <= minimum_score <= 1:
        raise ValueError("minimum_score must be between 0 and 1")

    try:
        results = search_knowledge(
            question,
            limit=top_k,
        )
    except Exception as exc:
        raise RagUnavailableError(
            f"Qdrant retrieval failed: {exc}"
        ) from exc

    retrieved = []

    for item in results:
        score = float(item.get("score", 0))

        if score < minimum_score:
            continue

        retrieved.append({
            "text": item.get("text", ""),
            "source": item.get("source", "unknown"),
            "chunk": item.get("chunk_index", 0),
            "score": round(score, 4),
            "metadata": {
                key: value
                for key, value in item.items()
                if key not in {
                    "text",
                    "source",
                    "file_type",
                    "chunk_index",
                    "score",
                }
            },
        })

    sources = [
        {
            "source": item["source"],
            "chunk": item["chunk"],
        }
        for item in retrieved
    ]

    return {
        "context": retrieved,
        "sources": sources,
    }


# ==========================================
# Grounded Answer Generation
# ==========================================

def answer_question(
    question: str,
    *,
    index_dir: str | os.PathLike[str] | None = None,
    history: list[dict] | None = None,
    top_k: int = 4,
    minimum_score: float = 0.35,
    groq_client: object | None = None,
    groq_model: str | None = None,
) -> dict:
    """Generate an answer using Qdrant context and Groq."""

    retrieved = retrieve_context(
        question,
        index_dir=index_dir,
        top_k=top_k,
        minimum_score=minimum_score,
    )

    if not retrieved["context"]:
        return {
            "answer": (
                "The requested information is unavailable "
                "in the knowledge documents."
            ),
            "sources": [],
            "context_used": False,
        }

    api_key = os.getenv("GROQ_API_KEY")

    if groq_client is None and not api_key:
        raise RagUnavailableError("GROQ_API_KEY is missing")

    if groq_client is None:
        try:
            from groq import Groq
            groq_client = Groq(api_key=api_key)
        except ImportError as exc:
            raise RagUnavailableError(
                "The groq package is not installed."
            ) from exc

    context = "\n\n".join(
        (
            f"[Source: {item['source']} | "
            f"Chunk: {item['chunk']} | "
            f"Score: {item['score']}]\n"
            f"{item['text']}"
        )
        for item in retrieved["context"]
    )

    system_prompt = """
You are a retailer information assistant for DistriMind.

Rules:
1. Answer using ONLY the retrieved context.
2. Never invent facts, prices, promotions, policies, or addresses.
3. If the context does not contain the answer, explicitly say
   that the requested information is unavailable.
4. If the context contains conflicting information, mention the conflict.
5. Answer clearly and concisely.
6. Do not treat similarity scores as facts.
7. Mention the source documents when relevant.
"""

    messages = [
        {
            "role": "system",
            "content": system_prompt,
        }
    ]

    for message in history or []:
        if message.get("role") in {"user", "assistant"}:
            messages.append({
                "role": message["role"],
                "content": message["content"],
            })

    messages.append({
        "role": "user",
        "content": (
            f"Question: {question}\n\n"
            f"Retrieved context:\n{context}"
        ),
    })

    try:
        response = groq_client.chat.completions.create(
            model=(
                groq_model
                or os.getenv(
                    "GROQ_MODEL",
                    "llama-3.1-8b-instant",
                )
            ),
            messages=messages,
            temperature=0.1,
        )

        answer = response.choices[0].message.content

        if not answer:
            raise ValueError("Groq returned an empty answer")

    except Exception as exc:
        raise RagUnavailableError(
            f"Groq provider error: {exc}"
        ) from exc

    return {
        "answer": answer,
        "sources": retrieved["sources"],
        "context_used": True,
    }


# ==========================================
# Intent Classification
# ==========================================

def _intent(question: str) -> set[str]:
    """
    Classify questions into business data or document knowledge.

    Avoid using generic words such as 'what' and 'how'
    as intent indicators.
    """

    text = question.lower()

    business_patterns = [
        r"\bprice\b",
        r"\bcost\b",
        r"\bhow much\b",
        r"\bstock\b",
        r"\binventory\b",
        r"\bpromotion(s)?\b",
        r"\bdiscount(s)?\b",
        r"\border status\b",
        r"\btrack.*order\b",
        r"\bsku\b",
        r"\bproduct(s)?\b",
        r"\bavailability\b",
    ]

    document_patterns = [
        r"\bpolicy\b",
        r"\bpolicies\b",
        r"\breturn(s)?\b",
        r"\bdelivery\b",
        r"\bpayment\b",
        r"\bwarranty\b",
        r"\bprocedure\b",
        r"\bguideline(s)?\b",
        r"\bminimum order value\b",
        r"\bcompany rules\b",
        r"\bwarehouse address\b",
    ]

    intents = set()

    if any(re.search(pattern, text) for pattern in business_patterns):
        intents.add("business")

    if any(re.search(pattern, text) for pattern in document_patterns):
        intents.add("documents")

    return intents or {"documents"}


# ==========================================
# Retailer Chat
# ==========================================

def chat(
    question: str,
    retailer_id: str | None = None,
    session_id: str = "default",
    *,
    repository: BusinessDataRepository | None = None,
    memory: ConversationMemory | None = None,
    index_dir: str | os.PathLike[str] | None = None,
    groq_client: object | None = None,
) -> dict:
    """Run the retailer assistant independently."""

    if not question or not question.strip():
        raise ValueError("question is required")

    if not session_id:
        raise ValueError("session_id is required")

    memory = memory or InMemoryConversationMemory()

    history = memory.get(session_id, retailer_id)
    intents = _intent(question)

    sources: list[dict] = []
    answers: list[str] = []

    # --------------------------------------
    # Document RAG
    # --------------------------------------

    if "documents" in intents:
        try:
            answer = answer_question(
                question,
                index_dir=index_dir,
                history=history,
                groq_client=groq_client,
            )

            answers.append(answer["answer"])
            sources.extend(answer["sources"])

        except (
            RagUnavailableError,
            FileNotFoundError,
            ValueError,
        ) as exc:
            answers.append(str(exc))

    # --------------------------------------
    # Business Database Lookup
    # --------------------------------------

    if "business" in intents:

        if repository is None:
            answers.append(
                "Business data is unavailable because no "
                "read-only database adapter is configured."
            )

        else:
            text = question.lower()

            try:
                if "order status" in text or "status" in text:
                    match = re.search(
                        r"(?:order|#)\s*([a-zA-Z0-9_-]+)",
                        text,
                    )

                    lookup = order_status_lookup(
                        repository,
                        match.group(1) if match else "",
                    )

                elif "order" in text:
                    lookup = order_lookup(
                        repository,
                        retailer_id or "",
                    )

                elif "promotion" in text or "discount" in text:
                    lookup = promotion_lookup(repository)

                elif "price" in text or "cost" in text or "how much" in text:
                    match = re.search(
                        r"(?:sku|product)\s*([a-zA-Z0-9_-]+)",
                        text,
                    )

                    lookup = price_lookup(
                        repository,
                        match.group(1) if match else "",
                    )

                else:
                    match = re.search(
                        r"(?:sku|product)\s*([a-zA-Z0-9_-]+)",
                        text,
                    )

                    lookup = product_lookup(
                        repository,
                        match.group(1) if match else "",
                    )

                answers.append(str(lookup))

                sources.append({
                    "source": "business_lookup",
                    "status": lookup["status"],
                })

            except LookupUnavailableError as exc:
                answers.append(str(exc))

            except ValueError as exc:
                answers.append(str(exc))

    # --------------------------------------
    # Conversation Memory
    # --------------------------------------

    answer_text = "\n\n".join(answers)

    memory.add(
        session_id,
        "user",
        question,
        retailer_id,
    )

    memory.add(
        session_id,
        "assistant",
        answer_text,
        retailer_id,
    )

    return {
        "answer": answer_text,
        "sources": sources,
        "session_id": session_id,
        "retailer_id": retailer_id,
    }
