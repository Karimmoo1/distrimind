"""Determinism, relationships and seasonality of the synthetic dataset."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.business.models import Inventory, Order, OrderItem, Product, Retailer, SalesTransaction
from app.core.errors import ConflictError
from app.db.base import Base
from scripts.generate_synthetic_data import (
    GenerationOptions,
    SyntheticDataGenerator,
)
from scripts.seed_database import DemoPasswords, seed_demo_users, seed_roles
from tests.conftest import seeded

OPTIONS = GenerationOptions(
    seed=424242,
    anchor_date=date(2024, 12, 31),
    history_days=365,
    products_per_category=2,
    retailer_count=3,
    representative_count=2,
    warehouse_count=2,
    vehicle_count=2,
    order_history_days=60,
    orders_per_retailer=2,
    products_per_retailer=2,
)


async def generate_dataset(session: AsyncSession) -> dict:
    roles = await seed_roles(session)
    users = await seed_demo_users(
        session,
        roles,
        DemoPasswords("Manager-pass-1", "Rep-pass-1", "Retailer-pass-1"),
        retailer_count=OPTIONS.retailer_count,
        representative_count=OPTIONS.representative_count,
    )
    return {
        "users": users,
        "summary": await SyntheticDataGenerator(session, OPTIONS).generate(
            retailer_user_ids=users.retailer_user_ids,
            representative_user_ids=users.representative_user_ids,
            manager_user_id=users.manager_id,
        ),
    }


@pytest.mark.asyncio
async def test_generator_creates_consistent_dataset(session: AsyncSession, seeded: dict) -> None:
    generated = await generate_dataset(session)
    counts = generated["summary"].counts
    assert counts["products"] == 8 * OPTIONS.products_per_category
    assert counts["retailers"] == 3
    assert counts["sales_transactions"] == 365 * 2 * 3
    assert counts["orders"] == 6
    assert counts["inventory"] == 16 * 2

    retailer_ids = set((await session.scalars(select(Retailer.id))).all())
    sales_retailer_ids = set(
        (await session.scalars(select(SalesTransaction.retailer_id).distinct())).all()
    )
    assert sales_retailer_ids == retailer_ids

    order_ids = set((await session.scalars(select(Order.id))).all())
    item_order_ids = set((await session.scalars(select(OrderItem.order_id).distinct())).all())
    assert item_order_ids == order_ids

    inventory = (await session.scalars(select(Inventory))).all()
    assert any(row.available_quantity < 20 for row in inventory)
    assert any(row.available_quantity > 100 for row in inventory)


@pytest.mark.asyncio
async def test_sales_exhibit_seasonality(session: AsyncSession, seeded: dict) -> None:
    await generate_dataset(session)

    async def month_total(month: int) -> int:
        value = await session.scalar(
            select(func.coalesce(func.sum(SalesTransaction.quantity), 0)).where(
                func.extract("month", SalesTransaction.sold_on) == month
            )
        )
        return int(value or 0)

    assert await month_total(12) > await month_total(6)


async def fingerprint_of(
    session: AsyncSession,
) -> tuple[list[tuple[str, Decimal]], list[tuple[date, int, Decimal]]]:
    products = (await session.scalars(select(Product).order_by(Product.sku))).all()
    sales = (
        await session.scalars(
            select(SalesTransaction).order_by(
                SalesTransaction.sold_on,
                SalesTransaction.quantity,
                SalesTransaction.amount,
            )
        )
    ).all()
    return (
        [(product.sku, product.base_price) for product in products],
        [(row.sold_on, row.quantity, row.amount) for row in sales],
    )


@pytest.mark.asyncio
async def test_generator_is_reproducible_and_idempotent(
    session: AsyncSession, seeded: dict
) -> None:
    first = await generate_dataset(session)
    fingerprint = await fingerprint_of(session)

    with pytest.raises(ConflictError):
        await SyntheticDataGenerator(session, OPTIONS).generate(
            retailer_user_ids=first["users"].retailer_user_ids,
            representative_user_ids=first["users"].representative_user_ids,
            manager_user_id=first["users"].manager_id,
        )

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as second_session:
        await generate_dataset(second_session)
        assert await fingerprint_of(second_session) == fingerprint
    await engine.dispose()

    assert first["summary"].counts["products"] == 16
    assert len(fingerprint[1]) == OPTIONS.history_days * 2 * 3
