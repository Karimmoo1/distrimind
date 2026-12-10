"""Rule-based pricing analysis: margins, discount caps and price proposals."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.forecasting.service import ForecastingService
from app.agents.pricing.schemas import (
    PriceReview,
    PricingResult,
    ProposedPriceEvaluation,
)
from app.auth.dependencies import Principal
from app.business.service import ANALYST_ROLES, BusinessService
from app.core.config import Settings, get_settings
from app.core.errors import ResourceNotFoundError, ValidationError

CENT = Decimal("0.01")


class PricingService:
    """Evaluate prices with deterministic arithmetic; no LLM estimates margins."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.business = BusinessService(session)
        self.settings = settings or get_settings()
        self.forecasting = ForecastingService(session, self.settings)

    async def review(
        self,
        principal: Principal,
        *,
        product_id: uuid.UUID | None = None,
        proposed_price: Decimal | None = None,
        product_ids: Sequence[uuid.UUID] | None = None,
    ) -> PricingResult:
        principal.require_role(ANALYST_ROLES)
        selected_ids = list(dict.fromkeys(product_ids or ())) if product_id is None else []
        if product_id is not None:
            products = [await self.business.product(product_id)]
        elif selected_ids:
            # Products the question named (a SKU, a product name or a category).
            products = [await self.business.product(item) for item in selected_ids]
            products = products[: self.settings.pricing_review_max_products]
        else:
            products = list(
                await self.business.products(
                    limit=max(200, self.settings.pricing_review_max_products * 2)
                )
            )[: self.settings.pricing_review_max_products]
        if not products:
            raise ResourceNotFoundError("Product does not exist")

        forecast = await self.forecasting.forecast(
            principal, product_id=product_id, product_ids=selected_ids or None
        )
        forecast_units = {
            item.product_id: sum(point.predicted_units for point in item.points)
            for item in forecast.products
        }
        avg_price = await self._recent_average_prices(principal, product_id)
        reviews: list[PriceReview] = []
        warnings: list[str] = []

        for product in products:
            current_price = Decimal(product.base_price).quantize(CENT)
            cost = Decimal(product.cost).quantize(CENT)
            if current_price <= 0:
                warnings.append(f"{product.sku} has a non-positive base price and was skipped")
                continue
            margin = self._margin_pct(current_price, cost)
            min_allowed = self._min_allowed_price(cost)
            selling_price = avg_price.get(product.id)
            discount_pct = (
                float((current_price - selling_price) / current_price * 100)
                if selling_price is not None and selling_price < current_price
                else 0.0
            )
            if current_price < min_allowed:
                status = "below_min_margin"
                recommended = min_allowed
                rationale = (
                    f"Current price violates the {self.settings.min_profit_margin_pct}% "
                    f"minimum margin; raise to at least {min_allowed}"
                )
            elif discount_pct > self.settings.max_discount_pct:
                status = "excessive_discount"
                recommended = max(
                    self._round(current_price * Decimal(str(1 - self.settings.max_discount_pct / 100))),
                    min_allowed,
                )
                rationale = (
                    f"Recent selling price is {discount_pct:.1f}% below list price, above the "
                    f"{self.settings.max_discount_pct}% cap"
                )
            else:
                status = "ok"
                recommended = current_price
                rationale = "Price satisfies configured margin and discount rules"

            units = float(forecast_units.get(product.id, 0.0))
            reviews.append(
                PriceReview(
                    product_id=product.id,
                    sku=product.sku,
                    name=product.name,
                    current_price=current_price,
                    unit_cost=cost,
                    margin_pct=margin,
                    min_allowed_price=min_allowed,
                    recent_avg_selling_price=selling_price,
                    discount_from_base_pct=round(discount_pct, 2),
                    status=status,
                    recommended_price=recommended,
                    rationale=rationale,
                    forecast_units=round(units, 2),
                    projected_revenue_delta=self._round(
                        Decimal(str(units)) * (recommended - current_price)
                    ),
                )
            )

        reviews.sort(key=lambda item: (item.status == "ok", item.product_id))
        evaluation: ProposedPriceEvaluation | None = None
        if proposed_price is not None:
            if product_id is None:
                raise ValidationError("proposed_price requires product_id")
            if not reviews:
                raise ResourceNotFoundError("Product cannot be priced with the available data")
            target = reviews[0]
            evaluation = self._evaluate_proposal(target, proposed_price)

        return PricingResult(
            generated_at=datetime.now(timezone.utc),
            scope=(
                f"product:{product_id}"
                if product_id
                else "selected-products"
                if selected_ids
                else "all-scoped-products"
            ),
            min_margin_pct=self.settings.min_profit_margin_pct,
            max_discount_pct=self.settings.max_discount_pct,
            reviews=reviews,
            proposed_price_evaluation=evaluation,
            violations_count=sum(1 for item in reviews if item.status != "ok"),
            warnings=warnings,
        )

    async def _recent_average_prices(
        self, principal: Principal, product_id: uuid.UUID | None = None
    ) -> dict[uuid.UUID, Decimal]:
        sales = await self.business.sales(
            principal, product_id=product_id, limit=100_000
        )
        revenue: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
        units: dict[uuid.UUID, int] = defaultdict(int)
        for sale in sales:
            revenue[sale.product_id] += Decimal(sale.amount)
            units[sale.product_id] += sale.quantity
        return {
            product_id: self._round(revenue[product_id] / units[product_id])
            for product_id in units
            if units[product_id] > 0
        }

    def _min_allowed_price(self, cost: Decimal) -> Decimal:
        max_cost_share = Decimal(str(1 - self.settings.min_profit_margin_pct / 100))
        return self._round(cost / max_cost_share)

    @staticmethod
    def _margin_pct(price: Decimal, cost: Decimal) -> float:
        return round(float((price - cost) / price * 100), 2)

    @staticmethod
    def _round(value: Decimal) -> Decimal:
        return value.quantize(CENT, rounding=ROUND_HALF_UP)

    def _evaluate_proposal(
        self, review: PriceReview, proposed_price: Decimal
    ) -> ProposedPriceEvaluation:
        price = self._round(proposed_price)
        margin = self._margin_pct(price, review.unit_cost)
        discount = (
            float((review.current_price - price) / review.current_price * 100)
            if price < review.current_price
            else 0.0
        )
        reasons: list[str] = []
        if price < review.min_allowed_price:
            reasons.append(f"Below minimum price {review.min_allowed_price}")
        if margin < self.settings.min_profit_margin_pct:
            reasons.append(f"Margin {margin:.2f}% is below the configured minimum")
        if discount > self.settings.max_discount_pct:
            reasons.append(f"Discount {discount:.2f}% exceeds the configured cap")
        return ProposedPriceEvaluation(
            product_id=review.product_id,
            proposed_price=price,
            margin_pct=margin,
            discount_from_base_pct=round(discount, 2),
            min_allowed_price=review.min_allowed_price,
            viable=not reasons,
            reasons=reasons,
        )
