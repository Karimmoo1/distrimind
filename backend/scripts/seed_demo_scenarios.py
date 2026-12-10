"""Adds demo scenarios on top of the normal seed data (development only).

What it does (safe to run more than once):
  1. Creates PLANNED deliveries for TODAY, so "Plan delivery routes for today's
     orders" shows real vehicle routes instead of "0 stops".
  2. Sets a few products to very low stock in every warehouse, so "Which products
     are low on stock?" produces replenishment proposals (the manager approval demo).

Run (from the project folder):
  docker compose exec api python -m scripts.seed_demo_scenarios

Undo (puts nothing back by itself): run the normal seed again on a fresh database,
or delete the orders whose idempotency_key starts with "demo-scenario-".
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, time, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.business.enums import DeliveryStatus, OrderStatus
from app.business.models import Delivery, Inventory, Order, OrderItem, Product, Retailer
from app.core.config import get_settings

STOP_COUNT = 8  # deliveries planned for today
LOW_STOCK_PRODUCTS = 3  # products pushed below their reorder point
LOW_STOCK_UNITS = 3  # units left per warehouse for those products
KEY_PREFIX = "demo-scenario-"


async def add_planned_deliveries(session, today: date) -> int:
    retailers = (
        await session.scalars(
            select(Retailer)
            .where(Retailer.latitude.is_not(None), Retailer.longitude.is_not(None))
            .order_by(Retailer.business_name)
            .limit(STOP_COUNT)
        )
    ).all()
    products = (
        await session.scalars(select(Product).where(Product.is_active.is_(True)).order_by(Product.sku))
    ).all()
    if not retailers or len(products) < 3:
        return 0
    created = 0
    for index, retailer in enumerate(retailers):
        key = f"{KEY_PREFIX}{today.isoformat()}-{index + 1}"
        if await session.scalar(select(Order.id).where(Order.idempotency_key == key)):
            continue
        order = Order(
            retailer_id=retailer.id,
            status=OrderStatus.CONFIRMED,
            ordered_at=datetime.combine(today, time(hour=8), tzinfo=timezone.utc),
            required_by=today,
            idempotency_key=key,
        )
        session.add(order)
        await session.flush()
        total = Decimal("0")
        for offset in range(3):
            product = products[(index * 3 + offset) % len(products)]
            quantity = 6 + (index + offset) % 7
            line_total = (product.base_price * quantity).quantize(Decimal("0.01"))
            total += line_total
            session.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    quantity=quantity,
                    unit_price=product.base_price,
                    line_total=line_total,
                )
            )
        order.total_amount = total
        session.add(
            Delivery(
                order_id=order.id,
                retailer_id=retailer.id,
                vehicle_id=None,
                planned_date=today,
                status=DeliveryStatus.PLANNED,
                sequence=index + 1,
                latitude=retailer.latitude,
                longitude=retailer.longitude,
            )
        )
        created += 1
    return created


async def make_low_stock(session) -> list[str]:
    # The Inventory agent only reviews the products the Forecasting agent covers: the first
    # `forecast_max_products` active products ordered by SKU. Pick the LAST few of that window,
    # so they are really reviewed, while the first SKUs used in other demos stay in stock.
    window = get_settings().forecast_max_products
    products = (
        await session.scalars(
            select(Product)
            .where(Product.is_active.is_(True))
            .order_by(Product.sku)
            .offset(max(0, window - LOW_STOCK_PRODUCTS))
            .limit(LOW_STOCK_PRODUCTS)
        )
    ).all()
    changed: list[str] = []
    for product in products:
        rows = (await session.scalars(select(Inventory).where(Inventory.product_id == product.id))).all()
        for row in rows:
            row.quantity_on_hand = LOW_STOCK_UNITS
            row.reserved_quantity = 0
        changed.append(product.sku)
    return changed


async def main() -> None:
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("Demo scenarios are disabled in production environments")
    engine = create_async_engine(settings.database_url, future=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            today = date.today()
            deliveries = await add_planned_deliveries(session, today)
            low_stock = await make_low_stock(session)
            await session.commit()
        print(
            json.dumps(
                {"date": today.isoformat(), "new_planned_deliveries": deliveries, "low_stock_skus": low_stock},
                indent=2,
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
