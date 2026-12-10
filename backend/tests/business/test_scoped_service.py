"""Role and ownership boundaries for business data (service + HTTP)."""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.models import Retailer
from app.business.service import BusinessService
from app.core.errors import PermissionDeniedError
from scripts.generate_synthetic_data import GenerationOptions, SyntheticDataGenerator
from scripts.seed_database import DemoPasswords, seed_demo_users, seed_roles
from tests.conftest import auth_headers

OPTIONS = GenerationOptions(
    seed=777,
    anchor_date=date(2024, 6, 30),
    history_days=30,
    products_per_category=2,
    retailer_count=3,
    representative_count=2,
    warehouse_count=2,
    vehicle_count=2,
    order_history_days=30,
    orders_per_retailer=2,
    products_per_retailer=2,
)


async def prepare(session: AsyncSession) -> tuple[list[Retailer], Principal, Principal, Principal]:
    roles = await seed_roles(session)
    users = await seed_demo_users(
        session,
        roles,
        DemoPasswords("Manager-pass-1", "Rep-pass-1", "Retailer-pass-1"),
        retailer_count=OPTIONS.retailer_count,
        representative_count=OPTIONS.representative_count,
    )
    await SyntheticDataGenerator(session, OPTIONS).generate(
        retailer_user_ids=users.retailer_user_ids,
        representative_user_ids=users.representative_user_ids,
        manager_user_id=users.manager_id,
    )
    retailers = list((await session.scalars(select(Retailer).order_by(Retailer.business_name))).all())
    manager = Principal(user_id=users.manager_id, email="manager@distrimin.local", role=RoleName.MANAGER)
    rep = Principal(
        user_id=users.representative_user_ids[0],
        email="salesrep01@distrimin.local",
        role=RoleName.SALES_REP,
        assigned_retailer_ids=frozenset({retailers[0].id}),
    )
    retailer = Principal(
        user_id=users.retailer_user_ids[0],
        email="retailer01@distrimin.local",
        role=RoleName.RETAILER,
        retailer_id=retailers[0].id,
    )
    return retailers, manager, rep, retailer


@pytest.mark.asyncio
async def test_service_scopes_orders_and_sales(session: AsyncSession) -> None:
    retailers, manager, rep, retailer = await prepare(session)
    service = BusinessService(session)

    manager_orders = await service.orders(manager)
    assert {order.retailer_id for order in manager_orders} == {row.id for row in retailers}

    rep_orders = await service.orders(rep)
    assert {order.retailer_id for order in rep_orders} == {retailers[0].id}

    retailer_orders = await service.orders(retailer)
    assert {order.retailer_id for order in retailer_orders} == {retailers[0].id}

    with pytest.raises(PermissionDeniedError):
        await service.orders(rep, retailer_id=retailers[1].id)
    with pytest.raises(PermissionDeniedError):
        await service.sales(retailer, retailer_id=retailers[2].id)
    with pytest.raises(PermissionDeniedError):
        await service.inventory(retailer)

    assert len(await service.inventory(manager)) == 16 * 2


@pytest.mark.asyncio
async def test_http_enforces_retailer_ownership(session: AsyncSession, client: AsyncClient) -> None:
    retailers, _, _, _ = await prepare(session)
    headers = await auth_headers(client, "retailer01@distrimin.local", "Retailer-pass-1")

    own = await client.get("/api/v1/business/orders", headers=headers)
    assert own.status_code == 200, own.text
    assert {row["retailer_id"] for row in own.json()["data"]} == {str(retailers[0].id)}

    foreign = await client.get(
        "/api/v1/business/orders", params={"retailer_id": str(retailers[1].id)}, headers=headers
    )
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "PERMISSION_DENIED"

    forbidden_inventory = await client.get("/api/v1/business/inventory", headers=headers)
    assert forbidden_inventory.status_code == 403

    products = await client.get("/api/v1/business/products", headers=headers)
    assert products.status_code == 200
    assert len(products.json()["data"]) > 0
