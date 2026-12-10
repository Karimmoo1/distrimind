"""Deterministic demand forecasting backed by historical sales and XGBoost.

The model never calls an LLM. A seasonal baseline is used when a product has
too little history or when training fails; the chosen method is always returned
so callers can explain the prediction honestly.
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession
from xgboost import XGBRegressor

from app.agents.forecasting.schemas import ForecastPoint, ForecastResult, ProductForecast
from app.auth.dependencies import Principal
from app.business.service import BusinessService
from app.core.config import Settings, get_settings
from app.core.errors import ResourceNotFoundError, ValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)

FEATURE_COLUMNS = (
    "time_index",
    "day_of_week",
    "day_of_month",
    "month",
    "week_of_year",
    "is_weekend",
    "rolling_7",
    "rolling_28",
)
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class ForecastingService:
    """Produce repeatable per-product demand forecasts from scoped sales rows."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.business = BusinessService(session)
        self.settings = settings or get_settings()

    async def forecast(
        self,
        principal: Principal,
        *,
        product_id: uuid.UUID | None = None,
        retailer_id: uuid.UUID | None = None,
        horizon_days: int | None = None,
        product_ids: Sequence[uuid.UUID] | None = None,
    ) -> ForecastResult:
        horizon = self._validate_horizon(horizon_days)
        products = await self._products(product_id, product_ids)
        if not products:
            raise ResourceNotFoundError("Product does not exist")

        sales = await self.business.sales(
            principal,
            product_id=product_id,
            retailer_id=retailer_id,
            limit=100_000,
        )
        wanted = {item.id for item in products}
        by_product: dict[uuid.UUID, list[tuple[date, float]]] = defaultdict(list)
        for sale in sales:
            if product_id is None and sale.product_id not in wanted:
                continue  # only keep sales of the products being forecast
            by_product[sale.product_id].append((sale.sold_on, float(sale.quantity)))

        forecasts: list[ProductForecast] = []
        warnings: list[str] = []
        for product in products:
            observations = by_product.get(product.id, [])
            if not observations:
                continue
            forecasts.append(
                self._forecast_product(product.id, product.sku, product.name, observations, horizon, warnings)
            )

        forecasts.sort(key=lambda item: item.product_id)
        total = sum(
            point.predicted_units
            for forecast in forecasts
            for point in forecast.points
        )
        return ForecastResult(
            generated_at=datetime.now(timezone.utc),
            horizon_days=horizon,
            scope=self._scope_label(product_id, retailer_id, selected=bool(product_ids)),
            products=forecasts,
            total_predicted_units=round(float(total), 2),
            warnings=warnings,
        )

    def _validate_horizon(self, value: int | None) -> int:
        if value is None:
            return self.settings.forecast_horizon_days
        if value < 1 or value > 365:
            raise ValidationError("horizon_days must be between 1 and 365")
        return value

    async def _products(
        self, product_id: uuid.UUID | None, product_ids: Sequence[uuid.UUID] | None = None
    ) -> list[object]:
        if product_id is not None:
            return [await self.business.product(product_id)]
        if product_ids:
            # Products the question named: chosen first, then capped, so a category such as
            # "snacks" is forecast even when it sorts after the first N products by SKU.
            chosen = [await self.business.product(item) for item in dict.fromkeys(product_ids)]
            return chosen[: self.settings.forecast_max_products]
        return list(
            await self.business.products(
                limit=max(200, self.settings.forecast_max_products * 2)
            )
        )[: self.settings.forecast_max_products]

    @staticmethod
    def _scope_label(
        product_id: uuid.UUID | None, retailer_id: uuid.UUID | None, selected: bool = False
    ) -> str:
        if selected and product_id is None:
            return "selected-products" + (f"/retailer:{retailer_id}" if retailer_id else "")
        if product_id is not None and retailer_id is not None:
            return f"product:{product_id}/retailer:{retailer_id}"
        if product_id is not None:
            return f"product:{product_id}"
        if retailer_id is not None:
            return f"retailer:{retailer_id}"
        return "all-scoped-retailers"

    def _forecast_product(
        self,
        product_id: uuid.UUID,
        sku: str,
        name: str,
        observations: list[tuple[date, float]],
        horizon: int,
        warnings: list[str],
    ) -> ProductForecast:
        aggregated: dict[date, float] = defaultdict(float)
        for sold_on, quantity in observations:
            aggregated[sold_on] += quantity
        series = pd.Series(aggregated, dtype="float64").sort_index()
        history_days = int(len(series))
        overall_mean = float(series.mean()) if history_days else 0.0
        seasonality = self._weekday_seasonality(series, overall_mean)
        trend = self._trend(series)

        if history_days < self.settings.forecast_min_history_days:
            return self._baseline_forecast(
                product_id, sku, name, series, horizon, history_days, overall_mean, trend, seasonality, warnings
            )

        try:
            return self._xgboost_forecast(
                product_id, sku, name, series, horizon, history_days, overall_mean, trend, seasonality
            )
        except Exception as exc:  # noqa: BLE001 - model failure must degrade to a documented baseline
            logger.warning(
                "forecast_model_fallback",
                extra={"product_id": str(product_id), "reason": type(exc).__name__},
            )
            warnings.append(f"XGBoost training failed for {sku}; used seasonal baseline")
            return self._baseline_forecast(
                product_id, sku, name, series, horizon, history_days, overall_mean, trend, seasonality, warnings
            )

    @staticmethod
    def _weekday_seasonality(series: pd.Series, overall_mean: float) -> dict[str, float]:
        if overall_mean <= 0 or len(series) < 7:
            return {name: 1.0 for name in WEEKDAY_NAMES}
        frame = pd.DataFrame({"units": series.values}, index=pd.to_datetime(series.index))
        grouped = frame.groupby(frame.index.day_of_week)["units"].mean()
        return {
            name: round(float(grouped.get(index, overall_mean)) / overall_mean, 4)
            for index, name in enumerate(WEEKDAY_NAMES)
        }

    @staticmethod
    def _trend(series: pd.Series) -> float | None:
        if len(series) < 14:
            return None
        recent = float(series.iloc[-28:].mean())
        prior_slice = series.iloc[-56:-28] if len(series) >= 56 else series.iloc[:-28]
        if prior_slice.empty:
            prior_slice = series.iloc[: max(1, len(series) // 2)]
        previous = float(prior_slice.mean())
        if not math.isfinite(previous) or previous <= 0:
            return None
        return round((recent - previous) / previous * 100, 2)

    @staticmethod
    def _features(
        target_date: date,
        time_index: int,
        prior_units: list[float],
        fallback_mean: float,
    ) -> dict[str, float]:
        rolling_7 = float(np.mean(prior_units[-7:])) if prior_units else fallback_mean
        rolling_28 = float(np.mean(prior_units[-28:])) if prior_units else fallback_mean
        return {
            "time_index": float(time_index),
            "day_of_week": float(target_date.weekday()),
            "day_of_month": float(target_date.day),
            "month": float(target_date.month),
            "week_of_year": float(target_date.isocalendar().week),
            "is_weekend": 1.0 if target_date.weekday() >= 5 else 0.0,
            "rolling_7": rolling_7,
            "rolling_28": rolling_28,
        }

    def _baseline_forecast(
        self,
        product_id: uuid.UUID,
        sku: str,
        name: str,
        series: pd.Series,
        horizon: int,
        history_days: int,
        mean_units: float,
        trend: float | None,
        seasonality: dict[str, float],
        warnings: list[str],
    ) -> ProductForecast:
        if history_days < self.settings.forecast_min_history_days:
            warnings.append(
                f"{sku} has {history_days} sales days; at least "
                f"{self.settings.forecast_min_history_days} are required for XGBoost"
            )
        start = series.index.max() + timedelta(days=1)
        points = [
            ForecastPoint(
                date=start + timedelta(days=offset),
                predicted_units=round(max(0.0, mean_units * seasonality[WEEKDAY_NAMES[(start + timedelta(days=offset)).weekday()]]), 2),
                lower_units=0.0,
                upper_units=round(max(0.0, mean_units * seasonality[WEEKDAY_NAMES[(start + timedelta(days=offset)).weekday()]]), 2),
            )
            for offset in range(horizon)
        ]
        return ProductForecast(
            product_id=product_id,
            sku=sku,
            name=name,
            method="seasonal_baseline",
            history_days=history_days,
            avg_daily_units=round(mean_units, 2),
            trend_pct=trend,
            weekday_seasonality=seasonality,
            mean_absolute_error=None,
            points=points,
        )

    def _xgboost_forecast(
        self,
        product_id: uuid.UUID,
        sku: str,
        name: str,
        series: pd.Series,
        horizon: int,
        history_days: int,
        mean_units: float,
        trend: float | None,
        seasonality: dict[str, float],
    ) -> ProductForecast:
        dates = list(series.index)
        values = [float(value) for value in series.values]
        rows = [
            self._features(target_date, index, values[:index], mean_units)
            for index, target_date in enumerate(dates)
        ]
        features = pd.DataFrame(rows, columns=FEATURE_COLUMNS)
        split = max(1, int(len(features) * 0.8))
        train_x, train_y = features.iloc[:split], values[:split]
        validation_x, validation_y = features.iloc[split:], values[split:]

        model = XGBRegressor(
            objective="reg:squarederror",
            n_estimators=120,
            max_depth=3,
            learning_rate=0.1,
            subsample=0.9,
            colsample_bytree=0.9,
            tree_method="hist",
            n_jobs=1,
            random_state=self.settings.synthetic_seed,
        )
        model.fit(train_x, train_y)
        mae: float | None = None
        if len(validation_x):
            predicted_validation = np.maximum(model.predict(validation_x), 0.0)
            mae = round(float(np.mean(np.abs(predicted_validation - np.asarray(validation_y)))), 3)
        interval = 1.28 * mae if mae is not None else 0.0

        history = list(values)
        start = dates[-1] + timedelta(days=1)
        points: list[ForecastPoint] = []
        for offset in range(horizon):
            target_date = start + timedelta(days=offset)
            feature_row = self._features(
                target_date, len(dates) + offset, history, mean_units
            )
            predicted = float(np.maximum(model.predict(pd.DataFrame([feature_row], columns=FEATURE_COLUMNS))[0], 0.0))
            points.append(
                ForecastPoint(
                    date=target_date,
                    predicted_units=round(predicted, 2),
                    lower_units=round(max(0.0, predicted - interval), 2),
                    upper_units=round(predicted + interval, 2),
                )
            )
            history.append(predicted)

        return ProductForecast(
            product_id=product_id,
            sku=sku,
            name=name,
            method="xgboost",
            history_days=history_days,
            avg_daily_units=round(mean_units, 2),
            trend_pct=trend,
            weekday_seasonality=seasonality,
            mean_absolute_error=mae,
            points=points,
        )
