"""Retailer agent evidence: scoped tools, tool-only schema and grounded citations."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.retailer.agent import RetailerAgent
from app.agents.retailer.tools import build_retailer_tools
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.auth.repository import AuthRepository
from app.business.models import Order, Retailer
from app.core.config import Settings
from app.core.errors import PermissionDeniedError
from app.core.errors import ValidationError
from app.llm import (
    LLMMessage,
    LLMProviderCapabilities,
    LLMResponse,
    LLMToolCall,
)
from app.rag.vector_store import RetrievedChunk
from scripts.generate_synthetic_data import GenerationOptions, SyntheticDataGenerator

from tests.conftest import make_user


class ScriptedProvider:
    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = responses
        self.calls: list[tuple[list[LLMMessage], list[str]]] = []
        self.capabilities = LLMProviderCapabilities(tool_calling=True, structured_output=False)

    async def invoke(
        self,
        messages: list[LLMMessage],
        *,
        tools: list | None = None,
        response_format: type | None = None,
    ) -> LLMResponse:
        self.calls.append((messages, [tool.name for tool in tools or []]))
        return self.responses.pop(0)


class FakeStore:
    async def search(self, query: str, principal: Principal, *, top_k: int = 5, category=None):
        return [
            RetrievedChunk(
                id="chunk-1",
                document_id="returns-policy",
                title="Returns policy",
                text="Returns are accepted within fourteen days.",
                category="policy",
                visibility="public",
                source="curated://returns",
                retailer_id=None,
                score=0.91,
            )
        ]


@pytest.mark.agent
@pytest.mark.asyncio
async def test_retailer_agent_uses_only_scoped_tools_and_cites_evidence(
    session: AsyncSession,
    seeded: dict[RoleName, object],
) -> None:
    manager = await make_user(session, seeded, RoleName.MANAGER, "manager@agent.test")
    retailer_users = [
        await make_user(session, seeded, RoleName.RETAILER, f"retailer{index}@agent.test")
        for index in (1, 2)
    ]
    rep_users = [await make_user(session, seeded, RoleName.SALES_REP, "rep@agent.test")]
    options = GenerationOptions(
        seed=7,
        history_days=30,
        products_per_category=1,
        retailer_count=2,
        representative_count=1,
        warehouse_count=1,
        vehicle_count=1,
        order_history_days=10,
        orders_per_retailer=2,
        products_per_retailer=2,
    )
    await SyntheticDataGenerator(session, options).generate(
        retailer_user_ids=[user.id for user in retailer_users],
        representative_user_ids=[user.id for user in rep_users],
        manager_user_id=manager.id,
    )
    await session.commit()

    repo = AuthRepository(session)
    retailer = await repo.retailer_by_user_id(retailer_users[0].id)
    other_retailer = await repo.retailer_by_user_id(retailer_users[1].id)
    assert retailer is not None and other_retailer is not None
    principal = Principal(
        user_id=retailer_users[0].id,
        email=retailer_users[0].email,
        role=RoleName.RETAILER,
        retailer_id=retailer.id,
    )

    tool_json = await build_retailer_tools(session, principal)[2].ainvoke({"limit": 5})
    assert '"orders"' in tool_json
    with pytest.raises(PermissionDeniedError):
        await build_retailer_tools(session, principal)[1].ainvoke(
            {"days": 30, "retailer_id": str(other_retailer.id)}
        )

    provider = ScriptedProvider(
        [
            LLMResponse(
                content="Checking your orders.",
                tool_calls=(
                    LLMToolCall(id="call-1", name="lookup_orders", args={"limit": 5}),
                ),
            ),
            LLMResponse(content="Your recent orders are listed in the portal. [S1]"),
        ]
    )
    agent = RetailerAgent(
        session,
        provider,  # type: ignore[arg-type]
        FakeStore(),  # type: ignore[arg-type]
        Settings(_env_file=None, rag_top_k=2),
    )
    result = await agent.run(AgentRequest(question="ما هي طلباتي؟", principal=principal))

    assert result.agent == "retailer"
    assert "portal" in result.answer
    assert result.citations[0].source_id == "chunk-1"
    assert "call-1" in result.data["tools"]
    tool_names = provider.calls[0][1]
    assert set(tool_names) == {"lookup_product", "lookup_purchase_history", "lookup_orders"}
    assert not any("sql" in name or "file" in name or "http" in name for name in tool_names)

    scoped_orders = (await session.scalars(select(Order).where(Order.retailer_id == retailer.id))).all()
    assert scoped_orders
    other_orders = (
        await session.scalars(select(Order).where(Order.retailer_id == other_retailer.id))
    ).all()
    assert other_orders
    assert str(other_retailer.id) not in provider.calls[0][0][1].content


CITATION_TAG_RULE = (
    "Keep these tags exactly as written, in Latin letters and square brackets, "
    "even when answering in Arabic."
)


@pytest.mark.asyncio
async def test_system_prompt_keeps_source_tags_in_arabic_answers(
    session: AsyncSession, seeded
) -> None:
    # Arabic answers dropped the [S1] tags. A unit test can only check the prompt
    # text, not that the model obeys it.
    from app.agents.retailer.agent import SYSTEM_PROMPT

    lines = SYSTEM_PROMPT.splitlines()
    cite = lines.index("Cite sources inline as [S1], [S2], etc. when using knowledge excerpts.")
    assert lines[cite + 1] == CITATION_TAG_RULE

    user = await make_user(session, seeded, RoleName.MANAGER, "cite@agent.test")
    principal = Principal(user_id=user.id, email=user.email, role=RoleName.MANAGER)
    provider = ScriptedProvider([LLMResponse(content="سياسة الإرجاع ١٤ يومًا [S1]")])
    agent = RetailerAgent(session, provider, FakeStore(), Settings(_env_file=None))  # type: ignore[arg-type]
    await agent.run(AgentRequest(question="ما هي سياسة الإرجاع؟", principal=principal))

    system_message = provider.calls[0][0][0]
    assert system_message.role == "system"
    assert CITATION_TAG_RULE in system_message.content


@pytest.mark.asyncio
async def test_tool_rejects_invalid_arguments(session: AsyncSession, seeded) -> None:
    user = await make_user(session, seeded, RoleName.RETAILER, "invalid@agent.test")
    retailer = Retailer(
        user_id=user.id, business_name="Invalid Args Retailer", contact_email=user.email
    )
    session.add(retailer)
    await session.flush()
    principal = Principal(
        user_id=user.id,
        email=user.email,
        role=RoleName.RETAILER,
        retailer_id=retailer.id,
    )
    tools = build_retailer_tools(session, principal)
    with pytest.raises(ValidationError):
        await tools[1].ainvoke({"days": 0})
    with pytest.raises(ValidationError):
        await tools[2].ainvoke({"limit": 999})
