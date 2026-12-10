"""Serializable LangGraph state and Principal reconstruction.

The checkpointer must be able to serialize every field, so the Principal is stored
as the permission snapshot captured by ChatService rather than as a live object.
"""

from __future__ import annotations

import uuid
from typing import Any, TypedDict

from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.core.errors import ValidationError


class OrchestratorState(TypedDict, total=False):
    conversation_id: str
    execution_id: str
    thread_id: str
    user_message: str
    principal: dict[str, Any]
    mode: str
    selected_agent: str | None
    metadata: dict[str, str]
    intent: list[str]
    agent_results: list[dict[str, Any]]
    proposed_actions: list[dict[str, Any]]
    approval: dict[str, Any] | None
    final_answer: str
    errors: list[str]
    trace_id: str


def principal_from_state(snapshot: dict[str, Any]) -> Principal:
    """Rebuild a Principal from the immutable enqueue-time permission snapshot."""
    try:
        return Principal(
            user_id=uuid.UUID(str(snapshot["principal_user_id"])),
            email=str(snapshot.get("email", "")),
            role=RoleName(str(snapshot["role"])),
            retailer_id=(
                uuid.UUID(str(snapshot["retailer_id"])) if snapshot.get("retailer_id") else None
            ),
            assigned_retailer_ids=frozenset(
                uuid.UUID(str(item)) for item in snapshot.get("retailer_ids", [])
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationError("Stored execution permissions are invalid") from exc


def new_state(
    *,
    conversation_id: uuid.UUID,
    execution_id: uuid.UUID,
    thread_id: str,
    user_message: str,
    principal: dict[str, Any],
    mode: str,
    selected_agent: str | None,
    metadata: dict[str, str],
    trace_id: str,
) -> OrchestratorState:
    return {
        "conversation_id": str(conversation_id),
        "execution_id": str(execution_id),
        "thread_id": thread_id,
        "user_message": user_message,
        "principal": principal,
        "mode": mode,
        "selected_agent": selected_agent,
        "metadata": metadata,
        "intent": [],
        "agent_results": [],
        "proposed_actions": [],
        "approval": None,
        "final_answer": "",
        "errors": [],
        "trace_id": trace_id,
    }
