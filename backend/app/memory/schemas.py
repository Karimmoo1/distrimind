"""Request and response shapes for the memory API."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.memory.models import MEMORY_CONTENT_MAX_CHARS, MemoryKind


class MemoryCreate(BaseModel):
    # Length errors never echo the submitted text (see core/errors.py).
    content: str = Field(min_length=1, max_length=MEMORY_CONTENT_MAX_CHARS)
    kind: MemoryKind = MemoryKind.CONTEXT


class MemoryResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    content: str
    kind: MemoryKind
    source_message_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
