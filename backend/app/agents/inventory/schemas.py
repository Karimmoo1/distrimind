"""Validated outputs of the inventory replenishment service."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class ReorderRecommendation(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    available_units: int
    forecast_units: float
    daily_demand_units: float
    safety_stock_units: int
    reorder_point_units: int
    target_stock_units: int
    reorder_quantity: int
    estimated_cost: Decimal
    days_of_cover: float | None = None
    turnover_ratio: float | None = None
    low_stock: bool


class InventoryResult(BaseModel):
    generated_at: datetime
    horizon_days: int
    lead_time_days: int
    scope: str
    recommendations: list[ReorderRecommendation]
    low_stock_count: int = Field(ge=0)
    total_reorder_units: int = Field(ge=0)
    total_estimated_cost: Decimal = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
