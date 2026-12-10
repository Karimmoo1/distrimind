"""Durable Celery tasks for orchestration, ingestion and maintenance."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import wraps
from typing import Any, ParamSpec, TypeVar

from celery import Task
from sqlalchemy import select, update

from app.approvals.enums import ApprovalStatus
from app.approvals.models import AgentExecution, ApprovalRequest, AuditLog
from app.approvals.schemas import ApprovalDecision
from app.chat.enums import AuditAction, ExecutionEventType, ExecutionStatus
from app.chat.service import ChatService
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.db.base import utcnow
from app.db.checkpoint import checkpoint_saver
from app.db.session import get_session_factory
from app.observability.metrics import TASKS_FAILED, TASKS_STARTED, TASKS_SUCCEEDED, TASK_DURATION
from app.orchestration.service import OrchestrationService
from scripts import seed_database, seed_knowledge_base
from app.workers.celery_app import celery_app

logger = get_logger(__name__)

P = ParamSpec("P")
R = TypeVar("R")


def run_async(coro: Awaitable[R]) -> R:
    """Celery workers are synchronous; each task owns a fresh event loop."""
    return asyncio.run(coro)


def tracked_task(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Count and time task outcomes without swallowing retry exceptions."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            TASKS_STARTED.labels(name).inc()
            import time

            started = time.perf_counter()
            try:
                result = func(*args, **kwargs)
            except Exception:
                TASKS_FAILED.labels(name).inc()
                TASK_DURATION.labels(name).observe(time.perf_counter() - started)
                raise
            TASKS_SUCCEEDED.labels(name).inc()
            TASK_DURATION.labels(name).observe(time.perf_counter() - started)
            return result

        return wrapper

    return decorator


async def _terminal_or_none(execution_id: uuid.UUID) -> dict[str, Any] | None:
    service = OrchestrationService()
    status = await service.execution_status(execution_id)
    if ExecutionStatus(status["status"]).is_terminal:
        return status
    return None


@celery_app.task(bind=True, name="app.workers.tasks.run_execution")
@tracked_task("run_execution")
def run_execution(self: Task, execution_id: str) -> dict[str, Any]:
    """Execute a queued workflow with checkpoint persistence across restarts."""
    identifier = uuid.UUID(execution_id)
    self.update_state(state="STARTED", meta={"execution_id": execution_id})

    async def work() -> dict[str, Any]:
        existing = await _terminal_or_none(identifier)
        if existing is not None:
            return existing
        async with checkpoint_saver() as saver:
            return await OrchestrationService(checkpointer=saver).start_execution(identifier)

    try:
        return run_async(work())
    except AppError:
        raise
    except Exception as exc:
        logger.exception("run_execution failed", extra={"execution_id": execution_id})
        raise self.retry(exc=exc, countdown=5)


@celery_app.task(bind=True, name="app.workers.tasks.resume_execution")
@tracked_task("resume_execution")
def resume_execution(
    self: Task,
    execution_id: str,
    decision: str,
    reason: str | None,
    approver_id: str,
) -> dict[str, Any]:
    """Resume a checkpointed workflow after a manager decision."""
    identifier = uuid.UUID(execution_id)
    approver = uuid.UUID(approver_id)
    parsed_decision = ApprovalDecision(decision)

    async def work() -> dict[str, Any]:
        existing = await _terminal_or_none(identifier)
        if existing is not None:
            return existing
        async with checkpoint_saver() as saver:
            return await OrchestrationService(checkpointer=saver).resume_execution(
                identifier,
                decision=parsed_decision,
                reason=reason,
                approver_id=approver,
            )

    try:
        return run_async(work())
    except AppError:
        raise
    except Exception as exc:
        logger.exception("resume_execution failed", extra={"execution_id": execution_id})
        raise self.retry(exc=exc, countdown=5)


@celery_app.task(bind=True, name="app.workers.tasks.ingest_knowledge_base")
@tracked_task("ingest_knowledge_base")
def ingest_knowledge_base(self: Task, recreate: bool = False, document_dirs: list[str] | None = None) -> int:
    """Ingest the knowledge documents (backend/knowledge, or the given folders) into Qdrant."""
    settings = get_settings()

    async def work() -> int:
        if document_dirs:
            documents = [
                document
                for directory in document_dirs
                for document in seed_knowledge_base.load_knowledge_documents(directory)
            ]
        else:
            documents = seed_knowledge_base.load_knowledge_documents()
        return await seed_knowledge_base.ingest(settings, documents, recreate=recreate)

    try:
        return run_async(work())
    except Exception as exc:
        logger.exception("knowledge base ingestion failed")
        raise self.retry(exc=exc, countdown=10)


@celery_app.task(bind=True, name="app.workers.tasks.generate_synthetic_data")
@tracked_task("generate_synthetic_data")
def generate_synthetic_data(self: Task, mode: str = "demo") -> dict[str, Any]:
    """Regenerate deterministic demo data as a maintenance job."""

    async def work() -> dict[str, Any]:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        factory = get_session_factory()
        assert isinstance(factory, async_sessionmaker)
        async with factory() as session:
            return await seed_database.seed_demo(session, minimal=mode == "minimal")

    try:
        return run_async(work())
    except Exception as exc:
        logger.exception("synthetic data generation failed", extra={"mode": mode})
        raise self.retry(exc=exc, countdown=10)


async def sweep_stale_executions_async() -> dict[str, int]:
    """Fail executions that were interrupted and never resumed."""
    settings = get_settings()
    cutoff = utcnow() - timedelta(hours=settings.approval_timeout_hours)
    factory = get_session_factory()
    swept = 0
    async with factory() as session:
        stale = await session.scalars(
            select(AgentExecution).where(
                AgentExecution.status.in_(
                    [
                        ExecutionStatus.RUNNING.value,
                        ExecutionStatus.AWAITING_APPROVAL.value,
                    ]
                ),
                AgentExecution.updated_at < cutoff,
            )
        )
        for execution in stale:
            approval = await session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.execution_id == execution.id,
                    ApprovalRequest.status == ApprovalStatus.PENDING.value,
                )
            )
            if approval is not None:
                approval.status = ApprovalStatus.EXPIRED.value
                approval.reason = "Approval window expired"
            await session.execute(
                update(AgentExecution)
                .where(AgentExecution.id == execution.id)
                .values(
                    status=ExecutionStatus.FAILED.value,
                    error_message="Execution timed out before completion",
                    finished_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            await ChatService(session).record_event(
                execution.id,
                ExecutionEventType.ERROR,
                {"stage": "timeout", "execution_id": str(execution.id)},
                error="Execution timed out before completion",
            )
            session.add(
                AuditLog(
                    actor_user_id=execution.user_id,
                    action=AuditAction.EXECUTION_FAILED.value,
                    resource_type="execution",
                    resource_id=str(execution.id),
                    details={"reason": "timeout"},
                )
            )
            swept += 1
        await session.commit()
    return {"swept": swept}


@celery_app.task(name="app.workers.tasks.sweep_stale_executions")
@tracked_task("sweep_stale_executions")
def sweep_stale_executions() -> dict[str, int]:
    """Celery wrapper around the async maintenance sweep."""
    return run_async(sweep_stale_executions_async())
