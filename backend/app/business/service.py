"""Business read use cases with backend-enforced principal scoping.

Every method that touches retailer-owned data resolves an explicit allow-list
from the Principal. Agents and API routers share this service, so a tool can
never bypass the role and ownership checks.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal
from app.auth.enums import RoleName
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
from app.business.repository import BusinessRepository
from app.core.errors import PermissionDeniedError, ResourceNotFoundError

ANALYST_ROLES = {RoleName.MANAGER, RoleName.SALES_REP}


class BusinessService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = BusinessRepository(session)

    async def _scoped_retailer_ids(
        self, principal: Principal, retailer_id: uuid.UUID | None = None
    ) -> set[uuid.UUID]:
        if retailer_id is not None:
            principal.require_retailer_access(retailer_id)
            if await self.repo.retailer_by_id(retailer_id) is None:
                raise ResourceNotFoundError("Retailer does not exist")
            return {retailer_id}
        if principal.is_manager:
            return set(await self.repo.retailer_ids())
        if principal.is_retailer:
            if principal.retailer_id is None:
                raise PermissionDeniedError("Retailer profile is not linked to this account")
            return {principal.retailer_id}
        if principal.is_sales_rep:
            return set(principal.assigned_retailer_ids)
        raise PermissionDeniedError("Unsupported role for business data access")

    def _require_analyst(self, principal: Principal) -> None:
        principal.require_role(ANALYST_ROLES)

    async def categories(self) -> Sequence[ProductCategory]:
        return await self.repo.categories()

    async def products(
        self, *, category_id: uuid.UUID | None = None, limit: int = 100, offset: int = 0
    ) -> Sequence[Product]:
        if category_id is not None:
            if not any(category.id == category_id for category in await self.repo.categories()):
                raise ResourceNotFoundError("Product category does not exist")
        if category_id is not None:
            return await self.repo.products_by_category(category_id, limit=limit, offset=offset)
        return await self.repo.products(limit=limit, offset=offset)

    async def product(self, product_id: uuid.UUID) -> Product:
        product = await self.repo.product_by_id(product_id)
        if product is None:
            raise ResourceNotFoundError("Product does not exist")
        return product

    async def retailers(self, principal: Principal) -> Sequence[Retailer]:
        return await self.repo.retailers_by_ids(await self._scoped_retailer_ids(principal))

    async def orders(
        self,
        principal: Principal,
        *,
        retailer_id: uuid.UUID | None = None,
        status: OrderStatus | None = None,
        limit: int = 100,
    ) -> Sequence[Order]:
        return await self.repo.orders_for_retailers(
            await self._scoped_retailer_ids(principal, retailer_id), status=status, limit=limit
        )

    async def sales(
        self,
        principal: Principal,
        *,
        retailer_id: uuid.UUID | None = None,
        product_id: uuid.UUID | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 5_000,
    ) -> Sequence[SalesTransaction]:
        return await self.repo.sales_for_retailers(
            await self._scoped_retailer_ids(principal, retailer_id),
            product_id=product_id,
            from_date=from_date,
            to_date=to_date,
            limit=limit,
        )

    async def order_items_for_orders(
        self, principal: Principal, order_ids: set[uuid.UUID]
    ) -> Sequence[OrderItem]:
        """Return line items only for orders inside the caller's retailer scope."""
        if not order_ids:
            return []
        allowed_ids = {
            order.id
            for order in await self.orders(principal, limit=max(500, len(order_ids) * 2))
        }
        return await self.repo.order_items_for_orders(order_ids & allowed_ids)

    async def inventory(
        self, principal: Principal, *, product_id: uuid.UUID | None = None
    ) -> Sequence[Inventory]:
        self._require_analyst(principal)
        return await self.repo.inventory(product_id=product_id)

    async def warehouses(self, principal: Principal) -> Sequence[Warehouse]:
        self._require_analyst(principal)
        return await self.repo.warehouses()

    async def vehicles(self, principal: Principal) -> Sequence[Vehicle]:
        self._require_analyst(principal)
        return await self.repo.vehicles()

    async def deliveries(
        self,
        principal: Principal,
        *,
        planned_from: date | None = None,
        planned_to: date | None = None,
        status: DeliveryStatus | None = None,
        limit: int = 500,
    ) -> Sequence[Delivery]:
        self._require_analyst(principal)
        return await self.repo.deliveries_for_retailers(
            await self._scoped_retailer_ids(principal),
            planned_from=planned_from,
            planned_to=planned_to,
            status=status,
            limit=limit,
        )

    async def pricing_history(
        self, principal: Principal, product_id: uuid.UUID
    ) -> Sequence[PricingHistory]:
        self._require_analyst(principal)
        await self.product(product_id)
        return await self.repo.pricing_history(product_id)
