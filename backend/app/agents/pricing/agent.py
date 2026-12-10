"""Pricing Agent: deterministic margin and price-change evaluation."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, AgentResult, BaseAgent, Citation
from app.agents.pricing.schemas import PricingResult
from app.agents.pricing.service import PricingService
from app.agents.question import QuestionScope, resolve_question_scope, unknown_sku_message
from app.chat.enums import AgentSlug
from app.core.errors import ValidationError
from app.db.session import get_session


class PricingAgent(BaseAgent):
    slug = AgentSlug.PRICING

    def __init__(self, service: PricingService) -> None:
        self.service = service

    async def run(self, request: AgentRequest) -> AgentResult:
        product_value = request.metadata.get("product_id")
        product_id: uuid.UUID | None = None
        if product_value:
            try:
                product_id = uuid.UUID(product_value)
            except ValueError as exc:
                raise ValidationError("product_id must be a UUID") from exc
        proposed_value = request.metadata.get("proposed_price")
        proposed_price: Decimal | None = None
        if proposed_value:
            try:
                proposed_price = Decimal(proposed_value)
            except InvalidOperation as exc:
                raise ValidationError("proposed_price must be a decimal number") from exc
        # Explicit metadata wins; otherwise read which products the question is about.
        scope = QuestionScope()
        if product_id is None:
            scope = await resolve_question_scope(self.service.business, request.question)
            if scope.unknown_skus and not scope.is_scoped:
                return AgentResult(
                    agent=AgentSlug.PRICING,
                    answer=unknown_sku_message(scope.unknown_skus),
                    metadata={"conversation_id": str(request.conversation_id or ""), "scope": "unknown_sku"},
                )
        result = await self.service.review(
            request.principal,
            product_id=product_id,
            proposed_price=proposed_price,
            product_ids=scope.product_ids or None,
        )
        return self._to_agent_result(request, result, scope)

    @staticmethod
    def _to_agent_result(
        request: AgentRequest, result: PricingResult, scope: QuestionScope | None = None
    ) -> AgentResult:
        scope = scope or QuestionScope()
        flagged = [item for item in result.reviews if item.status != "ok"]
        if scope.is_scoped:
            # The user asked about specific products: show each one, compliant or not.
            lines = "\n".join(
                f"- {item.sku} ({item.name}): price {item.current_price}, margin {item.margin_pct:.1f}%, "
                f"minimum allowed {item.min_allowed_price}, "
                + (
                    f"recommendation {item.recommended_price} ({item.status})"
                    if item.status != "ok"
                    else "price is within the rules"
                )
                for item in result.reviews[:10]
            )
            answer = (
                f"Pricing check for {scope.label}: {result.violations_count} violation(s) under the "
                f"{result.min_margin_pct}% minimum margin and {result.max_discount_pct}% discount cap.\n"
                f"Products:\n{lines or '- No products to review.'}"
            )
        else:
            lines = "\n".join(
                f"- {item.sku}: current {item.current_price}, margin {item.margin_pct:.1f}%, "
                f"minimum {item.min_allowed_price}, recommendation {item.recommended_price} ({item.status})"
                for item in flagged[:10]
            )
            answer = (
                f"Pricing review ({result.scope}): {result.violations_count} violation(s) under the "
                f"{result.min_margin_pct}% minimum margin and {result.max_discount_pct}% discount cap.\n"
                f"Flagged products:\n{lines or '- All reviewed products satisfy the configured rules.'}"
            )
        evaluation = result.proposed_price_evaluation
        if evaluation is not None:
            answer += (
                f"\nProposed price {evaluation.proposed_price}: margin "
                f"{evaluation.margin_pct:.2f}%, viable={evaluation.viable}"
            )
            if evaluation.reasons:
                answer += " (" + "; ".join(evaluation.reasons) + ")"
        citations = [
            Citation(
                source_id=str(item.product_id),
                title=f"{item.sku} — {item.name}",
                excerpt=item.rationale,
                source="products_pricing_history_sales",
            )
            for item in flagged[:10]
        ]
        return AgentResult(
            agent=AgentSlug.PRICING,
            answer=answer,
            citations=citations,
            data=result.model_dump(mode="json"),
            metadata={
                "conversation_id": str(request.conversation_id or ""),
                "scope": result.scope,
                "approval_required": "true" if evaluation and not evaluation.viable else "false",
            },
        )


def get_pricing_agent(
    session: AsyncSession = Depends(get_session),
) -> PricingAgent:
    return PricingAgent(PricingService(session))
