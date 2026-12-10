"""Validated approval payloads and decision contracts."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalDecisionRequest(BaseModel):
    """Reason supplied by the manager; the decision itself comes from the endpoint."""

    reason: str | None = Field(default=None, max_length=1000)


class ApprovalResult(ORMModel):
    id: uuid.UUID
    execution_id: uuid.UUID
    conversation_id: uuid.UUID
    operation_type: str
    payload: dict
    status: str
    reason: str | None
    requested_by: uuid.UUID
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    executed_at: datetime | None
    execution_result: dict | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    is_expired: bool
