"""The calculation agents must answer the question that was asked, not one fixed answer.

Before this fix Forecasting, Inventory, Pricing and Routing ignored the question text, so
"forecast next week", "forecast dairy" and "forecast BEV-002 for 14 days" all returned the
same all-products, 30-day answer. These tests run the real agents on a small database.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, AgentResult, HistoryMessage
from app.agents.forecasting.agent import ForecastingAgent
from app.agents.forecasting.service import ForecastingService
from app.agents.inventory.agent import InventoryAgent
from app.agents.inventory.service import InventoryService
from app.agents.pricing.agent import PricingAgent
from app.agents.pricing.service import PricingService
from app.agents.question import (
    CatalogItem,
    match_catalog,
    parse_horizon_days,
    parse_target_date,
)
from app.agents.retailer.agent import RetailerAgent
from app.agents.routing.agent import RoutingAgent
from app.agents.routing.service import RoutingService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.models import (
    Inventory,
    Product,
    ProductCategory,
    Retailer,
    SalesTransaction,
    Warehouse,
)
from app.llm import LLMProviderCapabilities, LLMResponse
from tests.agents.test_retailer_agent import FakeStore, ScriptedProvider
from tests.conftest import make_user

# --- pure parsing -------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "days"),
    [
        ("Forecast demand for next week", 7),
        ("what will we sell next month?", 30),
        ("forecast for the next 14 days", 14),
        ("demand in 2 weeks", 14),
        ("next two weeks please", 14),
        ("forecast for 3 months", 90),
        ("next quarter", 90),
        ("tomorrow", 1),
        ("توقع الطلب الأسبوع القادم", 7),
        ("توقع الطلب الشهر القادم", 30),
        ("توقع الطلب خلال ١٠ أيام", 10),
        ("forecast demand", None),
        ("how were sales over the last 30 days", None),
    ],
)
def test_horizon_is_read_from_the_question(question: str, days: int | None) -> None:
    assert parse_horizon_days(question) == days


def test_target_date_is_read_from_the_question() -> None:
    today = date(2026, 12, 8)
    assert parse_target_date("plan routes for today", today) is None
    assert parse_target_date("plan routes for tomorrow", today) == date(2026, 12, 9)
    assert parse_target_date("خطط مسارات بكرة", today) == date(2026, 12, 9)
    assert parse_target_date("routes for 2026-12-20", today) == date(2026, 12, 20)


def _catalog() -> list[CatalogItem]:
    def item(sku: str, name: str, category: str) -> CatalogItem:
        return CatalogItem(uuid.uuid4(), sku, name, category)

    return [
        item("BEV-001", "Orange Juice 1", "Beverages"),
        item("BEV-002", "Coffee Beans 2", "Beverages"),
        item("DAI-001", "Greek Yogurt 1", "Dairy & Eggs"),
        item("DAI-002", "Whole Milk 2", "Dairy & Eggs"),
        item("SNA-001", "Potato Chips 1", "Snacks"),
        item("PER-001", "Shampoo 1", "Personal Care"),
    ]


@pytest.mark.parametrize(
    ("question", "skus", "unknown"),
    [
        ("forecast bev-2 please", ["BEV-002"], ()),
        ("stock of DAI-001 and SNA-001", ["DAI-001", "SNA-001"], ()),
        ("how is Greek Yogurt selling", ["DAI-001"], ()),
        ("price of coffee beans", ["BEV-002"], ()),
        ("forecast the dairy products", ["DAI-001", "DAI-002"], ()),
        ("show snacks stock", ["SNA-001"], ()),
        ("توقع الطلب على الألبان", ["DAI-001", "DAI-002"], ()),
        ("مخزون المشروبات", ["BEV-001", "BEV-002"], ()),
        ("check personal care", ["PER-001"], ()),
        ("show low stock products", [], ()),
        ("forecast demand", [], ()),
        ("forecast ZZZ-009", [], ("ZZZ-009",)),
    ],
)
def test_products_are_read_from_the_question(
    question: str, skus: list[str], unknown: tuple[str, ...]
) -> None:
    scope = match_catalog(question, _catalog())
    assert [item.sku for item in scope.products] == skus
    assert scope.unknown_skus == unknown


# --- the real agents on a small database --------------------------------------


async def _seed(session: AsyncSession, seeded) -> tuple[Principal, Principal]:
    manager_user = await make_user(session, seeded, RoleName.MANAGER, "q-manager@test.local")
    retailer_user = await make_user(session, seeded, RoleName.RETAILER, "q-retailer@test.local")
    categories = {}
    for name in ("Beverages", "Dairy & Eggs", "Snacks"):
        categories[name] = ProductCategory(name=name)
        session.add(categories[name])
    await session.flush()
    # (sku, name, category, price, cost, units sold per day, stock on hand)
    rows = [
        ("BEV-001", "Orange Juice 1", "Beverages", "20.00", "10.00", 30, 5_000),
        ("BEV-002", "Coffee Beans 2", "Beverages", "50.00", "30.00", 12, 5_000),
        ("DAI-001", "Greek Yogurt 1", "Dairy & Eggs", "15.00", "9.00", 40, 8),  # low stock
        ("DAI-002", "Whole Milk 2", "Dairy & Eggs", "10.00", "9.00", 20, 5_000),  # margin 10 %
        ("SNA-001", "Potato Chips 1", "Snacks", "8.00", "4.00", 5, 5_000),
    ]
    retailer = Retailer(user_id=retailer_user.id, business_name="Question retailer")
    warehouse = Warehouse(name="Central", latitude=Decimal("30.0"), longitude=Decimal("31.0"))
    session.add_all([retailer, warehouse])
    await session.flush()
    start = date(2024, 3, 1)
    for sku, name, category, price, cost, per_day, stock in rows:
        product = Product(
            sku=sku,
            name=name,
            category_id=categories[category].id,
            base_price=Decimal(price),
            cost=Decimal(cost),
        )
        session.add(product)
        await session.flush()
        session.add(
            Inventory(product_id=product.id, warehouse_id=warehouse.id, quantity_on_hand=stock, reserved_quantity=0)
        )
        for offset in range(30):
            session.add(
                SalesTransaction(
                    retailer_id=retailer.id,
                    product_id=product.id,
                    quantity=per_day,
                    amount=Decimal(price) * per_day,
                    sold_on=start + timedelta(days=offset),
                )
            )
    await session.commit()
    manager = Principal(user_id=manager_user.id, email=manager_user.email, role=RoleName.MANAGER)
    retailer_principal = Principal(
        user_id=retailer_user.id, email=retailer_user.email, role=RoleName.RETAILER, retailer_id=retailer.id
    )
    return manager, retailer_principal


def _ask(agent, question: str, principal: Principal, **metadata: str):
    return agent.run(AgentRequest(question=question, principal=principal, metadata=metadata))


@pytest.mark.agent
@pytest.mark.asyncio
async def test_forecasting_answers_each_question_differently(session: AsyncSession, seeded) -> None:
    manager, _ = await _seed(session, seeded)
    agent = ForecastingAgent(ForecastingService(session))

    general = await _ask(agent, "Forecast demand", manager)
    week = await _ask(agent, "Forecast demand for next week", manager)
    dairy = await _ask(agent, "Forecast demand for dairy over the next 14 days", manager)
    one = await _ask(agent, "How much Coffee Beans will we sell in 10 days?", manager)
    arabic = await _ask(agent, "توقع الطلب على المشروبات الشهر القادم", manager)

    assert general.data["horizon_days"] == 30 and len(general.data["products"]) == 5
    assert week.data["horizon_days"] == 7 and len(week.data["products"]) == 5
    assert dairy.data["horizon_days"] == 14
    assert {p["sku"] for p in dairy.data["products"]} == {"DAI-001", "DAI-002"}
    assert "Dairy & Eggs" in dairy.answer and "14 days" in dairy.answer
    assert one.data["horizon_days"] == 10
    assert [p["sku"] for p in one.data["products"]] == ["BEV-002"]
    assert arabic.data["horizon_days"] == 30
    assert {p["sku"] for p in arabic.data["products"]} == {"BEV-001", "BEV-002"}
    answers = [r.answer for r in (general, week, dairy, one, arabic)]
    assert len(set(answers)) == len(answers)


@pytest.mark.agent
@pytest.mark.asyncio
async def test_explicit_metadata_still_wins_over_the_question(session: AsyncSession, seeded) -> None:
    manager, _ = await _seed(session, seeded)
    result = await _ask(
        ForecastingAgent(ForecastingService(session)),
        "Forecast demand for next week",
        manager,
        horizon_days="21",
    )
    assert result.data["horizon_days"] == 21


@pytest.mark.agent
@pytest.mark.asyncio
async def test_inventory_answers_each_question_differently(session: AsyncSession, seeded) -> None:
    manager, _ = await _seed(session, seeded)
    agent = InventoryAgent(InventoryService(session))

    low = await _ask(agent, "Show low stock products", manager)
    yogurt = await _ask(agent, "Is DAI-001 in stock?", manager)
    chips = await _ask(agent, "How is the stock of potato chips?", manager)
    snacks_and_dairy = await _ask(agent, "stock of dairy and snacks", manager)
    unknown = await _ask(agent, "stock of ZZZ-009", manager)

    assert low.data["low_stock_count"] == 1
    assert "Replenishment proposals" in low.answer and "DAI-001" in low.answer
    assert "DAI-001" in yogurt.answer and "LOW" in yogurt.answer
    assert "SNA-001" not in yogurt.answer
    assert "SNA-001" in chips.answer and "stock is OK" in chips.answer and "LOW" not in chips.answer
    assert {r["sku"] for r in snacks_and_dairy.data["recommendations"]} == {"DAI-001", "DAI-002", "SNA-001"}
    assert "could not find a product with SKU ZZZ-009" in unknown.answer
    answers = [r.answer for r in (low, yogurt, chips, snacks_and_dairy, unknown)]
    assert len(set(answers)) == len(answers)


@pytest.mark.agent
@pytest.mark.asyncio
async def test_pricing_answers_each_question_differently(session: AsyncSession, seeded) -> None:
    manager, _ = await _seed(session, seeded)
    agent = PricingAgent(PricingService(session))

    everything = await _ask(agent, "Review prices and margins", manager)
    milk = await _ask(agent, "Is the price of Whole Milk OK?", manager)
    juice = await _ask(agent, "Check the price of BEV-001", manager)

    assert everything.data["violations_count"] == 1 and "DAI-002" in everything.answer
    assert "DAI-002" in milk.answer and "below_min_margin" in milk.answer
    assert "BEV-001" in juice.answer and "within the rules" in juice.answer
    assert "DAI-002" not in juice.answer
    assert len({everything.answer, milk.answer, juice.answer}) == 3


@pytest.mark.agent
@pytest.mark.asyncio
async def test_routing_reads_the_date_from_the_question(session: AsyncSession, seeded) -> None:
    manager, _ = await _seed(session, seeded)
    agent = RoutingAgent(RoutingService(session))
    today = await _ask(agent, "Plan delivery routes for today", manager)
    tomorrow = await _ask(agent, "Plan delivery routes for tomorrow", manager)
    assert tomorrow.data["planned_date"] == (date.today() + timedelta(days=1)).isoformat()
    assert today.data["planned_date"] == date.today().isoformat()


@pytest.mark.agent
@pytest.mark.asyncio
async def test_retailer_agent_answers_the_current_question_not_an_earlier_one(
    session: AsyncSession, seeded
) -> None:
    _, retailer = await _seed(session, seeded)
    provider = ScriptedProvider(
        [LLMResponse(content="A [S1]"), LLMResponse(content="B [S1]"), LLMResponse(content="C")]
    )
    agent = RetailerAgent(session, provider, FakeStore())  # type: ignore[arg-type]

    first = AgentRequest(question="What is the returns policy?", principal=retailer)
    await agent.run(first)
    second = AgentRequest(
        question="What are your delivery days?",
        principal=retailer,
        history=[
            HistoryMessage(role="user", content="What is the returns policy?"),
            HistoryMessage(role="assistant", content="A [S1]"),
        ],
    )
    await agent.run(second)

    first_messages = provider.calls[0][0]
    final_messages = provider.calls[-1][0]
    assert first_messages[-1].content.endswith("Question: What is the returns policy?")
    # The follow-up prompt ends with the new question, after the earlier turns.
    assert final_messages[-1].content.endswith("Question: What are your delivery days?")
    assert [m.role for m in final_messages[:-1]] == ["system", "user", "assistant"]


@pytest.mark.agent
@pytest.mark.asyncio
async def test_retailer_prompt_forbids_invented_currency_and_tool_citations(
    session: AsyncSession, seeded
) -> None:
    """Tool data has no currency and no source id, so the prompt must say so.

    This checks the instructions the model receives; it cannot prove that the live model obeys them.
    """
    _, retailer = await _seed(session, seeded)
    provider = ScriptedProvider([LLMResponse(content="ok")])
    await RetailerAgent(session, provider, FakeStore()).run(  # type: ignore[arg-type]
        AgentRequest(question="Show my recent orders", principal=retailer)
    )
    system_prompt = provider.calls[0][0][0].content
    assert "do not add a currency sign or code" in system_prompt
    assert "Never cite a source for data that came from a business tool" in system_prompt


def test_retailer_prompt_lists_only_real_abilities() -> None:
    """Asked "what can you do?", the assistant invented abilities such as route planning.

    This checks the prompt text only; it cannot prove that the live model obeys it.
    """
    from app.agents.retailer.agent import SYSTEM_PROMPT

    assert "You can do only two things" in SYSTEM_PROMPT
    assert "lookup_product, lookup_purchase_history and lookup_orders" in SYSTEM_PROMPT
    assert "Never claim any other ability" in SYSTEM_PROMPT
    assert "When asked what you can do, describe only these two abilities" in SYSTEM_PROMPT
    assert "Always reply in the language of the user's latest message" in SYSTEM_PROMPT
