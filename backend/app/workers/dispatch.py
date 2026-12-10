"""Execution dispatch boundary: inline for local/eager mode, Celery in production."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends

from app.approvals.schemas import ApprovalDecision
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.orchestration.service import OrchestrationService, get_orchestration_service

logger = get_logger(__name__)


class ExecutionDispatcher(Protocol):
    async def run(self, execution_id: uuid.UUID) -> dict: ...

    async def resume(
        self,
        execution_id: uuid.UUID,
        *,
        decision: ApprovalDecision,
        reason: str | None,
        approver_id: uuid.UUID,
    ) -> dict: ...


@dataclass(frozen=True)
class InlineExecutionDispatcher:
    service: OrchestrationService

    async def run(self, execution_id: uuid.UUID) -> dict:
        return await self.service.start_execution(execution_id)

    async def resume(
        self,
        execution_id: uuid.UUID,
        *,
        decision: ApprovalDecision,
        reason: str | None,
        approver_id: uuid.UUID,
    ) -> dict:
        return await self.service.resume_execution(
            execution_id,
            decision=decision,
            reason=reason,
            approver_id=approver_id,
        )


@dataclass(frozen=True)
class CeleryExecutionDispatcher:
    settings: Settings

    def _send(self, name: str, args: list[object]) -> str:
        from app.workers.celery_app import celery_app

        result = celery_app.send_task(name, args=args)
        logger.info(
            "background task dispatched",
            extra={"task": name, "task_id": str(result.id)},
        )
        return str(result.id)

    async def run(self, execution_id: uuid.UUID) -> dict:
        task_id = self._send(
            "app.workers.tasks.run_execution", [str(execution_id)]
        )
        return {"execution_id": str(execution_id), "celery_task_id": task_id, "status": "queued"}

    async def resume(
        self,
        execution_id: uuid.UUID,
        *,
        decision: ApprovalDecision,
        reason: str | None,
        approver_id: uuid.UUID,
    ) -> dict:
        task_id = self._send(
            "app.workers.tasks.resume_execution",
            [str(execution_id), decision.value, reason, str(approver_id)],
        )
        return {"execution_id": str(execution_id), "celery_task_id": task_id, "status": "queued"}


def get_execution_dispatcher(
    settings: Settings | None = None,
    service: OrchestrationService | None = None,
) -> ExecutionDispatcher:
    config = settings or get_settings()
    if config.celery_task_always_eager:
        return InlineExecutionDispatcher(service or get_orchestration_service())
    return CeleryExecutionDispatcher(config)


def get_http_execution_dispatcher(
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[OrchestrationService, Depends(get_orchestration_service)],
) -> ExecutionDispatcher:
    """FastAPI-facing dependency so tests can override the orchestrator service."""
    return get_execution_dispatcher(settings, service)
