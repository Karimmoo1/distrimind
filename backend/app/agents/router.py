"""Direct-mode HTTP surface for the deterministic agents.

The Retailer Agent has its own RAG-specific route; this router exposes the four
calculation agents behind one stable, permission-aware endpoint.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.agents.base import AgentRequest, AgentResult, BaseAgent
from app.agents.forecasting.agent import get_forecasting_agent
from app.agents.inventory.agent import get_inventory_agent
from app.agents.pricing.agent import get_pricing_agent
from app.agents.routing.agent import get_routing_agent
from app.auth.dependencies import CurrentPrincipal, Principal
from app.core.responses import success

router = APIRouter(prefix="/agents", tags=["agents"])


class DeterministicAgentSlug(StrEnum):
    FORECASTING = "forecasting"
    INVENTORY = "inventory"
    ROUTING = "routing"
    PRICING = "pricing"


class AgentQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=8_000)
    metadata: dict[str, str] = Field(default_factory=dict)


def get_deterministic_agents(
    forecasting: Annotated[BaseAgent, Depends(get_forecasting_agent)],
    inventory: Annotated[BaseAgent, Depends(get_inventory_agent)],
    routing: Annotated[BaseAgent, Depends(get_routing_agent)],
    pricing: Annotated[BaseAgent, Depends(get_pricing_agent)],
) -> dict[str, BaseAgent]:
    return {
        DeterministicAgentSlug.FORECASTING: forecasting,
        DeterministicAgentSlug.INVENTORY: inventory,
        DeterministicAgentSlug.ROUTING: routing,
        DeterministicAgentSlug.PRICING: pricing,
    }


@router.post("/{slug}/ask", response_model=dict)
async def ask_deterministic_agent(
    request: Request,
    slug: DeterministicAgentSlug,
    payload: AgentQuestion,
    principal: CurrentPrincipal,
    agents: Annotated[dict[str, BaseAgent], Depends(get_deterministic_agents)],
) -> dict:
    agent = agents[slug]
    result: AgentResult = await agent.run(
        AgentRequest(
            question=payload.question,
            principal=principal,
            metadata=payload.metadata,
            mode="direct",
        )
    )
    return success(request, result.model_dump(mode="json"))
