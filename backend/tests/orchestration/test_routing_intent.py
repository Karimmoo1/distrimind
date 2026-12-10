"""Keyword routing: role-aware, and a deterministic match never also runs the LLM agent.

Agents a role may not use are dropped before routing (pricing, inventory and
routing refuse retailers; forecasting is scoped and allowed). If no deterministic
agent is left, the Retailer Agent answers.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.pricing.service import PricingService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.service import BusinessService
from app.chat.enums import AgentSlug, ChatMode
from app.core.config import Settings
from app.core.errors import PermissionDeniedError
from app.orchestration.graph import _state_intent

FORECASTING = AgentSlug.FORECASTING.value
INVENTORY = AgentSlug.INVENTORY.value
ROUTING = AgentSlug.ROUTING.value
PRICING = AgentSlug.PRICING.value
RETAILER = AgentSlug.RETAILER.value

SMALL_ORDER_FEE_AR = "ما هي رسوم الطلبات الصغيرة؟"


def _state(message: str, role: RoleName, **extra: object) -> dict:
    return {
        "mode": ChatMode.AUTOMATIC.value,
        "user_message": message,
        "principal": {"principal_user_id": "00000000-0000-0000-0000-000000000001", "role": role.value},
        **extra,
    }


def _intent(message: str, role: RoleName) -> list[str]:
    return _state_intent(_state(message, role))  # type: ignore[arg-type]


# --- managers and sales reps -------------------------------------------------


@pytest.mark.parametrize("role", [RoleName.MANAGER, RoleName.SALES_REP])
@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Plan delivery routes for today's orders.", [ROUTING]),
        ("Review pricing for all products.", [PRICING]),
        ("What is the price of BAK-002?", [PRICING]),
        # Inventory builds its own forecast, so Forecasting is no longer added in front of it.
        ("Check stock for my products", [INVENTORY]),
        ("Forecast demand for product orders next month", [FORECASTING]),
        ("خطط مسارات التوصيل لليوم", [ROUTING]),
    ],
)
def test_analysts_get_only_the_deterministic_agents(
    role: RoleName, message: str, expected: list[str]
) -> None:
    assert _intent(message, role) == expected


# --- retailers ---------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "What is the price of BAK-002?",
        "Review pricing for all products.",
        "Is BAK-002 in stock?",
        "Plan delivery routes for today's orders.",
    ],
)
def test_retailer_is_never_sent_to_an_agent_that_refuses_retailers(message: str) -> None:
    assert _intent(message, RoleName.RETAILER) == [RETAILER]


def test_retailer_demand_forecast_still_uses_forecasting() -> None:
    assert _intent("Forecast demand for my products next month", RoleName.RETAILER) == [
        FORECASTING
    ]
    assert _intent("توقع الطلب على الأرز الشهر القادم", RoleName.RETAILER) == [FORECASTING]


# --- Arabic keywords that used to be too broad -------------------------------


@pytest.mark.parametrize("role", [RoleName.MANAGER, RoleName.SALES_REP, RoleName.RETAILER])
def test_arabic_small_order_fee_question_goes_to_the_retailer(role: RoleName) -> None:
    # "الطلبات" (orders) used to match the forecasting keyword "الطلب" (demand).
    assert _intent(SMALL_ORDER_FEE_AR, role) == [RETAILER]


@pytest.mark.parametrize("role", [RoleName.MANAGER, RoleName.RETAILER])
def test_arabic_payment_method_question_goes_to_the_retailer(role: RoleName) -> None:
    # "طريقة" (method) used to match the routing keyword "طريق" (road).
    assert _intent("ما طريقة الدفع؟", role) == [RETAILER]


@pytest.mark.parametrize("role", [RoleName.MANAGER, RoleName.SALES_REP, RoleName.RETAILER])
def test_retailer_only_questions_still_go_to_the_retailer(role: RoleName) -> None:
    assert _intent("What is the returns policy?", role) == [RETAILER]
    assert _intent("What is the small-order fee?", role) == [RETAILER]


def test_unknown_role_falls_back_to_the_retailer_agent() -> None:
    state = _state("Review pricing for all products.", RoleName.MANAGER)
    state["principal"]["role"] = "UNKNOWN"
    assert _state_intent(state) == [RETAILER]  # type: ignore[arg-type]


def test_remember_command_and_direct_mode_are_unchanged() -> None:
    remember = _state("remember that I prefer pricing reports on Monday", RoleName.MANAGER)
    assert _state_intent(remember) == [RETAILER]  # type: ignore[arg-type]
    direct = _state(
        "Review pricing for all products.",
        RoleName.MANAGER,
        mode=ChatMode.DIRECT.value,
        selected_agent=RETAILER,
    )
    assert _state_intent(direct) == [RETAILER]  # type: ignore[arg-type]


# --- AGENT_ROLES must match the real service checks --------------------------


@pytest.mark.asyncio
async def test_agent_roles_match_the_service_permission_checks(session: AsyncSession) -> None:
    from app.orchestration.graph import AGENT_ROLES

    retailer = Principal(
        user_id=uuid.uuid4(),
        email="sync@routing.test",
        role=RoleName.RETAILER,
        retailer_id=uuid.uuid4(),
    )
    business = BusinessService(session)

    # Agents that AGENT_ROLES keeps away from retailers really refuse them.
    assert RoleName.RETAILER not in AGENT_ROLES[INVENTORY]
    with pytest.raises(PermissionDeniedError):
        await business.inventory(retailer)
    assert RoleName.RETAILER not in AGENT_ROLES[ROUTING]
    for call in (business.deliveries, business.warehouses, business.vehicles):
        with pytest.raises(PermissionDeniedError):
            await call(retailer)
    assert RoleName.RETAILER not in AGENT_ROLES[PRICING]
    with pytest.raises(PermissionDeniedError):
        await PricingService(session, Settings(_env_file=None)).review(retailer)

    # Forecasting reads sales, which are scoped for retailers but allowed.
    assert RoleName.RETAILER in AGENT_ROLES[FORECASTING]
    assert list(await business.sales(retailer)) == []
