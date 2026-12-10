"""End-to-end HITL tests: queued chat execution → interrupt → manager decision → execution."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import AgentResult, BaseAgent
from app.approvals.enums import ApprovalStatus
from app.approvals.models import ApprovalRequest
from app.approvals.schemas import ApprovalDecision
from app.approvals.service import ApprovalService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.models import Inventory, PricingHistory, Product, ProductCategory, Warehouse
from app.chat.enums import AgentSlug, ExecutionStatus
from app.chat.events import ExecutionEventBus
from app.core.config import get_settings
from app.core.errors import ConflictError
from app.db.base import utcnow
from app.main import app
from app.orchestration.actions import ActionExecutor
from app.orchestration.dependencies import OrchestrationDependencies
from app.orchestration.service import OrchestrationService, get_orchestration_service
from tests.conftest import auth_headers, make_user


class StaticAgent(BaseAgent):
    def __init__(self, result: AgentResult) -> None:
        self.slug = result.agent
        self.result = result

    async def run(self, request) -> AgentResult:  # type: ignore[no-untyped-def]
        return self.result


@pytest_asyncio.fixture
async def orchestrator(
    session: AsyncSession,
) -> tuple[OrchestrationService, InMemorySaver]:
    factory = async_sessionmaker(
        bind=session.bind, expire_on_commit=False, autoflush=False
    )
    saver = InMemorySaver()
    deps = OrchestrationDependencies(
        settings=get_settings(),
        session_factory=factory,
        agent_factory=lambda slug, db: StaticAgent(AgentResult(agent=slug, answer="")),
        event_bus=ExecutionEventBus(),
        checkpointer=saver,
    )
    return OrchestrationService(deps), saver


async def _manager_headers(client: AsyncClient, session: AsyncSession, seeded) -> dict[str, str]:
    await make_user(session, seeded, RoleName.MANAGER, "manager@hitl.test")
    await session.commit()
    return await auth_headers(client, "manager@hitl.test")


async def _create_product(session: AsyncSession, *, price: str = "20") -> Product:
    category = ProductCategory(name=f"cat-{uuid.uuid4()}", description="test")
    product = Product(
        sku=f"SKU-{uuid.uuid4().hex[:8]}",
        name="Test product",
        category=category,
        unit="piece",
        base_price=Decimal(price),
        cost=Decimal("10"),
    )
    warehouse = Warehouse(name=f"WH-{uuid.uuid4().hex[:8]}", capacity_units=1_000)
    inventory = Inventory(
        product=product,
        warehouse=warehouse,
        quantity_on_hand=2,
        reserved_quantity=0,
    )
    session.add_all([category, product, warehouse, inventory])
    await session.flush()
    await session.commit()
    return product


async def _queue_execution(
    client: AsyncClient, headers: dict[str, str], question: str
) -> uuid.UUID:
    conversation = await client.post(
        "/api/v1/chat/conversations",
        headers=headers,
        json={"title": "HITL", "mode": "automatic"},
    )
    assert conversation.status_code == 200, conversation.text
    conversation_id = conversation.json()["data"]["id"]
    message = await client.post(
        f"/api/v1/chat/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": question},
    )
    assert message.status_code == 200, message.text
    return uuid.UUID(message.json()["data"]["execution"]["id"])


@pytest.mark.asyncio
async def test_approval_gate_executes_reorder_exactly_once(
    client: AsyncClient,
    session: AsyncSession,
    seeded,
    orchestrator: tuple[OrchestrationService, InMemorySaver],
) -> None:
    service, _ = orchestrator
    app.dependency_overrides[get_orchestration_service] = lambda: service
    headers = await _manager_headers(client, session, seeded)
    product = await _create_product(session)
    inventory = (
        await session.execute(
            select(Inventory).where(Inventory.product_id == product.id)
        )
    ).scalar_one()

    service = OrchestrationService(
        OrchestrationDependencies(
            settings=service.deps.settings,
            session_factory=service.deps.session_factory,
            agent_factory=lambda slug, db: StaticAgent(
                AgentResult(
                    agent=slug,
                    answer="Forecast complete."
                    if slug == AgentSlug.FORECASTING
                    else "Reorder needed.",
                    data=(
                        {"products": []}
                        if slug == AgentSlug.FORECASTING
                        else {
                            "recommendations": [
                                {
                                    "product_id": str(product.id),
                                    "sku": product.sku,
                                    "reorder_quantity": 5,
                                    "low_stock": True,
                                    "estimated_cost": "50.00",
                                }
                            ]
                        }
                    ),
                )
            ),
            event_bus=service.deps.event_bus,
            checkpointer=service.checkpointer,
        )
    )

    execution_id = await _queue_execution(client, headers, "reorder stock for this product")
    run = await client.post(
        f"/api/v1/chat/executions/{execution_id}/run", headers=headers
    )
    assert run.status_code == 200, run.text
    assert run.json()["data"]["status"] == ExecutionStatus.AWAITING_APPROVAL.value

    approvals = await client.get("/api/v1/approvals", headers=headers)
    assert approvals.status_code == 200, approvals.text
    approval = approvals.json()["data"]["items"][0]
    assert approval["status"] == ApprovalStatus.PENDING.value
    assert approval["operation_type"] == "reorder"
    assert approval["payload"]["actions"][0]["quantity"] == 5

    await make_user(session, seeded, RoleName.RETAILER, "retailer@hitl.test")
    await session.commit()
    retailer_headers = await auth_headers(client, "retailer@hitl.test")
    forbidden = await client.get("/api/v1/approvals", headers=retailer_headers)
    assert forbidden.status_code == 403

    original_quantity = inventory.quantity_on_hand
    decision = await client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        headers=headers,
        json={"reason": "Approved by test manager"},
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["data"]["execution"]["status"] == ExecutionStatus.COMPLETED.value

    await session.refresh(inventory)
    assert inventory.quantity_on_hand == original_quantity + 5

    stored = await session.get(ApprovalRequest, uuid.UUID(approval["id"]))
    assert stored is not None
    assert stored.status == ApprovalStatus.APPROVED.value
    assert stored.executed_at is not None
    assert stored.execution_result["actions"][0]["quantity_added"] == 5

    second = await client.post(
        f"/api/v1/approvals/{approval['id']}/approve",
        headers=headers,
        json={"reason": "Replay must be idempotent"},
    )
    assert second.status_code == 200, second.text
    await session.refresh(inventory)
    assert inventory.quantity_on_hand == original_quantity + 5


@pytest.mark.asyncio
async def test_rejection_does_not_mutate_business_data(
    client: AsyncClient,
    session: AsyncSession,
    seeded,
    orchestrator: tuple[OrchestrationService, InMemorySaver],
) -> None:
    service, _ = orchestrator
    app.dependency_overrides[get_orchestration_service] = lambda: service
    headers = await _manager_headers(client, session, seeded)
    product = await _create_product(session, price="20")

    service = OrchestrationService(
        OrchestrationDependencies(
            settings=service.deps.settings,
            session_factory=service.deps.session_factory,
            agent_factory=lambda slug, db: StaticAgent(
                AgentResult(
                    agent=slug,
                    answer="Price below the configured margin.",
                    data={
                        "reviews": [
                            {
                                "product_id": str(product.id),
                                "sku": product.sku,
                                "status": "below_min_margin",
                                "recommended_price": "15.00",
                                "rationale": "Margin guard triggered",
                            }
                        ]
                    },
                )
            ),
            event_bus=service.deps.event_bus,
            checkpointer=service.checkpointer,
        )
    )

    execution_id = await _queue_execution(client, headers, "price review for this product")
    run = await client.post(
        f"/api/v1/chat/executions/{execution_id}/run", headers=headers
    )
    assert run.status_code == 200, run.text
    approvals = await client.get("/api/v1/approvals", headers=headers)
    approval = approvals.json()["data"]["items"][0]

    rejected = await client.post(
        f"/api/v1/approvals/{approval['id']}/reject",
        headers=headers,
        json={"reason": "Wait for next quarter"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["execution"]["status"] == ExecutionStatus.COMPLETED.value

    await session.refresh(product)
    assert product.base_price == Decimal("20")
    history = (await session.execute(select(PricingHistory))).scalars().all()
    assert history == []
    stored = await session.get(ApprovalRequest, uuid.UUID(approval["id"]))
    assert stored is not None
    assert stored.status == ApprovalStatus.REJECTED.value
    assert stored.executed_at is None


@pytest.mark.asyncio
async def test_duplicate_proposal_reuses_request_and_expiry_is_enforced(
    session: AsyncSession, seeded
) -> None:
    roles = seeded
    manager = await make_user(session, roles, RoleName.MANAGER, "approval@unit.test")
    await session.flush()
    principal = Principal(
        user_id=manager.id,
        email=manager.email,
        role=RoleName.MANAGER,
    )
    service = ApprovalService(session)
    payload = {"execution_id": str(uuid.uuid4()), "actions": []}
    first = await service.create_request(
        execution_id=uuid.UUID(payload["execution_id"]),
        conversation_id=uuid.uuid4(),
        requested_by=principal.user_id,
        operation_type="reorder",
        payload=payload,
    )
    duplicate = await service.create_request(
        execution_id=uuid.UUID(payload["execution_id"]),
        conversation_id=uuid.uuid4(),
        requested_by=principal.user_id,
        operation_type="reorder",
        payload=payload,
    )
    assert duplicate.id == first.id

    first.created_at = utcnow() - timedelta(hours=service.settings.approval_timeout_hours + 1)
    await session.commit()
    with pytest.raises(ConflictError):
        await service.decide(
            first.id,
            decision=ApprovalDecision.APPROVED,
            reason=None,
            approver=principal,
        )
    await session.refresh(first)
    assert first.status == ApprovalStatus.EXPIRED.value


@pytest.mark.asyncio
async def test_action_executor_is_idempotent(
    session: AsyncSession, seeded
) -> None:
    manager = await make_user(session, seeded, RoleName.MANAGER, "executor@unit.test")
    product = await _create_product(session)
    approval = ApprovalRequest(
        execution_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        operation_type="price_change",
        payload={},
        payload_hash="0" * 64,
        status=ApprovalStatus.APPROVED.value,
        requested_by=manager.id,
    )
    session.add(approval)
    await session.flush()
    principal = Principal(
        user_id=manager.id, email=manager.email, role=RoleName.MANAGER
    )
    executor = ActionExecutor(session)
    action = {
        "type": "price_change",
        "product_id": str(product.id),
        "new_price": "15.00",
    }
    first = await executor.execute(approval, [action], approver=principal)
    second = await executor.execute(approval, [action], approver=principal)
    assert first["actions"][0]["new_price"] == "15.00"
    assert second["already_executed"] is True
