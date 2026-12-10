"""Read-only data access for business analytics; every scope filter is explicit."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.enums import DeliveryStatus, OrderStatus
from app.business.models import (
    Delivery,
    Inventory,
    Order,
    OrderItem,
    PricingHistory,
    Product,
    ProductCategory,
    Retailer,
    SalesTransaction,
    Vehicle,
    Warehouse,
)


class BusinessRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def products(
        self, *, active_only: bool = True, limit: int = 200, offset: int = 0
    ) -> Sequence[Product]:
        statement = select(Product).order_by(Product.sku)
        if active_only:
            statement = statement.where(Product.is_active.is_(True))
        return (await self.session.scalars(statement.limit(limit).offset(offset))).all()

    async def products_by_category(
        self, category_id: uuid.UUID, *, limit: int, offset: int
    ) -> Sequence[Product]:
        statement = (
            select(Product)
            .where(Product.category_id == category_id, Product.is_active.is_(True))
            .order_by(Product.sku)
        )
        return (await self.session.scalars(statement.limit(limit).offset(offset))).all()

    async def product_by_id(self, product_id: uuid.UUID) -> Product | None:
        return await self.session.scalar(select(Product).where(Product.id == product_id))

    async def category_by_name(self, name: str) -> ProductCategory | None:
        return await self.session.scalar(
            select(ProductCategory).where(ProductCategory.name == name)
        )

    async def retailer_by_id(self, retailer_id: uuid.UUID) -> Retailer | None:
        return await self.session.scalar(select(Retailer).where(Retailer.id == retailer_id))

    async def retailer_ids(self) -> list[uuid.UUID]:
        return list((await self.session.scalars(select(Retailer.id))).all())

    async def retailers_by_ids(self, retailer_ids: set[uuid.UUID]) -> Sequence[Retailer]:
        if not retailer_ids:
            return []
        return (
            await self.session.scalars(
                select(Retailer)
                .where(Retailer.id.in_(retailer_ids))
                .order_by(Retailer.business_name)
            )
        ).all()

    async def categories(self) -> Sequence[ProductCategory]:
        return (await self.session.scalars(select(ProductCategory).order_by(ProductCategory.name))).all()

    async def sales(
        self,
        *,
        product_id: uuid.UUID | None = None,
        retailer_id: uuid.UUID | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 10_000,
    ) -> Sequence[SalesTransaction]:
        statement = select(SalesTransaction).order_by(SalesTransaction.sold_on)
        if product_id is not None:
            statement = statement.where(SalesTransaction.product_id == product_id)
        if retailer_id is not None:
            statement = statement.where(SalesTransaction.retailer_id == retailer_id)
        if from_date is not None:
            statement = statement.where(SalesTransaction.sold_on >= from_date)
        if to_date is not None:
            statement = statement.where(SalesTransaction.sold_on <= to_date)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def orders(
        self,
        *,
        retailer_id: uuid.UUID | None = None,
        status: OrderStatus | None = None,
        limit: int = 500,
    ) -> Sequence[Order]:
        statement = select(Order).order_by(Order.ordered_at.desc())
        if retailer_id is not None:
            statement = statement.where(Order.retailer_id == retailer_id)
        if status is not None:
            statement = statement.where(Order.status == status)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def orders_for_retailers(
        self,
        retailer_ids: set[uuid.UUID],
        *,
        status: OrderStatus | None = None,
        limit: int = 500,
    ) -> Sequence[Order]:
        if not retailer_ids:
            return []
        statement = (
            select(Order)
            .where(Order.retailer_id.in_(retailer_ids))
            .order_by(Order.ordered_at.desc())
        )
        if status is not None:
            statement = statement.where(Order.status == status)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def sales_for_retailers(
        self,
        retailer_ids: set[uuid.UUID],
        *,
        product_id: uuid.UUID | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 10_000,
    ) -> Sequence[SalesTransaction]:
        if not retailer_ids:
            return []
        statement = (
            select(SalesTransaction)
            .where(SalesTransaction.retailer_id.in_(retailer_ids))
            .order_by(SalesTransaction.sold_on)
        )
        if product_id is not None:
            statement = statement.where(SalesTransaction.product_id == product_id)
        if from_date is not None:
            statement = statement.where(SalesTransaction.sold_on >= from_date)
        if to_date is not None:
            statement = statement.where(SalesTransaction.sold_on <= to_date)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def inventory(
        self, *, product_id: uuid.UUID | None = None
    ) -> Sequence[Inventory]:
        statement = select(Inventory)
        if product_id is not None:
            statement = statement.where(Inventory.product_id == product_id)
        return (await self.session.scalars(statement)).all()

    async def warehouses(self) -> Sequence[Warehouse]:
        return (await self.session.scalars(select(Warehouse).order_by(Warehouse.name))).all()

    async def vehicles(self) -> Sequence[Vehicle]:
        return (await self.session.scalars(select(Vehicle).where(Vehicle.is_active.is_(True)))).all()

    async def deliveries(
        self,
        *,
        planned_from: date | None = None,
        planned_to: date | None = None,
        status: DeliveryStatus | None = None,
        limit: int = 1_000,
    ) -> Sequence[Delivery]:
        statement = select(Delivery).order_by(Delivery.planned_date, Delivery.sequence)
        if planned_from is not None:
            statement = statement.where(Delivery.planned_date >= planned_from)
        if planned_to is not None:
            statement = statement.where(Delivery.planned_date <= planned_to)
        if status is not None:
            statement = statement.where(Delivery.status == status)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def order_items_for_orders(
        self, order_ids: set[uuid.UUID], *, limit: int = 5_000
    ) -> Sequence[OrderItem]:
        if not order_ids:
            return []
        statement = (
            select(OrderItem)
            .where(OrderItem.order_id.in_(order_ids))
            .order_by(OrderItem.order_id, OrderItem.product_id)
            .limit(limit)
        )
        return (await self.session.scalars(statement)).all()

    async def deliveries_for_retailers(
        self,
        retailer_ids: set[uuid.UUID],
        *,
        planned_from: date | None = None,
        planned_to: date | None = None,
        status: DeliveryStatus | None = None,
        limit: int = 1_000,
    ) -> Sequence[Delivery]:
        if not retailer_ids:
            return []
        statement = (
            select(Delivery)
            .where(Delivery.retailer_id.in_(retailer_ids))
            .order_by(Delivery.planned_date, Delivery.sequence)
        )
        if planned_from is not None:
            statement = statement.where(Delivery.planned_date >= planned_from)
        if planned_to is not None:
            statement = statement.where(Delivery.planned_date <= planned_to)
        if status is not None:
            statement = statement.where(Delivery.status == status)
        return (await self.session.scalars(statement.limit(limit))).all()

    async def pricing_history(self, product_id: uuid.UUID) -> Sequence[PricingHistory]:
        return (
            await self.session.scalars(
                select(PricingHistory)
                .where(PricingHistory.product_id == product_id)
                .order_by(PricingHistory.effective_from.desc())
            )
        ).all()
