"""Inventory rules driven by the deterministic demand forecast."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.forecasting.schemas import ForecastResult
from app.agents.forecasting.service import ForecastingService
from app.agents.inventory.schemas import InventoryResult, ReorderRecommendation
from app.auth.dependencies import Principal
from app.business.service import BusinessService
from app.core.config import Settings, get_settings


class InventoryService:
    """Convert forecasted demand into explicit, reviewable replenishment proposals."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        forecasting: ForecastingService | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.business = BusinessService(session)
        self.forecasting = forecasting or ForecastingService(session, self.settings)

    async def replenish(
        self,
        principal: Principal,
        *,
        forecast: ForecastResult | None = None,
        product_id: uuid.UUID | None = None,
        retailer_id: uuid.UUID | None = None,
        horizon_days: int | None = None,
        product_ids: Sequence[uuid.UUID] | None = None,
    ) -> InventoryResult:
        horizon = horizon_days or self.settings.forecast_horizon_days
        if forecast is None:
            forecast = await self.forecasting.forecast(
                principal,
                product_id=product_id,
                retailer_id=retailer_id,
                horizon_days=horizon,
                product_ids=product_ids,
            )
        horizon = forecast.horizon_days
        wanted_ids = set(product_ids or ())
        selected = [
            item
            for item in forecast.products
            if (product_id is None or item.product_id == product_id)
            and (not wanted_ids or item.product_id in wanted_ids)
        ]
        inventory = await self.business.inventory(principal, product_id=product_id)
        available_by_product: dict[uuid.UUID, int] = defaultdict(int)
        for row in inventory:
            available_by_product[row.product_id] += row.available_quantity

        recommendations: list[ReorderRecommendation] = []
        warnings: list[str] = []
        for item in selected:
            forecast_units = sum(point.predicted_units for point in item.points)
            daily_demand = forecast_units / horizon if horizon else 0.0
            safety = math.ceil(daily_demand * self.settings.safety_stock_days)
            reorder_point = math.ceil(
                daily_demand * (self.settings.inventory_lead_time_days + self.settings.safety_stock_days)
            )
            target = math.ceil(
                daily_demand
                * (horizon + self.settings.inventory_lead_time_days + self.settings.safety_stock_days)
            )
            available = max(0, available_by_product.get(item.product_id, 0))
            if item.product_id not in available_by_product:
                warnings.append(f"No inventory rows found for {item.sku}")
            low_stock = available <= reorder_point
            reorder_quantity = max(0, target - available) if low_stock else 0
            estimated_cost = Decimal("0")
            if reorder_quantity:
                product = await self.business.product(item.product_id)
                estimated_cost = (product.cost * reorder_quantity).quantize(Decimal("0.01"))
            recommendations.append(
                ReorderRecommendation(
                    product_id=item.product_id,
                    sku=item.sku,
                    name=item.name,
                    available_units=available,
                    forecast_units=round(forecast_units, 2),
                    daily_demand_units=round(daily_demand, 3),
                    safety_stock_units=safety,
                    reorder_point_units=reorder_point,
                    target_stock_units=target,
                    reorder_quantity=reorder_quantity,
                    estimated_cost=estimated_cost,
                    days_of_cover=round(available / daily_demand, 2) if daily_demand > 0 else None,
                    turnover_ratio=round(forecast_units / max(available, 1), 3),
                    low_stock=low_stock,
                )
            )

        recommendations.sort(key=lambda item: item.reorder_quantity, reverse=True)
        return InventoryResult(
            generated_at=datetime.now(timezone.utc),
            horizon_days=horizon,
            lead_time_days=self.settings.inventory_lead_time_days,
            scope=forecast.scope,
            recommendations=recommendations,
            low_stock_count=sum(1 for item in recommendations if item.low_stock),
            total_reorder_units=sum(item.reorder_quantity for item in recommendations),
            total_estimated_cost=sum(
                (item.estimated_cost for item in recommendations), Decimal("0")
            ).quantize(Decimal("0.01")),
            warnings=warnings,
        )
