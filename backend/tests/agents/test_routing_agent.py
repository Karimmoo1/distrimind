"""Routing agent tests: capacity, scope and deterministic assignment."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.routing.agent import RoutingAgent
from app.agents.routing.service import RoutingService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.enums import DeliveryStatus, EntityStatus, OrderStatus
from app.business.models import (
    Delivery,
    Order,
    OrderItem,
    Product,
    ProductCategory,
    Retailer,
    RetailerAssignment,
    SalesRepresentative,
    Vehicle,
    Warehouse,
)
from tests.conftest import make_user


async def seed_routes(session: AsyncSession, seeded):
    manager_user = await make_user(session, seeded, RoleName.MANAGER, "route-manager@test.local")
    rep_user = await make_user(session, seeded, RoleName.SALES_REP, "route-rep@test.local")
    owner_one = await make_user(session, seeded, RoleName.RETAILER, "route-r1@test.local")
    owner_two = await make_user(session, seeded, RoleName.RETAILER, "route-r2@test.local")

    category = ProductCategory(name="Routing category")
    session.add(category)
    await session.flush()
    product = Product(
        sku="RT-1",
        name="Route product",
        category_id=category.id,
        base_price=Decimal("10.00"),
        cost=Decimal("5.00"),
    )
    warehouse = Warehouse(name="Depot", latitude=Decimal("30.0"), longitude=Decimal("31.0"))
    session.add_all([product, warehouse])
    retailer_one = Retailer(
        user_id=owner_one.id,
        business_name="Near retailer",
        latitude=Decimal("30.1"),
        longitude=Decimal("31.1"),
        status=EntityStatus.ACTIVE,
    )
    retailer_two = Retailer(
        user_id=owner_two.id,
        business_name="Far retailer",
        latitude=Decimal("30.9"),
        longitude=Decimal("31.9"),
        status=EntityStatus.ACTIVE,
    )
    session.add_all([retailer_one, retailer_two])
    await session.flush()

    representative = SalesRepresentative(user_id=rep_user.id, manager_id=manager_user.id)
    session.add(representative)
    await session.flush()
    session.add(
        RetailerAssignment(
            retailer_id=retailer_one.id,
            sales_representative_id=representative.id,
            is_active=True,
        )
    )
    session.add_all(
        [
            Vehicle(plate_number="V-1", driver_name="Driver One", capacity_units=20),
            Vehicle(plate_number="V-2", driver_name="Driver Two", capacity_units=20),
        ]
    )
    planned = datetime(2024, 3, 1, tzinfo=timezone.utc).date()
    deliveries = []
    for retailer, quantity in ((retailer_one, 10), (retailer_two, 15)):
        order = Order(
            retailer_id=retailer.id,
            status=OrderStatus.PENDING,
            ordered_at=datetime(2024, 2, 28, tzinfo=timezone.utc),
            total_amount=Decimal(str(quantity * 10)),
        )
        session.add(order)
        await session.flush()
        session.add(
            OrderItem(
                order_id=order.id,
                product_id=product.id,
                quantity=quantity,
                unit_price=Decimal("10.00"),
                line_total=Decimal(str(quantity * 10)),
            )
        )
        deliveries.append(
            Delivery(
                order_id=order.id,
                retailer_id=retailer.id,
                planned_date=planned,
                status=DeliveryStatus.PLANNED,
            )
        )
    session.add_all(deliveries)
    await session.commit()
    assert (await session.scalars(select(OrderItem))).all()

    manager = Principal(user_id=manager_user.id, email=manager_user.email, role=RoleName.MANAGER)
    rep = Principal(
        user_id=rep_user.id,
        email=rep_user.email,
        role=RoleName.SALES_REP,
        sales_representative_id=representative.id,
        assigned_retailer_ids=frozenset({retailer_one.id}),
    )
    return manager, rep, planned, warehouse.id


@pytest.mark.asyncio
async def test_routing_optimizes_scoped_deliveries_with_capacity(
    session: AsyncSession, seeded
) -> None:
    manager, rep, planned, depot_id = await seed_routes(session, seeded)
    service = RoutingService(session)

    plan = await service.optimize(manager, planned_date=planned)
    assigned_ids = {
        stop.delivery_id for route in plan.routes for stop in route.stops
    }
    assert plan.method == "ortools_cvrp"
    assert plan.depot_warehouse_id == depot_id
    assert plan.total_assigned_stops == 2
    assert len(assigned_ids) == 2
    assert all(route.total_units <= route.capacity_units for route in plan.routes)
    assert all(
        route.stops[index].sequence == index + 1
        for route in plan.routes
        for index in range(len(route.stops))
    )

    scoped = await service.optimize(rep, planned_date=planned)
    assert scoped.total_assigned_stops == 1

    agent_result = await RoutingAgent(service).run(
        AgentRequest(
            question="Plan deliveries",
            principal=manager,
            metadata={"planned_date": planned.isoformat()},
        )
    )
    assert agent_result.agent == "routing"
    assert agent_result.data["total_assigned_stops"] == 2
