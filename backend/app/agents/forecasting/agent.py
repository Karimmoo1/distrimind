"""Forecasting Agent: deterministic demand predictions with explanations."""

from __future__ import annotations

import uuid

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, AgentResult, BaseAgent, Citation
from app.agents.forecasting.schemas import ForecastResult
from app.agents.forecasting.service import ForecastingService
from app.agents.question import (
    QuestionScope,
    parse_horizon_days,
    resolve_question_scope,
    unknown_sku_message,
)
from app.chat.enums import AgentSlug
from app.core.errors import ValidationError
from app.db.session import get_session


class ForecastingAgent(BaseAgent):
    slug = AgentSlug.FORECASTING

    def __init__(self, service: ForecastingService) -> None:
        self.service = service

    async def run(self, request: AgentRequest) -> AgentResult:
        params = request.metadata
        product_id = _optional_uuid(params.get("product_id"), "product_id")
        retailer_id = _optional_uuid(params.get("retailer_id"), "retailer_id")
        horizon = _optional_int(params.get("horizon_days"), "horizon_days")
        # Explicit metadata wins; otherwise read the products and the horizon from the question.
        scope = QuestionScope()
        if product_id is None:
            scope = await resolve_question_scope(self.service.business, request.question)
            if scope.unknown_skus and not scope.is_scoped:
                return AgentResult(
                    agent=AgentSlug.FORECASTING,
                    answer=unknown_sku_message(scope.unknown_skus),
                    metadata={"conversation_id": str(request.conversation_id or ""), "scope": "unknown_sku"},
                )
        if horizon is None:
            horizon = parse_horizon_days(request.question)
        result = await self.service.forecast(
            request.principal,
            product_id=product_id,
            retailer_id=retailer_id,
            horizon_days=horizon,
            product_ids=scope.product_ids or None,
        )
        return self._to_agent_result(request, result, scope)

    @staticmethod
    def _to_agent_result(
        request: AgentRequest, result: ForecastResult, scope: QuestionScope | None = None
    ) -> AgentResult:
        scope = scope or QuestionScope()
        ranked = sorted(
            result.products,
            key=lambda item: sum(point.predicted_units for point in item.points),
            reverse=True,
        )
        # A question about specific products lists each of them; a general question
        # keeps the short "top 5" overview.
        shown = ranked[:10] if scope.is_scoped else ranked[:5]
        top_lines = "\n".join(
            f"- {item.sku} ({item.name}): {sum(point.predicted_units for point in item.points):.0f} units "
            f"over {result.horizon_days} days via {item.method}"
            + (f", about {item.avg_daily_units:.1f} units/day recently" if scope.is_scoped else "")
            for item in shown
        )
        if scope.is_scoped:
            answer = (
                f"Demand forecast for {scope.label} over the next {result.horizon_days} days: "
                f"{result.total_predicted_units:.0f} units across {len(result.products)} products.\n"
                f"Products:\n{top_lines or '- No sales observations for these products.'}"
            )
            missing = sorted(
                item.sku for item in scope.products if item.sku not in {p.sku for p in result.products}
            )
            if missing:
                answer += "\nNo sales history, so not forecast: " + ", ".join(missing)
        else:
            answer = (
                f"Demand forecast for {result.horizon_days} days ({result.scope}): "
                f"{result.total_predicted_units:.0f} units across {len(result.products)} products.\n"
                f"Top products:\n{top_lines or '- No sales observations in scope.'}"
            )
        if result.warnings:
            answer += "\nData limitations: " + " ".join(result.warnings)
        citations = [
            Citation(
                source_id=str(item.product_id),
                title=f"{item.sku} — {item.name}",
                excerpt=(
                    f"{item.history_days} daily sales observations; {item.method}; "
                    f"average {item.avg_daily_units:.2f} units/day"
                ),
                source="sales_transactions",
            )
            for item in ranked[:10]
        ]
        return AgentResult(
            agent=AgentSlug.FORECASTING,
            answer=answer,
            citations=citations,
            data=result.model_dump(mode="json"),
            metadata={
                "conversation_id": str(request.conversation_id or ""),
                "horizon_days": str(result.horizon_days),
                "scope": result.scope,
            },
        )


def _optional_uuid(value: str | None, field: str) -> uuid.UUID | None:
    if value is None or not value.strip():
        return None
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ValidationError(f"{field} must be a UUID") from exc


def _optional_int(value: str | None, field: str) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise ValidationError(f"{field} must be an integer") from exc


def get_forecasting_agent(
    session: AsyncSession = Depends(get_session),
) -> ForecastingAgent:
    return ForecastingAgent(ForecastingService(session))

