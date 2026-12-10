"""Schemas for manager-managed users and retailer assignments."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AssignmentCreate(BaseModel):
    retailer_id: uuid.UUID
    sales_representative_id: uuid.UUID


class AssignmentResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    retailer_id: uuid.UUID
    sales_representative_id: uuid.UUID
    is_active: bool
    created_at: datetime
