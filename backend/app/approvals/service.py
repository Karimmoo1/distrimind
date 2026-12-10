"""Approval lifecycle: persistence, authorization, expiry and idempotent decisions."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.enums import ApprovalStatus
from app.approvals.models import ApprovalRequest, AuditLog
from app.approvals.schemas import ApprovalDecision, ApprovalResult
from app.auth.dependencies import Principal
from app.chat.enums import AuditAction
from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, ResourceNotFoundError, ValidationError
from app.db.base import ensure_aware, utcnow
from app.core.logging import get_logger

logger = get_logger(__name__)


def canonical_hash(payload: dict[str, Any]) -> str:
    """Stable digest used to prevent duplicate approval rows for one proposal."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def expires_at(approval: ApprovalRequest, settings: Settings) -> datetime:
    return ensure_aware(approval.created_at) + timedelta(
        hours=settings.approval_timeout_hours
    )


def approval_result(approval: ApprovalRequest, settings: Settings) -> ApprovalResult:
    deadline = expires_at(approval, settings)
    return ApprovalResult(
        id=approval.id,
        execution_id=approval.execution_id,
        conversation_id=approval.conversation_id,
        operation_type=approval.operation_type,
        payload=approval.payload,
        status=approval.status,
        reason=approval.reason,
        requested_by=approval.requested_by,
        decided_by=approval.decided_by,
        decided_at=approval.decided_at,
        executed_at=approval.executed_at,
        execution_result=approval.execution_result,
        created_at=approval.created_at,
        updated_at=approval.updated_at,
        expires_at=deadline,
        is_expired=datetime.now(timezone.utc) >= deadline,
    )


class ApprovalService:
    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def list_approvals(
        self,
        principal: Principal,
        *,
        status: ApprovalStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ApprovalRequest], int]:
        principal.require_manager()
        conditions = []
        if status is not None:
            conditions.append(ApprovalRequest.status == status.value)
        total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(ApprovalRequest)
                .where(*conditions)
            )
            or 0
        )
        rows = await self.session.scalars(
            select(ApprovalRequest)
            .where(*conditions)
            .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows.all()), total

    async def get_approval(
        self, approval_id: uuid.UUID, principal: Principal
    ) -> ApprovalRequest:
        principal.require_manager()
        approval = await self.session.get(ApprovalRequest, approval_id)
        if approval is None:
            raise ResourceNotFoundError("Approval request not found")
        return approval

    async def pending_for_execution(
        self, execution_id: uuid.UUID
    ) -> ApprovalRequest | None:
        return await self.session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.execution_id == execution_id,
                ApprovalRequest.status == ApprovalStatus.PENDING.value,
            )
        )

    async def existing_for_proposal(
        self, execution_id: uuid.UUID, payload: dict[str, Any]
    ) -> ApprovalRequest | None:
        digest = canonical_hash(payload)
        return await self.session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.execution_id == execution_id,
                ApprovalRequest.payload_hash == digest,
            )
        )

    async def create_request(
        self,
        *,
        execution_id: uuid.UUID,
        conversation_id: uuid.UUID,
        requested_by: uuid.UUID,
        operation_type: str,
        payload: dict[str, Any],
    ) -> ApprovalRequest:
        existing = await self.existing_for_proposal(execution_id, payload)
        if existing is not None:
            return existing
        approval = ApprovalRequest(
            execution_id=execution_id,
            conversation_id=conversation_id,
            operation_type=operation_type,
            payload=payload,
            payload_hash=canonical_hash(payload),
            status=ApprovalStatus.PENDING.value,
            requested_by=requested_by,
        )
        self.session.add(approval)
        await self.session.flush()
        await self.session.commit()
        logger.info(
            "approval request created",
            extra={
                "approval_id": str(approval.id),
                "execution_id": str(execution_id),
                "operation_type": operation_type,
            },
        )
        return approval

    def _audit(
        self,
        action: AuditAction,
        resource_id: uuid.UUID,
        actor: Principal,
        details: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditLog(
                actor_user_id=actor.user_id,
                action=action.value,
                resource_type="approval",
                resource_id=str(resource_id),
                details=details,
            )
        )

    async def decide(
        self,
        approval_id: uuid.UUID,
        *,
        decision: ApprovalDecision,
        reason: str | None,
        approver: Principal,
    ) -> ApprovalRequest:
        approver.require_manager()
        approval = await self.session.get(ApprovalRequest, approval_id)
        if approval is None:
            raise ResourceNotFoundError("Approval request not found")

        now = datetime.now(timezone.utc)
        if approval.status == ApprovalStatus.PENDING.value and now >= expires_at(
            approval, self.settings
        ):
            approval.status = ApprovalStatus.EXPIRED.value
            approval.reason = reason or "Approval request expired"
            await self.session.commit()
            raise ConflictError("Approval request has expired")

        if approval.status != ApprovalStatus.PENDING.value:
            if approval.status == decision.value:
                return approval
            raise ConflictError(
                f"Approval request is already {approval.status}",
                details={"current_status": approval.status},
            )
        if decision == ApprovalDecision.REJECTED and not (reason or "").strip():
            raise ValidationError("A reason is required when rejecting an approval")

        approval.status = decision.value
        approval.decided_by = approver.user_id
        approval.decided_at = now
        approval.reason = reason.strip() if reason else None
        approval.updated_at = utcnow()
        self._audit(
            AuditAction.APPROVAL_DECIDED,
            approval.id,
            approver,
            {
                "decision": decision.value,
                "execution_id": str(approval.execution_id),
                "reason": approval.reason,
            },
        )
        await self.session.commit()
        logger.info(
            "approval decided",
            extra={
                "approval_id": str(approval.id),
                "decision": decision.value,
                "approver_id": str(approver.user_id),
            },
        )
        return approval
