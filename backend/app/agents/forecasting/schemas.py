"""Validated outputs of the forecasting service."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field


class ForecastPoint(BaseModel):
    date: date
    predicted_units: float = Field(ge=0)
    lower_units: float = Field(ge=0)
    upper_units: float = Field(ge=0)


class ProductForecast(BaseModel):
    product_id: uuid.UUID
    sku: str
    name: str
    method: str
    history_days: int
    avg_daily_units: float = Field(ge=0)
    trend_pct: float | None = None
    weekday_seasonality: dict[str, float] = Field(default_factory=dict)
    mean_absolute_error: float | None = None
    points: list[ForecastPoint]


class ForecastResult(BaseModel):
    generated_at: datetime
    horizon_days: int
    scope: str
    products: list[ProductForecast]
    total_predicted_units: float = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)
