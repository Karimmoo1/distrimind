"""HTTP route wiring for the retailer agent with an injected fake agent."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.agents.base import AgentRequest, AgentResult
from app.agents.retailer.agent import get_retailer_agent
from app.auth.enums import RoleName
from app.chat.enums import AgentSlug
from app.main import app

from tests.conftest import auth_headers, make_user


class FakeAgent:
    async def run(self, request: AgentRequest) -> AgentResult:
        assert request.question == "What is your return policy?"
        return AgentResult(
            agent=AgentSlug.RETAILER,
            answer="Returns are accepted within 14 days. [S1]",
            citations=[],
        )


@pytest.mark.asyncio
async def test_retailer_ask_endpoint_returns_standard_envelope(
    client: AsyncClient, seeded, session
) -> None:
    await make_user(session, seeded, RoleName.RETAILER, "api-retailer@agent.test")
    await session.commit()
    headers = await auth_headers(client, "api-retailer@agent.test")
    app.dependency_overrides[get_retailer_agent] = lambda: FakeAgent()

    response = await client.post(
        "/api/v1/agents/retailer/ask",
        json={"question": "What is your return policy?"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"data", "meta"}
    assert body["data"]["agent"] == "retailer"
    assert "14 days" in body["data"]["answer"]
    assert body["meta"]["request_id"]
