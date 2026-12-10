"""Injectable runtime dependencies for the LangGraph orchestrator."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import BaseAgent
from app.chat.enums import AgentSlug
from app.chat.events import ExecutionEventBus, execution_event_bus
from app.core.config import Settings, get_settings
from app.db.session import get_session_factory
from app.orchestration.agents import default_agent_factory

AgentFactory = Callable[[AgentSlug, AsyncSession], Awaitable[BaseAgent] | BaseAgent]


@dataclass(frozen=True)
class OrchestrationDependencies:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    agent_factory: AgentFactory
    event_bus: ExecutionEventBus
    checkpointer: BaseCheckpointSaver[Any] | None = None


@lru_cache
def get_orchestration_dependencies() -> OrchestrationDependencies:
    settings = get_settings()
    return OrchestrationDependencies(
        settings=settings,
        session_factory=get_session_factory(),
        agent_factory=lambda slug, session: default_agent_factory(
            slug, session, settings=settings
        ),
        event_bus=execution_event_bus,
        checkpointer=None,
    )
