"""Validated request/response contracts for the chat API."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.chat.enums import AgentSlug, ChatMode, ExecutionStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ConversationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    mode: ChatMode = ChatMode.AUTOMATIC
    agent_slug: AgentSlug | None = None

    @model_validator(mode="after")
    def validate_mode(self) -> "ConversationCreate":
        if self.mode == ChatMode.DIRECT and self.agent_slug is None:
            raise ValueError("agent_slug is required when mode is direct")
        if self.mode == ChatMode.AUTOMATIC:
            self.agent_slug = None
        return self


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ConversationResult(ORMModel):
    id: uuid.UUID
    title: str
    mode: ChatMode
    agent_slug: AgentSlug | None
    created_at: datetime
    updated_at: datetime


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8_000)
    mode: ChatMode | None = None
    agent_slug: AgentSlug | None = None

    @model_validator(mode="after")
    def validate_mode(self) -> "SendMessageRequest":
        if self.mode == ChatMode.DIRECT and self.agent_slug is None:
            raise ValueError("agent_slug is required when mode is direct")
        return self


class MessageResult(ORMModel):
    id: uuid.UUID
    role: str
    content: str
    execution_id: uuid.UUID | None = None
    created_at: datetime


class ExecutionResult(ORMModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    status: ExecutionStatus
    mode: ChatMode
    agent_slug: AgentSlug | None
    checkpoint_thread_id: str
    celery_task_id: str | None = None
    request_payload: dict
    result_payload: dict | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def coerce_enums(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        for key, enum_type in (("status", ExecutionStatus), ("mode", ChatMode)):
            if key in data and not isinstance(data[key], enum_type):
                data[key] = enum_type(str(data[key]))
        return data


class ExecutionEventResult(ORMModel):
    sequence: int
    event_type: str
    payload: dict
    created_at: datetime


class ExecutionDetail(ExecutionResult):
    events: list[ExecutionEventResult]


class MessageAccepted(BaseModel):
    message: MessageResult
    execution: ExecutionResult
