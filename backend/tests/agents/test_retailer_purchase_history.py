"""lookup_purchase_history ranks the retailer's own order lines; tool calls are logged by name.

Regression: the tool read sales_transactions from "today - 90 days", but the demo
data ends on 2024-01-01, so "Which products have I bought most often?" got nothing.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.retailer.agent import RetailerAgent
from app.agents.retailer.tools import build_retailer_tools
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.enums import OrderStatus
from app.business.models import Order, OrderItem, Product, ProductCategory, Retailer
from app.core.config import Settings
from app.llm import LLMResponse, LLMToolCall
from tests.agents.test_retailer_memory import ScriptedProvider
from tests.conftest import make_user

NOW = datetime.now(timezone.utc)


async def _retailer(session: AsyncSession, seeded, email: str) -> Retailer:  # type: ignore[no-untyped-def]
    user = await make_user(session, seeded, RoleName.RETAILER, email)
    retailer = Retailer(user_id=user.id, business_name=email, contact_email=email)
    session.add(retailer)
    await session.flush()
    return retailer


def _principal(retailer: Retailer) -> Principal:
    return Principal(
        user_id=retailer.user_id,
        email=retailer.contact_email,
        role=RoleName.RETAILER,
        retailer_id=retailer.id,
    )


async def _order(
    session: AsyncSession,
    retailer: Retailer,
    ordered_at: datetime,
    lines: list[tuple[Product, int]],
) -> None:
    order = Order(retailer_id=retailer.id, status=OrderStatus.DELIVERED, ordered_at=ordered_at)
    session.add(order)
    await session.flush()
    for product, quantity in lines:
        session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=quantity,
                unit_price=product.base_price,
                line_total=product.base_price * quantity,
            )
        )
    await session.flush()


@pytest.fixture
async def shop(session: AsyncSession, seeded):  # type: ignore[no-untyped-def]
    category = ProductCategory(name=f"Bakery-{uuid.uuid4().hex[:6]}", description="test")
    bread = Product(sku="BAK-001", name="Bread", category=category, unit="piece",
                    base_price=Decimal("2.00"), cost=Decimal("1.00"))
    croissant = Product(sku="BAK-002", name="Croissant", category=category, unit="piece",
                        base_price=Decimal("3.00"), cost=Decimal("1.50"))
    rice = Product(sku="DRY-001", name="Rice", category=category, unit="kg",
                   base_price=Decimal("5.00"), cost=Decimal("3.00"))
    session.add_all([category, bread, croissant, rice])
    await session.flush()

    mine = await _retailer(session, seeded, "mine@history.test")
    other = await _retailer(session, seeded, "other@history.test")
    # An old order, dated like the demo data (before 2024-01-01).
    await _order(session, mine, datetime(2023, 6, 1, 9, tzinfo=timezone.utc), [(bread, 5), (croissant, 1)])
    await _order(session, mine, NOW - timedelta(days=10), [(bread, 3)])
    await _order(session, mine, NOW - timedelta(days=5), [(bread, 2), (rice, 4)])
    # Another retailer's large order must never appear in "mine".
    await _order(session, other, NOW - timedelta(days=1), [(croissant, 50)])
    await session.commit()
    return mine, other


async def _history(session: AsyncSession, retailer: Retailer, **args: object) -> dict:
    tool = build_retailer_tools(session, _principal(retailer))[1]
    assert tool.name == "lookup_purchase_history"
    return json.loads(await tool.ainvoke(args))


@pytest.mark.asyncio
async def test_most_often_bought_uses_all_own_order_lines(session: AsyncSession, shop) -> None:
    mine, _ = shop
    result = await _history(session, mine)

    assert result["window_days"] is None  # no "from today" window unless asked
    assert result["orders_considered"] == 3
    ranked = [(p["sku"], p["times_ordered"], p["total_units"]) for p in result["products"]]
    assert ranked == [("BAK-001", 3, 10), ("DRY-001", 1, 4), ("BAK-002", 1, 1)]
    bread = result["products"][0]
    assert bread["name"] == "Bread"
    assert Decimal(bread["total_value"]) == Decimal("20.00")


@pytest.mark.asyncio
async def test_days_window_applies_only_when_asked(session: AsyncSession, shop) -> None:
    mine, _ = shop
    result = await _history(session, mine, days=30)

    assert result["window_days"] == 30
    assert result["orders_considered"] == 2
    ranked = [(p["sku"], p["times_ordered"], p["total_units"]) for p in result["products"]]
    assert ranked == [("BAK-001", 2, 5), ("DRY-001", 1, 4)]


@pytest.mark.asyncio
async def test_product_filter_and_other_retailers_are_excluded(
    session: AsyncSession, shop
) -> None:
    mine, other = shop
    result = await _history(session, mine, product_name="croissant")
    assert [(p["sku"], p["total_units"]) for p in result["products"]] == [("BAK-002", 1)]

    # The other retailer sees only their own croissant order, never "mine".
    theirs = await _history(session, other)
    assert [(p["sku"], p["total_units"]) for p in theirs["products"]] == [("BAK-002", 50)]


@pytest.mark.asyncio
async def test_invalid_arguments_are_rejected(session: AsyncSession, shop) -> None:
    from app.core.errors import ValidationError

    mine, _ = shop
    tool = build_retailer_tools(session, _principal(mine))[1]
    with pytest.raises(ValidationError):
        await tool.ainvoke({"days": 0})
    with pytest.raises(ValidationError):
        await tool.ainvoke({"limit": 999})


class _EmptyStore:
    async def search(self, query, principal, *, top_k=5, category=None):
        return []


@pytest.mark.asyncio
async def test_each_tool_call_is_logged_by_name_only(
    session: AsyncSession, shop, caplog: pytest.LogCaptureFixture
) -> None:
    mine, _ = shop
    caplog.set_level(logging.INFO)
    provider = ScriptedProvider(
        [
            LLMResponse(
                content="",
                tool_calls=(
                    LLMToolCall(
                        id="call-1",
                        name="lookup_purchase_history",
                        args={"product_name": "Croissant"},
                    ),
                ),
            ),
            LLMResponse(content="You buy bread most often."),
        ]
    )
    agent = RetailerAgent(session, provider, _EmptyStore(), Settings(_env_file=None))  # type: ignore[arg-type]
    await agent.run(
        AgentRequest(question="Which products have I bought most often?", principal=_principal(mine))
    )

    logged = [r for r in caplog.records if r.getMessage() == "retailer_tool_called"]
    assert [getattr(r, "tool", None) for r in logged] == ["lookup_purchase_history"]
    # Only the tool name: never the arguments or the user's text.
    for record in logged:
        assert "Croissant" not in str(record.__dict__)
        assert "bought most often" not in str(record.__dict__)
