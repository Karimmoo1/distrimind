"""Manager-only approval inbox and decision APIs."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.approvals.enums import ApprovalStatus
from app.approvals.schemas import ApprovalDecision, ApprovalDecisionRequest
from app.approvals.service import ApprovalService, approval_result
from app.auth.dependencies import ManagerPrincipal, Principal
from app.chat.enums import ExecutionStatus
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.responses import paginated, success
from app.db.session import get_session
from app.orchestration.service import OrchestrationService, get_orchestration_service
from app.workers.dispatch import ExecutionDispatcher, get_http_execution_dispatcher
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/approvals", tags=["approvals"])
logger = get_logger(__name__)


def get_approval_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApprovalService:
    return ApprovalService(session, settings)


@router.get("", response_model=dict)
async def list_approvals(
    request: Request,
    principal: ManagerPrincipal,
    service: Annotated[ApprovalService, Depends(get_approval_service)],
    status: ApprovalStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    approvals, total = await service.list_approvals(
        principal, status=status, limit=limit, offset=offset
    )
    settings = get_settings()
    return paginated(
        request,
        [approval_result(item, settings).model_dump(mode="json") for item in approvals],
        total=total,
        page=(offset // limit) + 1,
        page_size=limit,
    )


@router.get("/{approval_id}", response_model=dict)
async def get_approval(
    request: Request,
    approval_id: uuid.UUID,
    principal: ManagerPrincipal,
    service: Annotated[ApprovalService, Depends(get_approval_service)],
) -> dict:
    approval = await service.get_approval(approval_id, principal)
    return success(
        request,
        approval_result(approval, service.settings).model_dump(mode="json"),
    )


async def _decide(
    request: Request,
    approval_id: uuid.UUID,
    decision: ApprovalDecision,
    reason: str | None,
    principal: Principal,
    service: ApprovalService,
    orchestrator: OrchestrationService,
    dispatcher: ExecutionDispatcher,
) -> dict:
    approval = await service.decide(
        approval_id, decision=decision, reason=reason, approver=principal
    )
    current = await orchestrator.execution_status(approval.execution_id)
    if ExecutionStatus(current["status"]).is_terminal:
        # Replaying a completed decision is safe; never restart a terminal graph.
        execution = current
    else:
        execution = await dispatcher.resume(
            approval.execution_id,
            decision=decision,
            reason=approval.reason,
            approver_id=principal.user_id,
        )
    logger.info(
        "approval decision applied",
        extra={"approval_id": str(approval_id), "decision": decision.value},
    )
    return success(
        request,
        {
            "approval": approval_result(
                await service.get_approval(approval_id, principal), service.settings
            ).model_dump(mode="json"),
            "execution": execution,
        },
    )


@router.post("/{approval_id}/approve", response_model=dict)
async def approve(
    request: Request,
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    principal: ManagerPrincipal,
    service: Annotated[ApprovalService, Depends(get_approval_service)],
    orchestrator: Annotated[OrchestrationService, Depends(get_orchestration_service)],
    dispatcher: Annotated[ExecutionDispatcher, Depends(get_http_execution_dispatcher)],
) -> dict:
    return await _decide(
        request,
        approval_id,
        ApprovalDecision.APPROVED,
        payload.reason,
        principal,
        service,
        orchestrator,
        dispatcher,
    )


@router.post("/{approval_id}/reject", response_model=dict)
async def reject(
    request: Request,
    approval_id: uuid.UUID,
    payload: ApprovalDecisionRequest,
    principal: ManagerPrincipal,
    service: Annotated[ApprovalService, Depends(get_approval_service)],
    orchestrator: Annotated[OrchestrationService, Depends(get_orchestration_service)],
    dispatcher: Annotated[ExecutionDispatcher, Depends(get_http_execution_dispatcher)],
) -> dict:
    return await _decide(
        request,
        approval_id,
        ApprovalDecision.REJECTED,
        payload.reason,
        principal,
        service,
        orchestrator,
        dispatcher,
    )
