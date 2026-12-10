"""Narrow, schema-bound SQL tools for the Retailer Agent.

These tools never accept SQL, file paths or URLs. Every query goes through
BusinessService, which derives a retailer allow-list from the authenticated
Principal before touching the database. Each tool is a closure over one agent
run, so there is no cross-request state.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from langchain_core.tools import BaseTool, StructuredTool
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal
from app.business.enums import OrderStatus
from app.business.models import Product
from app.business.service import BusinessService
from app.core.errors import ValidationError
from app.core.logging import get_logger
from app.db.base import ensure_aware

logger = get_logger(__name__)

MAX_TOOL_ROWS = 25
MAX_ORDERS_SCANNED = 1_000


def _payload(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _parse_retailer_id(principal: Principal, value: str | None) -> uuid.UUID | None:
    if value is None or not value.strip():
        return None
    try:
        retailer_id = uuid.UUID(value)
    except ValueError as exc:
        raise ValidationError("retailer_id must be a UUID") from exc
    principal.require_retailer_access(retailer_id)
    return retailer_id


def _product_dict(product: Product) -> dict[str, object]:
    return {
        "id": str(product.id),
        "sku": product.sku,
        "name": product.name,
        "price": str(product.base_price),
        "unit": product.unit,
        "active": product.is_active,
        "description": product.description or "",
    }


@dataclass
class _ProductStats:
    """Running totals for one product while ranking purchase history."""

    order_ids: set[uuid.UUID] = field(default_factory=set)
    units: int = 0
    value: Decimal = Decimal("0")
    last_ordered_at: datetime | None = None


def _find_products(products: Sequence[Product], name: str | None, sku: str | None) -> list[Product]:
    return [
        product
        for product in products
        if (sku and product.sku.lower() == sku.lower())
        or (name and name.lower() in product.name.lower())
    ][:MAX_TOOL_ROWS]


def build_retailer_tools(session: AsyncSession, principal: Principal) -> list[BaseTool]:
    """Create the only tools the retailer agent is allowed to call."""
    service = BusinessService(session)

    async def lookup_product(sku: str | None = None, name: str | None = None) -> str:
        """Look up product details by exact SKU or partial product name."""
        if not sku and not name:
            raise ValidationError("Provide sku or name")
        products = await service.products(limit=500)
        matches = _find_products(products, name, sku)
        if not matches:
            return _payload({"count": 0, "products": [], "message": "No matching product found"})
        return _payload(
            {"count": len(matches), "products": [_product_dict(product) for product in matches]}
        )

    async def lookup_purchase_history(
        product_name: str | None = None,
        days: int | None = None,
        retailer_id: str | None = None,
        limit: int = 10,
    ) -> str:
        """Rank the products ordered most often, from the caller's own order lines."""
        if days is not None and (days < 1 or days > 3_650):
            raise ValidationError("days must be between 1 and 3650")
        if limit < 1 or limit > MAX_TOOL_ROWS:
            raise ValidationError(f"limit must be between 1 and {MAX_TOOL_ROWS}")
        scoped_id = _parse_retailer_id(principal, retailer_id)
        # Scoped by the service: a retailer only ever sees their own orders.
        orders = list(
            await service.orders(principal, retailer_id=scoped_id, limit=MAX_ORDERS_SCANNED)
        )
        # No "from today" window unless the user asked for a recent period.
        if days is not None:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)
            orders = [order for order in orders if ensure_aware(order.ordered_at) >= cutoff]
        ordered_at = {order.id: ensure_aware(order.ordered_at) for order in orders}
        items = await service.order_items_for_orders(principal, set(ordered_at))

        catalog = {product.id: product for product in await service.products(limit=500)}
        wanted: set[uuid.UUID] | None = None
        if product_name:
            wanted = {p.id for p in _find_products(list(catalog.values()), product_name, None)}
            if not wanted:
                return _payload(
                    {"window_days": days, "products": [], "message": "No matching product found"}
                )

        stats: dict[uuid.UUID, _ProductStats] = {}
        for item in items:
            if wanted is not None and item.product_id not in wanted:
                continue
            entry = stats.setdefault(item.product_id, _ProductStats())
            entry.order_ids.add(item.order_id)
            entry.units += int(item.quantity)
            entry.value += Decimal(str(item.line_total))
            when = ordered_at[item.order_id]
            if entry.last_ordered_at is None or when > entry.last_ordered_at:
                entry.last_ordered_at = when

        def sku_of(product_id: uuid.UUID) -> str:
            product = catalog.get(product_id)
            return product.sku if product is not None else ""

        # Most orders first, then most units, then SKU so the order is stable.
        ranked = sorted(
            stats.items(),
            key=lambda pair: (-len(pair[1].order_ids), -pair[1].units, sku_of(pair[0])),
        )
        rows = [
            {
                "product_id": str(product_id),
                "sku": sku_of(product_id),
                "name": catalog[product_id].name if product_id in catalog else "",
                "times_ordered": len(entry.order_ids),
                "total_units": entry.units,
                "total_value": str(entry.value),
                "last_ordered_at": str(entry.last_ordered_at),
            }
            for product_id, entry in ranked[:limit]
        ]
        return _payload(
            {
                "window_days": days,
                "orders_considered": len(orders),
                "products_found": len(stats),
                "products": rows,
            }
        )

    async def lookup_orders(
        status: str | None = None,
        retailer_id: str | None = None,
        limit: int = 10,
    ) -> str:
        """List orders visible to the authenticated user, newest first."""
        if limit < 1 or limit > MAX_TOOL_ROWS:
            raise ValidationError(f"limit must be between 1 and {MAX_TOOL_ROWS}")
        order_status: OrderStatus | None = None
        if status:
            try:
                order_status = OrderStatus(status.strip().upper())
            except ValueError as exc:
                raise ValidationError(f"Unknown order status: {status}") from exc
        scoped_id = _parse_retailer_id(principal, retailer_id)
        orders = await service.orders(
            principal, retailer_id=scoped_id, status=order_status, limit=limit
        )
        rows = [
            {
                "id": str(order.id),
                "status": order.status.value if hasattr(order.status, "value") else str(order.status),
                "total_amount": str(order.total_amount),
                "ordered_at": str(order.ordered_at),
            }
            for order in orders
        ]
        return _payload({"count": len(rows), "orders": rows})

    tools: list[BaseTool] = [
        StructuredTool.from_function(
            coroutine=lookup_product,
            name="lookup_product",
            description="Look up product details by SKU or name. Returns only catalog data.",
        ),
        StructuredTool.from_function(
            coroutine=lookup_purchase_history,
            name="lookup_purchase_history",
            description=(
                "Rank the products the authenticated retailer (or assigned retailers) "
                "ordered most often, from their order lines. Leave days empty unless "
                "the user asks about a recent period."
            ),
        ),
        StructuredTool.from_function(
            coroutine=lookup_orders,
            name="lookup_orders",
            description="List orders visible to the authenticated user. Never accepts raw SQL.",
        ),
    ]
    logger.debug(
        "retailer_tools_built", extra={"count": len(tools), "user_id": str(principal.user_id)}
    )
    return tools
