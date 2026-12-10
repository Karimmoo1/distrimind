"""Forecasting agent tests: deterministic XGBoost output and retailer scoping."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.forecasting.agent import ForecastingAgent
from app.agents.forecasting.service import ForecastingService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.enums import EntityStatus
from app.business.models import Product, ProductCategory, Retailer, SalesTransaction
from tests.conftest import make_user


async def seed_sales(session: AsyncSession, seeded) -> tuple[Product, Retailer, Retailer, Principal, Principal]:
    manager_user = await make_user(session, seeded, RoleName.MANAGER, "forecast-manager@test.local")
    first_owner = await make_user(session, seeded, RoleName.RETAILER, "forecast-r1@test.local")
    second_owner = await make_user(session, seeded, RoleName.RETAILER, "forecast-r2@test.local")
    category = ProductCategory(name="Forecast category", description="Test")
    session.add(category)
    await session.flush()
    product = Product(
        sku="FC-1",
        name="Forecast product",
        category_id=category.id,
        unit="piece",
        base_price=Decimal("20.00"),
        cost=Decimal("10.00"),
    )
    session.add(product)
    first = Retailer(user_id=first_owner.id, business_name="First retailer", status=EntityStatus.ACTIVE)
    second = Retailer(user_id=second_owner.id, business_name="Second retailer", status=EntityStatus.ACTIVE)
    session.add_all([first, second])
    await session.flush()

    start = date(2024, 1, 1)
    for offset in range(30):
        sold_on = start + timedelta(days=offset)
        session.add(
            SalesTransaction(
                retailer_id=first.id,
                product_id=product.id,
                quantity=10,
                amount=Decimal("200.00"),
                sold_on=sold_on,
            )
        )
        session.add(
            SalesTransaction(
                retailer_id=second.id,
                product_id=product.id,
                quantity=100,
                amount=Decimal("2000.00"),
                sold_on=sold_on,
            )
        )
    await session.commit()

    manager = Principal(user_id=manager_user.id, email=manager_user.email, role=RoleName.MANAGER)
    retailer = Principal(
        user_id=first_owner.id,
        email=first_owner.email,
        role=RoleName.RETAILER,
        retailer_id=first.id,
    )
    return product, first, second, manager, retailer


@pytest.mark.asyncio
async def test_forecasting_uses_xgboost_and_is_repeatable(session: AsyncSession, seeded) -> None:
    product, _, _, manager, retailer = await seed_sales(session, seeded)
    service = ForecastingService(session)

    first = await service.forecast(manager, product_id=product.id, horizon_days=7)
    second = await service.forecast(manager, product_id=product.id, horizon_days=7)

    assert first.products[0].method == "xgboost"
    assert len(first.products[0].points) == 7
    assert first.products[0].history_days == 30
    assert [point.predicted_units for point in first.products[0].points] == [
        point.predicted_units for point in second.products[0].points
    ]
    assert first.total_predicted_units > 0

    scoped = await service.forecast(retailer, product_id=product.id, horizon_days=7)
    assert scoped.scope.startswith("product:")
    assert scoped.products[0].avg_daily_units < first.products[0].avg_daily_units


@pytest.mark.asyncio
async def test_forecasting_agent_returns_citations_and_data(session: AsyncSession, seeded) -> None:
    product, _, _, manager, _ = await seed_sales(session, seeded)
    agent = ForecastingAgent(ForecastingService(session))

    result = await agent.run(_request(manager, product.id))

    assert result.agent == "forecasting"
    assert "units" in result.answer
    assert result.citations[0].source_id == str(product.id)
    assert result.data["products"][0]["method"] == "xgboost"


def _request(principal: Principal, product_id) -> AgentRequest:
    return AgentRequest(
        question="Forecast demand",
        principal=principal,
        metadata={"product_id": str(product_id), "horizon_days": "7"},
    )
