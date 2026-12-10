"""Validated outputs of the pricing service."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class PriceReview(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    current_price: Decimal = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    margin_pct: float
    min_allowed_price: Decimal
    recent_avg_selling_price: Decimal | None = None
    discount_from_base_pct: float = 0.0
    status: str
    recommended_price: Decimal
    rationale: str
    forecast_units: float = 0.0
    projected_revenue_delta: Decimal = Decimal("0")


class ProposedPriceEvaluation(BaseModel):
    product_id: uuid.UUID
    proposed_price: Decimal = Field(gt=0)
    margin_pct: float
    discount_from_base_pct: float
    min_allowed_price: Decimal
    viable: bool
    reasons: list[str]


class PricingResult(BaseModel):
    generated_at: datetime
    scope: str
    min_margin_pct: float
    max_discount_pct: float
    reviews: list[PriceReview]
    proposed_price_evaluation: ProposedPriceEvaluation | None = None
    violations_count: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
