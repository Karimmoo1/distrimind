"""PostgreSQL-backed LangGraph checkpoint access (no duplicate application schema)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import get_settings


@asynccontextmanager
async def checkpoint_saver() -> AsyncIterator[AsyncPostgresSaver]:
    """Open a saver for a single graph run; tables are created by Alembic revision 0002."""
    dsn = get_settings().checkpoint_database_url
    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        yield saver


def thread_id_for_conversation(conversation_id: object) -> str:
    return f"conversation:{conversation_id}"


def graph_config(conversation_id: object) -> dict[str, dict[str, str]]:
    return {"configurable": {"thread_id": thread_id_for_conversation(conversation_id)}}
