"""Pricing agent tests: deterministic margins, discount caps and RBAC."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest
from app.agents.pricing.agent import PricingAgent
from app.agents.pricing.service import PricingService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.models import Product, ProductCategory, Retailer
from app.core.errors import PermissionDeniedError
from tests.conftest import make_user


@pytest.mark.asyncio
async def test_pricing_rules_and_proposal_evaluation(session: AsyncSession, seeded) -> None:
    manager_user = await make_user(session, seeded, RoleName.MANAGER, "pricing-manager@test.local")
    retailer_user = await make_user(session, seeded, RoleName.RETAILER, "pricing-r1@test.local")
    category = ProductCategory(name="Pricing category")
    session.add(category)
    await session.flush()
    healthy = Product(
        sku="PR-OK", name="Healthy margin", category_id=category.id,
        base_price=Decimal("100.00"), cost=Decimal("50.00"),
    )
    underpriced = Product(
        sku="PR-LOW", name="Underpriced", category_id=category.id,
        base_price=Decimal("50.00"), cost=Decimal("49.00"),
    )
    session.add_all([healthy, underpriced])
    retailer = Retailer(user_id=retailer_user.id, business_name="Pricing retailer")
    session.add(retailer)
    await session.commit()

    manager = Principal(user_id=manager_user.id, email=manager_user.email, role=RoleName.MANAGER)
    retailer_principal = Principal(
        user_id=retailer_user.id,
        email=retailer_user.email,
        role=RoleName.RETAILER,
        retailer_id=retailer.id,
    )
    service = PricingService(session)

    with pytest.raises(PermissionDeniedError):
        await service.review(retailer_principal)

    result = await service.review(manager)
    by_sku = {item.sku: item for item in result.reviews}
    assert by_sku["PR-OK"].status == "ok"
    assert by_sku["PR-OK"].margin_pct == 50.0
    assert by_sku["PR-LOW"].status == "below_min_margin"
    assert by_sku["PR-LOW"].min_allowed_price == Decimal("57.65")

    proposed = await service.review(
        manager, product_id=underpriced.id, proposed_price=Decimal("55.00")
    )
    assert proposed.proposed_price_evaluation is not None
    assert proposed.proposed_price_evaluation.viable is False
    assert proposed.proposed_price_evaluation.reasons

    agent_result = await PricingAgent(service).run(
        AgentRequest(
            question="Review pricing",
            principal=manager,
            metadata={
                "product_id": str(underpriced.id),
                "proposed_price": "60.00",
            },
        )
    )
    assert agent_result.agent == "pricing"
    assert agent_result.data["proposed_price_evaluation"]["viable"] is True
