"""Execution lifecycle wrapper around the compiled LangGraph orchestrator."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.models import AgentExecution, ApprovalRequest, AuditLog
from app.approvals.schemas import ApprovalDecision
from app.chat.enums import AuditAction, ExecutionEventType, ExecutionStatus
from app.chat.service import ChatService
from app.core.errors import ConflictError, ResourceNotFoundError, ValidationError
from app.core.logging import get_logger
from app.db.checkpoint import checkpoint_saver, graph_config
from app.orchestration.dependencies import OrchestrationDependencies, get_orchestration_dependencies
from app.orchestration.graph import build_orchestrator_graph
from app.orchestration.state import new_state

logger = get_logger(__name__)

ACTIVE_STATUSES = {
    ExecutionStatus.QUEUED.value,
    ExecutionStatus.RUNNING.value,
    ExecutionStatus.AWAITING_APPROVAL.value,
}


class OrchestrationService:
    def __init__(
        self,
        deps: OrchestrationDependencies | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
    ) -> None:
        self.deps = deps or get_orchestration_dependencies()
        self.checkpointer = checkpointer or self.deps.checkpointer

    @asynccontextmanager
    async def _saver(self) -> AsyncIterator[BaseCheckpointSaver[Any]]:
        if self.checkpointer is not None:
            yield self.checkpointer
            return
        async with checkpoint_saver() as saver:
            yield saver

    async def _load_execution(
        self, session: AsyncSession, execution_id: uuid.UUID
    ) -> AgentExecution:
        execution = await session.get(AgentExecution, execution_id)
        if execution is None:
            raise ResourceNotFoundError("Execution not found")
        return execution

    async def _record_failure(self, execution: AgentExecution, exc: Exception) -> None:
        logger.exception(
            "orchestration failed",
            extra={"execution_id": str(execution.id), "type": type(exc).__name__},
        )
        try:
            async with self.deps.session_factory() as session:
                await ChatService(session, self.deps.event_bus).record_event(
                    execution.id,
                    ExecutionEventType.ERROR,
                    {"stage": "orchestrator", "error": str(exc)},
                    error=str(exc),
                )
                session.add(
                    AuditLog(
                        actor_user_id=execution.user_id,
                        action=AuditAction.EXECUTION_FAILED.value,
                        resource_type="execution",
                        resource_id=str(execution.id),
                        details={"error": str(exc)[:500]},
                    )
                )
                await session.commit()
        except Exception:  # already logged; never mask the original failure
            logger.exception("failed to persist orchestration failure")

    async def start_execution(self, execution_id: uuid.UUID) -> dict[str, Any]:
        async with self.deps.session_factory() as session:
            execution = await self._load_execution(session, execution_id)
            if execution.status != ExecutionStatus.QUEUED.value:
                raise ConflictError(
                    f"Execution is already {execution.status}",
                    details={"execution_id": str(execution_id)},
                )
            conflicting = await session.scalar(
                select(AgentExecution.id).where(
                    AgentExecution.conversation_id == execution.conversation_id,
                    AgentExecution.id != execution.id,
                    AgentExecution.status.in_(sorted(ACTIVE_STATUSES)),
                )
            )
            if conflicting is not None:
                raise ConflictError(
                    "Another execution is already active in this conversation",
                    details={"execution_id": str(conflicting)},
                )
            payload = dict(execution.request_payload)
            scope = payload.get("scope")
            if not isinstance(scope, dict):
                raise ValidationError("Execution is missing its permission snapshot")
            state = new_state(
                conversation_id=execution.conversation_id,
                execution_id=execution.id,
                thread_id=execution.checkpoint_thread_id,
                user_message=str(payload.get("content", "")),
                principal=scope,
                mode=str(payload.get("mode", "automatic")),
                selected_agent=payload.get("agent_slug"),
                metadata={
                    key: str(value)
                    for key, value in dict(payload.get("metadata", {})).items()
                },
                trace_id=str(execution.id),
            )
            conversation_id = execution.conversation_id

        try:
            async with self._saver() as saver:
                graph = build_orchestrator_graph(self.deps, saver)
                await graph.ainvoke(state, config=graph_config(conversation_id))
        except Exception as exc:
            await self._record_failure(
                await self._reload_execution(execution_id), exc
            )
            raise
        return await self.execution_status(execution_id)

    async def _reload_execution(self, execution_id: uuid.UUID) -> AgentExecution:
        async with self.deps.session_factory() as session:
            return await self._load_execution(session, execution_id)

    async def resume_execution(
        self,
        execution_id: uuid.UUID,
        *,
        decision: ApprovalDecision,
        reason: str | None,
        approver_id: uuid.UUID,
    ) -> dict[str, Any]:
        async with self.deps.session_factory() as session:
            execution = await self._load_execution(session, execution_id)
            if execution.status != ExecutionStatus.AWAITING_APPROVAL.value:
                raise ConflictError("Execution is not awaiting approval")
            approval = await session.scalar(
                select(ApprovalRequest).where(
                    ApprovalRequest.execution_id == execution.id,
                    ApprovalRequest.status == decision.value,
                )
            )
            if approval is None:
                raise ConflictError("Decision has not been persisted for this execution")
            approval_id = approval.id
            conversation_id = execution.conversation_id

        resume_value = {
            "approval_id": str(approval_id),
            "decision": decision.value,
            "reason": reason,
            "approver_id": str(approver_id),
        }
        try:
            async with self._saver() as saver:
                graph = build_orchestrator_graph(self.deps, saver)
                await graph.ainvoke(
                    Command(resume=resume_value),
                    config=graph_config(conversation_id),
                )
        except Exception as exc:
            await self._record_failure(await self._reload_execution(execution_id), exc)
            raise
        return await self.execution_status(execution_id)

    async def execution_status(self, execution_id: uuid.UUID) -> dict[str, Any]:
        async with self.deps.session_factory() as session:
            execution = await self._load_execution(session, execution_id)
            approval = await session.scalar(
                select(ApprovalRequest)
                .where(ApprovalRequest.execution_id == execution.id)
                .order_by(ApprovalRequest.created_at.desc())
            )
            return {
                "execution_id": str(execution.id),
                "conversation_id": str(execution.conversation_id),
                "status": execution.status,
                "result": execution.result_payload,
                "error": execution.error_message,
                "approval_id": str(approval.id) if approval else None,
                "approval_status": approval.status if approval else None,
            }


def get_orchestration_service() -> OrchestrationService:
    return OrchestrationService()
