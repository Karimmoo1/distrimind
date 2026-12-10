"""Inventory agent tests: reorder math, analyst scope and auditability."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.inventory.agent import InventoryAgent
from app.agents.inventory.service import InventoryService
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
from app.core.errors import PermissionDeniedError
from tests.conftest import make_user


@pytest.mark.asyncio
async def test_inventory_replenishment_uses_forecast_and_configured_rules(
    session: AsyncSession, seeded
) -> None:
    manager_user = await make_user(session, seeded, RoleName.MANAGER, "inventory-manager@test.local")
    retailer_user = await make_user(session, seeded, RoleName.RETAILER, "inventory-r1@test.local")
    category = ProductCategory(name="Inventory category")
    session.add(category)
    await session.flush()
    low_product = Product(
        sku="INV-LOW", name="Low stock", category_id=category.id,
        base_price=Decimal("25.00"), cost=Decimal("10.00"),
    )
    high_product = Product(
        sku="INV-HIGH", name="High stock", category_id=category.id,
        base_price=Decimal("25.00"), cost=Decimal("10.00"),
    )
    session.add_all([low_product, high_product])
    retailer = Retailer(user_id=retailer_user.id, business_name="Inventory retailer")
    warehouse = Warehouse(name="Central", latitude=Decimal("30.0"), longitude=Decimal("31.0"))
    session.add_all([retailer, warehouse])
    await session.flush()
    session.add_all(
        [
            Inventory(product_id=low_product.id, warehouse_id=warehouse.id, quantity_on_hand=5, reserved_quantity=0),
            Inventory(product_id=high_product.id, warehouse_id=warehouse.id, quantity_on_hand=5_000, reserved_quantity=0),
        ]
    )
    start = date(2024, 2, 1)
    for offset in range(30):
        for product in (low_product, high_product):
            session.add(
                SalesTransaction(
                    retailer_id=retailer.id,
                    product_id=product.id,
                    quantity=10,
                    amount=Decimal("250.00"),
                    sold_on=start + timedelta(days=offset),
                )
            )
    await session.commit()

    manager = Principal(user_id=manager_user.id, email=manager_user.email, role=RoleName.MANAGER)
    repo_principal = Principal(
        user_id=retailer_user.id,
        email=retailer_user.email,
        role=RoleName.RETAILER,
        retailer_id=retailer.id,
    )
    service = InventoryService(session)

    with pytest.raises(PermissionDeniedError):
        await service.replenish(repo_principal)

    result = await service.replenish(manager, product_id=low_product.id, horizon_days=30)
    review = result.recommendations[0]
    assert review.low_stock is True
    assert review.available_units == 5
    assert review.reorder_point_units == 140
    assert review.target_stock_units == 440
    assert review.reorder_quantity == 435
    assert review.estimated_cost == Decimal("4350.00")

    agent_result = await InventoryAgent(service).run(
        AgentRequest(
            question="What should we reorder?",
            principal=manager,
            metadata={"product_id": str(low_product.id)},
        )
    )
    assert agent_result.metadata["approval_required"] == "true"
    assert agent_result.agent == "inventory"
