"""Read models for business data exposed to authenticated users and agents."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CategoryResult(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None = None


class ProductResult(ORMModel):
    id: uuid.UUID
    sku: str
    name: str
    category_id: uuid.UUID
    unit: str
    base_price: Decimal
    cost: Decimal
    description: str | None = None
    is_active: bool


class RetailerResult(ORMModel):
    id: uuid.UUID
    business_name: str
    city: str | None = None
    status: str
    contact_email: str | None = None


class OrderResult(ORMModel):
    id: uuid.UUID
    retailer_id: uuid.UUID
    status: str
    ordered_at: datetime
    required_by: date | None = None
    total_amount: Decimal


class SalesTransactionResult(ORMModel):
    id: uuid.UUID
    retailer_id: uuid.UUID
    product_id: uuid.UUID
    quantity: int
    amount: Decimal
    sold_on: date
    channel: str


class InventoryResult(ORMModel):
    id: uuid.UUID
    product_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity_on_hand: int
    reserved_quantity: int
    available_quantity: int


class DeliveryResult(ORMModel):
    id: uuid.UUID
    order_id: uuid.UUID
    retailer_id: uuid.UUID
    vehicle_id: uuid.UUID | None = None
    planned_date: date
    status: str
    distance_km: Decimal | None = None
    sequence: int | None = None


class PricingHistoryResult(ORMModel):
    id: uuid.UUID
    product_id: uuid.UUID
    old_price: Decimal
    new_price: Decimal
    effective_from: datetime
    reason: str | None = None
