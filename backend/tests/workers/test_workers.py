"""Unit coverage for Celery dispatch, task metrics and maintenance sweeps."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.approvals.enums import ApprovalStatus
from app.approvals.models import AgentExecution, ApprovalRequest
from app.auth.enums import RoleName
from app.chat.enums import ChatMode, ExecutionEventType, ExecutionStatus
from app.chat.models import Conversation
from app.core.config import get_settings
from app.db.base import utcnow
from app.observability.metrics import TASKS_SUCCEEDED
from app.workers import tasks
from app.workers.celery_app import celery_app
from app.workers.dispatch import (
    CeleryExecutionDispatcher,
    InlineExecutionDispatcher,
    get_execution_dispatcher,
)
from tests.conftest import make_user


def test_dispatcher_selection_and_celery_routes() -> None:
    settings = get_settings()
    inline = settings.model_copy(update={"celery_task_always_eager": True})
    broker = settings.model_copy(update={"celery_task_always_eager": False})

    assert isinstance(get_execution_dispatcher(inline, object()), InlineExecutionDispatcher)
    assert isinstance(
        get_execution_dispatcher(broker, object()), CeleryExecutionDispatcher
    )
    assert celery_app.conf.task_routes["app.workers.tasks.run_execution"]["queue"] == (
        "orchestration"
    )
    assert celery_app.conf.task_routes["app.workers.tasks.ingest_knowledge_base"][
        "queue"
    ] == "ingestion"
    assert "failed-execution-sweep" in celery_app.conf.beat_schedule


async def test_prometheus_endpoint_exposes_observability_metrics(client: Any) -> None:
    response = await client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    assert "distribmin_http_requests_total" in body
    assert "distribmin_agent_execution_duration_seconds" in body
    assert "distribmin_database_healthy" in body
    assert "distribmin_redis_healthy" in body


def test_tracked_task_increments_success_metric() -> None:
    before = TASKS_SUCCEEDED.labels("unit_test_task")._value.get()

    @tasks.tracked_task("unit_test_task")
    def sample() -> dict[str, str]:
        return {"ok": "yes"}

    assert sample() == {"ok": "yes"}
    assert TASKS_SUCCEEDED.labels("unit_test_task")._value.get() == before + 1


@pytest.mark.asyncio
async def test_stale_execution_sweep_expires_approval_and_marks_failure(
    session: Any,
    seeded: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = await make_user(
        session, seeded, RoleName.MANAGER, "sweep-manager@example.invalid"
    )
    conversation = Conversation(
        user_id=manager.id,
        title="Stale execution",
        mode=ChatMode.AUTOMATIC.value,
    )
    session.add(conversation)
    await session.flush()
    stale_time = utcnow() - timedelta(hours=get_settings().approval_timeout_hours + 2)
    execution = AgentExecution(
        conversation_id=conversation.id,
        user_id=manager.id,
        status=ExecutionStatus.RUNNING.value,
        mode=ChatMode.AUTOMATIC.value,
        checkpoint_thread_id=f"conversation:{conversation.id}",
        request_payload={"content": "reorder stock", "scope": {}},
        updated_at=stale_time,
    )
    session.add(execution)
    await session.flush()
    approval = ApprovalRequest(
        execution_id=execution.id,
        conversation_id=conversation.id,
        operation_type="reorder",
        payload={"actions": []},
        payload_hash="0" * 64,
        status=ApprovalStatus.PENDING.value,
        requested_by=manager.id,
        created_at=stale_time,
    )
    session.add(approval)
    await session.commit()

    factory = async_sessionmaker(
        bind=session.bind, expire_on_commit=False, autoflush=False
    )
    monkeypatch.setattr(tasks, "get_session_factory", lambda: factory)

    result = await tasks.sweep_stale_executions_async()
    assert result == {"swept": 1}

    await session.refresh(execution)
    await session.refresh(approval)
    assert execution.status == ExecutionStatus.FAILED.value
    assert execution.finished_at is not None
    assert approval.status == ApprovalStatus.EXPIRED.value
    events = await tasks.ChatService(session).replay_events(execution.id)
    assert any(event.event_type == ExecutionEventType.ERROR.value for event in events)
