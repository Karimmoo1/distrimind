"""Agent construction for orchestrator nodes, with injectable dependencies for tests."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import BaseAgent
from app.agents.forecasting.agent import ForecastingAgent
from app.agents.forecasting.service import ForecastingService
from app.agents.inventory.agent import InventoryAgent
from app.agents.inventory.service import InventoryService
from app.agents.pricing.agent import PricingAgent
from app.agents.pricing.service import PricingService
from app.agents.retailer.agent import RetailerAgent
from app.agents.routing.agent import RoutingAgent
from app.agents.routing.service import RoutingService
from app.chat.enums import AgentSlug
from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.llm.factory import get_llm_provider
from app.rag.dependencies import get_vector_store


class AgentFactory(Protocol):
    def __call__(self, slug: AgentSlug, session: AsyncSession) -> Awaitable[BaseAgent] | BaseAgent: ...


async def default_agent_factory(
    slug: AgentSlug,
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> BaseAgent:
    config = settings or get_settings()
    if slug == AgentSlug.FORECASTING:
        return ForecastingAgent(ForecastingService(session, config))
    if slug == AgentSlug.INVENTORY:
        return InventoryAgent(InventoryService(session, config))
    if slug == AgentSlug.ROUTING:
        return RoutingAgent(RoutingService(session, config))
    if slug == AgentSlug.PRICING:
        return PricingAgent(PricingService(session, config))
    if slug == AgentSlug.RETAILER:
        return RetailerAgent(
            session,
            get_llm_provider(),
            get_vector_store(config),
            config,
        )
    raise ValidationError(f"Unsupported agent: {slug}")
