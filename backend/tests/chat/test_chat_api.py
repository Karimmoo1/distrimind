"""HTTP-level coverage for conversation ownership, messaging and SSE replay."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.approvals.models import AuditLog
from app.auth.enums import RoleName
from app.auth.models import Role
from app.chat import router as chat_router
from app.chat.enums import ExecutionEventType, ExecutionStatus
from app.core.config import get_settings
from tests.conftest import auth_headers, make_user

pytestmark = pytest.mark.asyncio


async def _conversation(client: AsyncClient, headers: dict[str, str], **overrides: object) -> dict:
    payload = {"title": "Demand planning", "mode": "automatic", **overrides}
    response = await client.post(
        "/api/v1/chat/conversations", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_conversation_crud_and_ownership(
    client: AsyncClient, session: AsyncSession, seeded: dict[RoleName, Role]
) -> None:
    first = await make_user(session, seeded, RoleName.RETAILER, "chat-owner@distrimin.local")
    second = await make_user(session, seeded, RoleName.RETAILER, "chat-other@distrimin.local")
    await session.commit()
    first_headers = await auth_headers(client, first.email)
    second_headers = await auth_headers(client, second.email)

    conversation = await _conversation(client, first_headers)
    conversation_id = conversation["id"]
    assert conversation["title"] == "Demand planning"
    assert conversation["mode"] == "automatic"

    listing = await client.get("/api/v1/chat/conversations", headers=first_headers)
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] == 1

    renamed = await client.patch(
        f"/api/v1/chat/conversations/{conversation_id}",
        json={"title": "Renamed plan"},
        headers=first_headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["title"] == "Renamed plan"

    denied = await client.get(
        f"/api/v1/chat/conversations/{conversation_id}", headers=second_headers
    )
    assert denied.status_code == 404  # do not disclose other users' conversations

    deleted = await client.delete(
        f"/api/v1/chat/conversations/{conversation_id}", headers=first_headers
    )
    assert deleted.status_code == 200
    missing = await client.get(
        f"/api/v1/chat/conversations/{conversation_id}", headers=first_headers
    )
    assert missing.status_code == 404


async def test_send_message_records_scope_events_and_audit(
    client: AsyncClient, session: AsyncSession, seeded: dict[RoleName, Role]
) -> None:
    user = await make_user(session, seeded, RoleName.RETAILER, "chat-sender@distrimin.local")
    await session.commit()
    headers = await auth_headers(client, user.email)
    conversation = await _conversation(
        client, headers, mode="direct", agent_slug="retailer"
    )

    response = await client.post(
        f"/api/v1/chat/conversations/{conversation['id']}/messages",
        json={"content": "What did we order last month?"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["message"]["role"] == "user"
    execution = data["execution"]
    assert execution["status"] == ExecutionStatus.QUEUED.value
    assert execution["mode"] == "direct"
    assert execution["agent_slug"] == "retailer"
    assert execution["checkpoint_thread_id"] == f"conversation:{conversation['id']}"
    scope = execution["request_payload"]["scope"]
    assert scope["role"] == RoleName.RETAILER.value
    assert scope["scope"] == "own"
    assert scope["principal_user_id"] == str(user.id)

    history = await client.get(
        f"/api/v1/chat/conversations/{conversation['id']}/messages", headers=headers
    )
    assert history.status_code == 200
    assert len(history.json()["data"]) == 1

    detail = await client.get(
        f"/api/v1/chat/executions/{execution['id']}", headers=headers
    )
    assert detail.status_code == 200
    assert [event["event_type"] for event in detail.json()["data"]["events"]] == [
        ExecutionEventType.MESSAGE_QUEUED.value,
        ExecutionEventType.STATUS.value,
    ]

    audit_count = await session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.actor_user_id == user.id)
    )
    assert audit_count == 2  # conversation.created + message.sent

    cross_user = await make_user(session, seeded, RoleName.MANAGER, "chat-auditor@distrimin.local")
    await session.commit()
    other_headers = await auth_headers(client, cross_user.email)
    denied = await client.get(
        f"/api/v1/chat/executions/{execution['id']}", headers=other_headers
    )
    assert denied.status_code == 404


async def test_direct_mode_requires_agent(client: AsyncClient, seeded: dict[RoleName, Role], session: AsyncSession) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "chat-validator@distrimin.local")
    await session.commit()
    headers = await auth_headers(client, user.email)
    response = await client.post(
        "/api/v1/chat/conversations",
        json={"title": "Invalid", "mode": "direct"},
        headers=headers,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_sse_stream_replays_persisted_events(
    client: AsyncClient,
    session: AsyncSession,
    seeded: dict[RoleName, Role],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = await make_user(session, seeded, RoleName.MANAGER, "chat-stream@distrimin.local")
    await session.commit()
    headers = await auth_headers(client, user.email)
    conversation = await _conversation(client, headers)

    factory = async_sessionmaker(bind=session.bind, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(chat_router, "get_session_factory", lambda: factory)
    monkeypatch.setattr(get_settings(), "chat_stream_heartbeat_seconds", 1)

    async with client.stream(
        "POST",
        f"/api/v1/chat/conversations/{conversation['id']}/stream?snapshot=true",
        json={"content": "Forecast next month"},
        headers=headers,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")

        async def collect(count: int) -> list[str]:
            lines: list[str] = []
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    lines.append(line.split(":", 1)[1].strip())
                    if len(lines) == count:
                        break
            return lines

        events = await asyncio.wait_for(collect(3), timeout=5)
    assert events == ["status", ExecutionEventType.MESSAGE_QUEUED.value, ExecutionEventType.STATUS.value]
