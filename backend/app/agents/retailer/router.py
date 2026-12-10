"""HTTP surface for the Retailer Agent."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.agents.base import AgentRequest, AgentResult
from app.agents.retailer.agent import RetailerAgent, get_retailer_agent
from app.auth.dependencies import CurrentPrincipal, Principal
from app.core.responses import success

router = APIRouter(prefix="/agents/retailer", tags=["agents"])


class RetailerQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=8_000)


@router.post("/ask", response_model=dict)
async def ask_retailer_agent(
    request: Request,
    payload: RetailerQuestion,
    principal: CurrentPrincipal,
    agent: Annotated[RetailerAgent, Depends(get_retailer_agent)],
) -> dict:
    result: AgentResult = await agent.run(
        AgentRequest(question=payload.question, principal=principal)
    )
    return success(request, result.model_dump(mode="json"))
