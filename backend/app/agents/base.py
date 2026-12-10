"""Shared agent request/result contract."""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.auth.dependencies import Principal
from app.chat.enums import AgentSlug


class Citation(BaseModel):
    source_id: str
    title: str
    excerpt: str
    source: str | None = None
    score: float | None = None


class HistoryMessage(BaseModel):
    """One earlier chat turn given to an agent as short-term memory."""

    role: Literal["user", "assistant"]
    content: str


class AgentRequest(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    question: str = Field(min_length=1, max_length=8_000)
    principal: Principal
    mode: str = "direct"
    conversation_id: uuid.UUID | None = None
    execution_id: uuid.UUID | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    # Earlier turns of the same conversation, oldest first; empty means no memory.
    history: list[HistoryMessage] = Field(default_factory=list)
    # Long-term facts of the requesting user only, newest first; empty means none.
    memories: list[str] = Field(default_factory=list)


class AgentResult(BaseModel):
    agent: AgentSlug
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    data: dict[str, object] = Field(default_factory=dict)
    metadata: dict[str, str] = Field(default_factory=dict)


class BaseAgent(ABC):
    """All agents take a Principal and return validated, citable results."""

    slug: AgentSlug

    @abstractmethod
    async def run(self, request: AgentRequest) -> AgentResult: ...
