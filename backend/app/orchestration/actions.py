"""Approved business-change execution with an idempotency guard.

Every action here mutates normalized business tables through the ORM; no approval
merely flips a flag while leaving the underlying business data unchanged.
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.enums import OperationType
from app.approvals.models import ApprovalRequest, AuditLog
from app.auth.dependencies import Principal
from app.business.enums import DeliveryStatus, OrderStatus
from app.business.models import (
    Delivery,
    Inventory,
    Order,
    PricingHistory,
    Product,
    Vehicle,
    Warehouse,
)
from app.chat.enums import AuditAction
from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, ValidationError
from app.db.base import utcnow

MAX_ACTION_QUANTITY = 100_000


class ActionExecutor:
    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    async def execute(
        self,
        approval: ApprovalRequest,
        actions: list[dict[str, Any]],
        *,
        approver: Principal,
    ) -> dict[str, Any]:
        """Apply all actions once and persist the result on the approval row."""
        if approval.executed_at is not None:
            return {
                "already_executed": True,
                "actions": approval.execution_result or {"actions": []},
            }
        approver.require_manager()
        outcomes: list[dict[str, Any]] = []
        for action in actions:
            operation = action.get("type")
            if operation == OperationType.PRICE_CHANGE.value:
                outcomes.append(
                    await self._apply_price_change(approval, action, approver)
                )
            elif operation == OperationType.REORDER.value:
                outcomes.append(await self._apply_reorder(approval, action))
            elif operation == OperationType.ROUTE_DISPATCH.value:
                outcomes.append(await self._apply_route_dispatch(action))
            else:
                raise ValidationError(f"Unsupported approved operation: {operation}")

        result = {"actions": outcomes}
        approval.executed_at = utcnow()
        approval.execution_result = result
        self.session.add(
            AuditLog(
                actor_user_id=approver.user_id,
                action=AuditAction.APPROVAL_EXECUTED.value,
                resource_type="approval",
                resource_id=str(approval.id),
                details={
                    "execution_id": str(approval.execution_id),
                    "operation_count": len(outcomes),
                },
            )
        )
        await self.session.commit()
        return result

    @staticmethod
    def _uuid(value: Any, field: str) -> uuid.UUID:
        try:
            return uuid.UUID(str(value))
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{field} must be a UUID") from exc

    @staticmethod
    def _decimal(value: Any, field: str) -> Decimal:
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError) as exc:
            raise ValidationError(f"{field} must be a decimal number") from exc

    async def _product(self, product_id: uuid.UUID) -> Product:
        product = await self.session.get(Product, product_id)
        if product is None:
            raise ValidationError("Product for approved action no longer exists")
        return product

    async def _apply_price_change(
        self,
        approval: ApprovalRequest,
        action: dict[str, Any],
        approver: Principal,
    ) -> dict[str, Any]:
        product = await self._product(self._uuid(action.get("product_id"), "product_id"))
        new_price = self._decimal(action.get("new_price"), "new_price")
        if new_price <= 0:
            raise ValidationError("Approved price must be positive")
        margin_fraction = Decimal(str(self.settings.min_profit_margin_pct)) / Decimal("100")
        min_price = product.cost / (Decimal("1") - margin_fraction)
        if new_price < min_price:
            raise ValidationError(
                "Approved price violates the configured minimum profit margin"
            )
        old_price = product.base_price
        product.base_price = new_price
        self.session.add(
            PricingHistory(
                product_id=product.id,
                old_price=old_price,
                new_price=new_price,
                changed_by=approval.requested_by,
                approved_by=approver.user_id,
                reason=approval.reason or "Approved pricing action",
            )
        )
        return {
            "type": OperationType.PRICE_CHANGE.value,
            "product_id": str(product.id),
            "sku": product.sku,
            "old_price": str(old_price),
            "new_price": str(new_price),
        }

    async def _apply_reorder(
        self,
        approval: ApprovalRequest,
        action: dict[str, Any],
    ) -> dict[str, Any]:
        product = await self._product(self._uuid(action.get("product_id"), "product_id"))
        warehouse_id = self._uuid(action.get("warehouse_id"), "warehouse_id")
        warehouse = await self.session.get(Warehouse, warehouse_id)
        if warehouse is None:
            raise ValidationError("Warehouse for approved reorder no longer exists")
        quantity = int(action.get("quantity", 0))
        if quantity <= 0 or quantity > MAX_ACTION_QUANTITY:
            raise ValidationError("Approved reorder quantity is outside the allowed range")

        row = await self.session.scalar(
            select(Inventory).where(
                Inventory.product_id == product.id,
                Inventory.warehouse_id == warehouse.id,
            )
        )
        if row is None:
            row = Inventory(
                product_id=product.id,
                warehouse_id=warehouse.id,
                quantity_on_hand=0,
                reserved_quantity=0,
            )
            self.session.add(row)
            await self.session.flush()
        new_quantity = row.quantity_on_hand + quantity
        if new_quantity - row.reserved_quantity > warehouse.capacity_units:
            raise ConflictError("Approved reorder exceeds warehouse capacity")
        row.quantity_on_hand = new_quantity
        return {
            "type": OperationType.REORDER.value,
            "product_id": str(product.id),
            "sku": product.sku,
            "warehouse_id": str(warehouse.id),
            "quantity_added": quantity,
            "quantity_on_hand": new_quantity,
            "requested_by": str(approval.requested_by),
        }

    async def _apply_route_dispatch(self, action: dict[str, Any]) -> dict[str, Any]:
        routes = action.get("routes")
        if not isinstance(routes, list) or not routes:
            raise ValidationError("Approved route dispatch has no routes")
        dispatched: list[dict[str, Any]] = []
        for route in routes:
            vehicle_id = self._uuid(route.get("vehicle_id"), "vehicle_id")
            vehicle = await self.session.get(Vehicle, vehicle_id)
            if vehicle is None or not vehicle.is_active:
                raise ValidationError("Approved route uses an inactive or missing vehicle")
            stops = route.get("stops") or []
            if not isinstance(stops, list):
                raise ValidationError("Approved route stops must be a list")
            for stop in stops:
                delivery_id = self._uuid(stop.get("delivery_id"), "delivery_id")
                delivery = await self.session.get(Delivery, delivery_id)
                if delivery is None:
                    raise ValidationError("Approved route references a missing delivery")
                if delivery.status != DeliveryStatus.PLANNED:
                    raise ConflictError(
                        f"Delivery {delivery.id} is already {delivery.status.value}"
                    )
                delivery.status = DeliveryStatus.IN_TRANSIT
                delivery.vehicle_id = vehicle.id
                delivery.sequence = int(stop.get("sequence", 0)) or None
                if stop.get("distance_km") is not None:
                    delivery.distance_km = self._decimal(
                        stop["distance_km"], "distance_km"
                    )
                order = await self.session.get(Order, delivery.order_id)
                if order is not None:
                    order.status = OrderStatus.SHIPPED
                dispatched.append({"delivery_id": str(delivery.id), "vehicle_id": str(vehicle.id)})
        return {
            "type": OperationType.ROUTE_DISPATCH.value,
            "dispatched": dispatched,
            "stop_count": len(dispatched),
        }
