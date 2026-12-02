"""Lightweight in-memory conversation history for the retailer assistant."""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Protocol


class ConversationMemory(Protocol):
    def add(self, session_id: str, role: str, content: str, retailer_id: str | None = None) -> dict: ...

    def get(self, session_id: str, retailer_id: str | None = None) -> list[dict]: ...

    def clear(self, session_id: str, retailer_id: str | None = None) -> None: ...


class InMemoryConversationMemory:
    """Recent history isolated by retailer and session; it does not persist on restart."""

    def __init__(self, max_messages: int = 20):
        if max_messages <= 0:
            raise ValueError("max_messages must be greater than zero")
        self.max_messages = max_messages
        self._messages: dict[tuple[str, str], list[dict]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(session_id: str, retailer_id: str | None) -> tuple[str, str]:
        if not session_id:
            raise ValueError("session_id is required")
        return (retailer_id or "anonymous", session_id)

    def add(
        self,
        session_id: str,
        role: str,
        content: str,
        retailer_id: str | None = None,
    ) -> dict:
        if role not in {"user", "assistant", "system"}:
            raise ValueError("role must be 'user', 'assistant', or 'system'")
        if not content:
            raise ValueError("content cannot be empty")
        message = {
            "role": role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            key = self._key(session_id, retailer_id)
            messages = self._messages.setdefault(key, [])
            messages.append(message)
            del messages[:-self.max_messages]
        return message

    def get(self, session_id: str, retailer_id: str | None = None) -> list[dict]:
        with self._lock:
            key = self._key(session_id, retailer_id)
            return [dict(message) for message in self._messages.get(key, [])]

    def clear(self, session_id: str, retailer_id: str | None = None) -> None:
        with self._lock:
            self._messages.pop(self._key(session_id, retailer_id), None)


def add_message(memory: ConversationMemory, session_id: str, role: str, content: str, retailer_id: str | None = None) -> dict:
    return memory.add(session_id, role, content, retailer_id)


def get_history(memory: ConversationMemory, session_id: str, retailer_id: str | None = None) -> list[dict]:
    return memory.get(session_id, retailer_id)


def clear_history(memory: ConversationMemory, session_id: str, retailer_id: str | None = None) -> None:
    memory.clear(session_id, retailer_id)
