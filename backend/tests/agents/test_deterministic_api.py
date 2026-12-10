"""HTTP wiring for direct deterministic agent endpoints."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.agents.base import AgentRequest, AgentResult
from app.agents.router import get_deterministic_agents
from app.auth.enums import RoleName
from app.chat.enums import AgentSlug
from app.main import app
from tests.conftest import auth_headers, make_user


class FakeAgent:
    def __init__(self, slug: AgentSlug) -> None:
        self.slug = slug

    async def run(self, request: AgentRequest) -> AgentResult:
        assert request.mode == "direct"
        return AgentResult(agent=self.slug, answer=f"{self.slug} result")


@pytest.mark.asyncio
async def test_deterministic_agent_endpoint_uses_envelope(
    client: AsyncClient, seeded, session
) -> None:
    await make_user(session, seeded, RoleName.MANAGER, "api-deterministic@test.local")
    await session.commit()
    headers = await auth_headers(client, "api-deterministic@test.local")
    app.dependency_overrides[get_deterministic_agents] = lambda: {
        slug: FakeAgent(slug)
        for slug in (
            AgentSlug.FORECASTING,
            AgentSlug.INVENTORY,
            AgentSlug.ROUTING,
            AgentSlug.PRICING,
        )
    }

    response = await client.post(
        "/api/v1/agents/forecasting/ask",
        json={"question": "Forecast next month", "metadata": {"horizon_days": "30"}},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"data", "meta"}
    assert body["data"]["agent"] == "forecasting"
    assert body["meta"]["request_id"]

    invalid = await client.post(
        "/api/v1/agents/superagent/ask",
        json={"question": "Unknown agent"},
        headers=headers,
    )
    assert invalid.status_code == 422
