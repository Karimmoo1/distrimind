"""Execution state transitions and live event publication."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.chat.enums import (
    AgentSlug,
    ChatMode,
    ExecutionEventType,
    ExecutionStatus,
)
from app.chat.events import ExecutionEventBus
from app.chat.schemas import ConversationCreate, SendMessageRequest
from app.chat.service import ChatService

pytestmark = pytest.mark.asyncio


def _principal() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        email="agent@distrimin.local",
        role=RoleName.MANAGER,
    )


async def test_record_event_marks_execution_terminal_and_publishes(session: AsyncSession) -> None:
    bus = ExecutionEventBus()
    service = ChatService(session, bus)
    principal = _principal()
    conversation = await service.create_conversation(
        principal,
        ConversationCreate(title="Routing", mode=ChatMode.DIRECT, agent_slug=AgentSlug.ROUTING),
    )
    _, execution = await service.send_message(
        conversation.id,
        principal,
        SendMessageRequest(content="Plan tomorrow's deliveries"),
    )

    queue = bus.subscribe(execution.id)
    await service.record_event(
        execution.id,
        ExecutionEventType.AGENT_UPDATE,
        {"agent": "routing", "step": "started"},
        status=ExecutionStatus.RUNNING,
    )
    live = await queue.get()
    assert live["event_type"] == ExecutionEventType.AGENT_UPDATE.value

    await service.record_event(
        execution.id,
        ExecutionEventType.COMPLETED,
        {"summary": "3 routes proposed"},
        result={"routes": 3},
    )
    completed = await queue.get()
    assert completed["event_type"] == ExecutionEventType.COMPLETED.value

    stored, events = await service.get_execution(execution.id, principal)
    assert stored.status == ExecutionStatus.COMPLETED.value
    assert stored.result_payload == {"routes": 3}
    assert stored.started_at is not None
    assert stored.finished_at is not None
    assert [event.sequence for event in events] == [0, 1, 2, 3]
    assert bus.subscriber_count(execution.id) == 1
    bus.unsubscribe(execution.id, queue)
    assert bus.subscriber_count(execution.id) == 0
