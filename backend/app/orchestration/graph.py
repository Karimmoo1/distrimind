"""LangGraph orchestrator: routing, agent coordination, HITL and finalization."""

from __future__ import annotations

import time
import uuid
from decimal import Decimal
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, AgentResult, HistoryMessage
from app.approvals.enums import ApprovalStatus, OperationType
from app.approvals.models import AgentExecution, ApprovalRequest, AuditLog
from app.approvals.service import ApprovalService
from app.auth.dependencies import Principal
from app.auth.enums import RoleName
from app.business.service import ANALYST_ROLES
from app.business.models import Warehouse
from app.chat.enums import (
    AgentSlug,
    AuditAction,
    ChatMode,
    ExecutionEventType,
    ExecutionStatus,
    MessageRole,
)
from app.chat.models import Message
from app.chat.service import ChatService
from app.core.errors import ValidationError
from app.core.logging import get_logger
from app.memory.service import MemoryService, parse_remember_command
from app.observability.langfuse import observed
from app.observability.metrics import AGENT_DURATION, AGENT_FAILURES
from app.orchestration.actions import ActionExecutor
from app.orchestration.dependencies import OrchestrationDependencies
from app.orchestration.state import OrchestratorState, principal_from_state

logger = get_logger(__name__)

KEYWORDS: dict[AgentSlug, tuple[str, ...]] = {
    AgentSlug.FORECASTING: (
        "forecast",
        "demand",
        "next month",
        "predict",
        "توقع",
        "الطلب على",
        "حجم الطلب",
        "الشهر القادم",
    ),
    AgentSlug.INVENTORY: (
        "inventory",
        "stock",
        "reorder",
        "replenish",
        "مخزون",
        "إعادة طلب",
        "توريد",
    ),
    AgentSlug.ROUTING: (
        "route",
        "routing",
        "delivery",
        "deliveries",
        "dispatch",
        "مسار",
        "توصيل",
        "شحن",
    ),
    AgentSlug.PRICING: (
        "price",
        "pricing",
        "margin",
        "discount",
        "سعر",
        "هامش",
        "خصم",
    ),
    AgentSlug.RETAILER: (
        "product",
        "policy",
        "policies",
        "purchase",
        "orders",
        "منتج",
        "سياسة",
        "مشتريات",
        "طلباتي",
    ),
}

# Roles each agent accepts. This mirrors the agents' own service checks (pricing
# review and BusinessService inventory/deliveries/warehouses/vehicles), so a user
# is never routed to an agent that will refuse them. Routing only: the services
# still enforce every permission.
AGENT_ROLES: dict[str, frozenset[RoleName]] = {
    AgentSlug.FORECASTING.value: frozenset(RoleName),
    AgentSlug.INVENTORY.value: frozenset(ANALYST_ROLES),
    AgentSlug.ROUTING.value: frozenset(ANALYST_ROLES),
    AgentSlug.PRICING.value: frozenset(ANALYST_ROLES),
    AgentSlug.RETAILER.value: frozenset(RoleName),
}


def _state_intent(state: OrchestratorState) -> list[str]:
    # "remember that ..." goes only to the Retailer Agent, even in direct mode, so
    # words inside the fact (e.g. "deliveries") never start a business agent.
    if parse_remember_command(state.get("user_message", "")) is not None:
        return [AgentSlug.RETAILER.value]
    if state.get("mode") == ChatMode.DIRECT.value and state.get("selected_agent"):
        return [str(state["selected_agent"])]
    text = state.get("user_message", "").lower()
    detected = [
        slug.value
        for slug, words in KEYWORDS.items()
        if any(word in text for word in words)
    ]
    if not detected:
        return [AgentSlug.RETAILER.value]
    role = (state.get("principal") or {}).get("role")
    # Keep only agents this role may use ("price of BAK-002" must not send a
    # retailer to pricing, which refuses retailers).
    allowed = [s for s in detected if role in {r.value for r in AGENT_ROLES[s]}]
    # A request that matches a deterministic agent must not also start the LLM
    # Retailer Agent; if no deterministic agent is left, the Retailer answers.
    deterministic = [s for s in allowed if s != AgentSlug.RETAILER.value]
    detected = deterministic or [AgentSlug.RETAILER.value]
    # InventoryService builds its own forecast, so Forecasting is not added in front of it.
    # (Adding it only repeated the same forecast block in every stock answer.)
    return list(dict.fromkeys(detected))


async def _record(
    deps: OrchestrationDependencies,
    execution_id: uuid.UUID,
    event_type: ExecutionEventType,
    payload: dict[str, Any],
    *,
    status: ExecutionStatus | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    async with deps.session_factory() as session:
        await ChatService(session, deps.event_bus).record_event(
            execution_id,
            event_type,
            payload,
            status=status,
            result=result,
            error=error,
        )


async def validate_request(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    request = principal_from_state(state["principal"])
    execution_id = uuid.UUID(state["execution_id"])
    await _record(
        deps,
        execution_id,
        ExecutionEventType.STATUS,
        {"status": ExecutionStatus.RUNNING.value, "execution_id": state["execution_id"]},
        status=ExecutionStatus.RUNNING,
    )
    async with deps.session_factory() as session:
        session.add(
            AuditLog(
                actor_user_id=request.user_id,
                action=AuditAction.EXECUTION_STARTED.value,
                resource_type="execution",
                resource_id=state["execution_id"],
                details={"thread_id": state["thread_id"], "mode": state["mode"]},
            )
        )
        await session.commit()
    return {"intent": [], "errors": []}


async def route_request(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    intent = _state_intent(state)
    await _record(
        deps,
        uuid.UUID(state["execution_id"]),
        ExecutionEventType.AGENT_UPDATE,
        {"stage": "route", "agents": intent, "mode": state["mode"]},
    )
    return {"intent": intent}


async def _load_history(
    session: AsyncSession,
    deps: OrchestrationDependencies,
    principal: Principal,
    conversation_id: uuid.UUID,
    execution_id: uuid.UUID,
) -> list[HistoryMessage]:
    """Short-term memory for the Retailer Agent; ownership is checked first."""
    execution = await session.get(AgentExecution, execution_id)
    if execution is None or execution.conversation_id != conversation_id:
        raise ValidationError("Execution does not belong to this conversation")
    return await ChatService(session, deps.event_bus).recent_history(
        conversation_id,
        principal,
        current_message_id=execution.message_id,
        max_messages=deps.settings.memory_window_messages,
        max_chars=deps.settings.memory_window_max_chars,
    )


@observed(name="orchestrator.agents", as_type="agent")
async def run_agents(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    request_principal = principal_from_state(state["principal"])
    results: list[dict[str, Any]] = []
    errors: list[str] = list(state.get("errors", []))
    execution_id = uuid.UUID(state["execution_id"])
    conversation_id = uuid.UUID(state["conversation_id"])

    for slug_value in state.get("intent", []):
        started = time.perf_counter()
        try:
            slug = AgentSlug(slug_value)
            async with deps.session_factory() as session:
                history: list[HistoryMessage] = []
                memories: list[str] = []
                if slug == AgentSlug.RETAILER:
                    history = await _load_history(
                        session, deps, request_principal, conversation_id, execution_id
                    )
                    # Scoped to the requesting user's id; never another user's facts.
                    memories = await MemoryService(session).recent_for_prompt(
                        request_principal
                    )
                agent = deps.agent_factory(slug, session)
                if hasattr(agent, "__await__"):
                    agent = await agent  # type: ignore[misc]
                result: AgentResult = await agent.run(
                    AgentRequest(
                        question=state["user_message"],
                        principal=request_principal,
                        mode=state["mode"],
                        conversation_id=conversation_id,
                        execution_id=execution_id,
                        metadata=dict(state.get("metadata", {})),
                        history=history,
                        memories=memories,
                    )
                )
                payload = result.model_dump(mode="json")
            results.append(payload)
            AGENT_DURATION.labels(slug.value).observe(time.perf_counter() - started)
            await _record(
                deps,
                execution_id,
                ExecutionEventType.AGENT_UPDATE,
                {
                    "stage": "agent_result",
                    "agent": slug.value,
                    "citation_count": len(result.citations),
                },
            )
        except Exception as exc:  # one failing agent must not hide other results
            logger.exception(
                "agent execution failed",
                extra={"execution_id": state["execution_id"], "agent": slug_value},
            )
            errors.append(f"{slug_value}: {exc}")
            AGENT_FAILURES.labels(slug_value).inc()
            AGENT_DURATION.labels(slug_value).observe(time.perf_counter() - started)
            await _record(
                deps,
                execution_id,
                ExecutionEventType.AGENT_UPDATE,
                {"stage": "agent_failed", "agent": slug_value, "error": str(exc)},
            )
    return {"agent_results": results, "errors": errors}


def _recommended_warehouse(warehouses: list[Warehouse]) -> uuid.UUID | None:
    if not warehouses:
        return None
    return sorted(warehouses, key=lambda item: item.name)[0].id


def _propose_inventory_actions(
    data: dict[str, Any], warehouse_id: uuid.UUID | None
) -> list[dict[str, Any]]:
    if warehouse_id is None:
        return []
    actions: list[dict[str, Any]] = []
    for item in data.get("recommendations", []):
        quantity = int(item.get("reorder_quantity", 0))
        if quantity <= 0 or not item.get("low_stock", False):
            continue
        actions.append(
            {
                "type": OperationType.REORDER.value,
                "product_id": str(item["product_id"]),
                "sku": str(item.get("sku", "")),
                "quantity": quantity,
                "warehouse_id": str(warehouse_id),
                "estimated_cost": str(item.get("estimated_cost", "0")),
            }
        )
    return actions


def _propose_pricing_actions(data: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    for item in data.get("reviews", []):
        if item.get("status") == "ok":
            continue
        new_price = Decimal(str(item.get("recommended_price", "0")))
        if new_price <= 0:
            continue
        actions.append(
            {
                "type": OperationType.PRICE_CHANGE.value,
                "product_id": str(item["product_id"]),
                "sku": str(item.get("sku", "")),
                "new_price": str(new_price),
                "reason": str(item.get("rationale", "")),
            }
        )
        if len(actions) >= limit:
            break
    return actions


def _propose_routing_actions(data: dict[str, Any]) -> list[dict[str, Any]]:
    routes: list[dict[str, Any]] = []
    for route in data.get("routes", []):
        stops = [
            {
                "delivery_id": str(stop["delivery_id"]),
                "sequence": int(stop.get("sequence", 0)),
                "distance_km": str(stop.get("distance_from_previous_km", "0")),
            }
            for stop in route.get("stops", [])
        ]
        if stops:
            routes.append({"vehicle_id": str(route["vehicle_id"]), "stops": stops})
    if not routes:
        return []
    return [{"type": OperationType.ROUTE_DISPATCH.value, "routes": routes}]


async def propose_actions(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    actions: list[dict[str, Any]] = []
    errors: list[str] = list(state.get("errors", []))
    warehouse_id: uuid.UUID | None = None

    if any(
        result.get("agent") == AgentSlug.INVENTORY.value
        for result in state.get("agent_results", [])
    ):
        principal = principal_from_state(state["principal"])
        async with deps.session_factory() as session:
            from app.business.service import BusinessService

            warehouses = await BusinessService(session).warehouses(principal)
            warehouse_id = _recommended_warehouse(warehouses)
        if warehouse_id is None:
            errors.append("No warehouse is available for an approved replenishment")

    for result in state.get("agent_results", []):
        slug = result.get("agent")
        data = result.get("data") or {}
        if slug == AgentSlug.INVENTORY.value:
            actions.extend(_propose_inventory_actions(data, warehouse_id))
        elif slug == AgentSlug.PRICING.value:
            actions.extend(
                _propose_pricing_actions(
                    data, deps.settings.pricing_review_max_products
                )
            )
        elif slug == AgentSlug.ROUTING.value:
            actions.extend(_propose_routing_actions(data))

    # One approval decision covers the full proposal set; stable ordering makes the
    # persisted payload hash deterministic across replays.
    actions.sort(key=lambda item: (item["type"], str(item.get("product_id", ""))))
    return {"proposed_actions": actions, "errors": errors}


def requires_approval(state: OrchestratorState) -> str:
    return "approval" if state.get("proposed_actions") else "finalize"


@observed(name="orchestrator.approval", as_type="chain")
async def approval_request(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    execution_id = uuid.UUID(state["execution_id"])
    conversation_id = uuid.UUID(state["conversation_id"])
    requester = principal_from_state(state["principal"])
    payload = {
        "execution_id": state["execution_id"],
        "conversation_id": state["conversation_id"],
        "actions": state["proposed_actions"],
    }
    operation_types = sorted({str(item["type"]) for item in state["proposed_actions"]})
    operation_type = (
        operation_types[0]
        if len(operation_types) == 1
        else OperationType.MIXED.value
    )

    async with deps.session_factory() as session:
        service = ApprovalService(session, deps.settings)
        existing = await service.existing_for_proposal(execution_id, payload)
        if existing is None:
            existing = await service.create_request(
                execution_id=execution_id,
                conversation_id=conversation_id,
                requested_by=requester.user_id,
                operation_type=operation_type,
                payload=payload,
            )
            await ChatService(session, deps.event_bus).record_event(
                execution_id,
                ExecutionEventType.APPROVAL_REQUIRED,
                {
                    "approval_id": str(existing.id),
                    "operation_type": operation_type,
                    "action_count": len(state["proposed_actions"]),
                },
            )
        else:
            await session.refresh(existing)

        if existing.status == ApprovalStatus.PENDING.value:
            interrupt(
                {
                    "approval_id": str(existing.id),
                    "execution_id": state["execution_id"],
                    "actions": state["proposed_actions"],
                }
            )
            # On resume the API has already persisted the decision; reload instead
            # of trusting the resume value so replayed nodes stay idempotent.
            await session.refresh(existing)

        decision = existing.status
        approval_state = {
            "approval_id": str(existing.id),
            "decision": decision,
            "reason": existing.reason,
            "approver_id": (
                str(existing.decided_by) if existing.decided_by is not None else None
            ),
            "operation_type": existing.operation_type,
        }
    return {"approval": approval_state}


def approval_route(state: OrchestratorState) -> str:
    if (state.get("approval") or {}).get("decision") == ApprovalStatus.APPROVED.value:
        return "execute"
    return "finalize"


@observed(name="orchestrator.approved_actions", as_type="chain")
async def execute_approved_actions(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    approval_data = state.get("approval") or {}
    approver_id = approval_data.get("approver_id")
    if not approver_id:
        raise ValidationError("Approved action has no recorded approver")
    approver = Principal(
        user_id=uuid.UUID(str(approver_id)),
        email="",
        role=RoleName.MANAGER,
    )
    async with deps.session_factory() as session:
        approval = await session.get(ApprovalRequest, uuid.UUID(approval_data["approval_id"]))
        if approval is None:
            raise ValidationError("Approval request disappeared before execution")
        result = await ActionExecutor(session, deps.settings).execute(
            approval,
            state.get("proposed_actions", []),
            approver=approver,
        )
    await _record(
        deps,
        uuid.UUID(state["execution_id"]),
        ExecutionEventType.AGENT_UPDATE,
        {
            "stage": "approved_actions_executed",
            "approval_id": approval_data["approval_id"],
            "action_count": len(result.get("actions", [])),
        },
    )
    return {"execution_result": result}


def _compose_answer(state: OrchestratorState) -> str:
    sections = [
        item["answer"]
        for item in state.get("agent_results", [])
        if item.get("answer")
    ]
    answer = "\n\n".join(sections) or "No agent produced an answer for this request."
    approval = state.get("approval")
    if approval:
        if approval.get("decision") == ApprovalStatus.REJECTED.value:
            reason = approval.get("reason") or "No reason was provided."
            answer += f"\n\nThe proposed action was rejected by a manager: {reason}"
        elif approval.get("decision") == ApprovalStatus.APPROVED.value:
            answer += "\n\nThe approved action has been executed."
    if state.get("errors"):
        answer += "\n\nPartial failures: " + " ".join(state["errors"])
    return answer


async def finalize(
    state: OrchestratorState, *, deps: OrchestrationDependencies
) -> dict[str, Any]:
    execution_id = uuid.UUID(state["execution_id"])
    conversation_id = uuid.UUID(state["conversation_id"])
    answer = _compose_answer(state)
    has_results = bool(state.get("agent_results"))
    event_type = (
        ExecutionEventType.COMPLETED
        if has_results and not (state.get("errors") and not has_results)
        else ExecutionEventType.ERROR
    )
    result_payload: dict[str, Any] = {
        "answer": answer,
        "agents": [item.get("agent") for item in state.get("agent_results", [])],
        "proposed_action_count": len(state.get("proposed_actions", [])),
        "approval": state.get("approval"),
        "execution_result": state.get("execution_result"),
        "errors": state.get("errors", []),
    }
    async with deps.session_factory() as session:
        existing_message = await session.scalar(
            select(Message.id).where(
                Message.execution_id == execution_id,
                Message.role == MessageRole.ASSISTANT.value,
            )
        )
        if existing_message is None:
            session.add(
                Message(
                    conversation_id=conversation_id,
                    execution_id=execution_id,
                    role=MessageRole.ASSISTANT.value,
                    content=answer,
                )
            )
        session.add(
            AuditLog(
                actor_user_id=uuid.UUID(state["principal"]["principal_user_id"]),
                action=(
                    AuditAction.EXECUTION_COMPLETED.value
                    if event_type == ExecutionEventType.COMPLETED
                    else AuditAction.EXECUTION_FAILED.value
                ),
                resource_type="execution",
                resource_id=state["execution_id"],
                details={"thread_id": state["thread_id"]},
            )
        )
        await session.commit()

    await _record(
        deps,
        execution_id,
        event_type,
        {
            "answer_preview": answer[:500],
            "agent_count": len(state.get("agent_results", [])),
        },
        result=result_payload,
        error="; ".join(state.get("errors", [])) or None
        if event_type == ExecutionEventType.ERROR
        else None,
    )
    return {"final_answer": answer}


def build_orchestrator_graph(
    deps: OrchestrationDependencies,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
):
    """Compile the state graph; a checkpointer is mandatory for HITL persistence."""
    saver = checkpointer or deps.checkpointer
    if saver is None:
        raise ValidationError("A LangGraph checkpointer is required for orchestration")

    async def validate_node(state: OrchestratorState) -> dict[str, Any]:
        return await validate_request(state, deps=deps)

    async def route_node(state: OrchestratorState) -> dict[str, Any]:
        return await route_request(state, deps=deps)

    async def agents_node(state: OrchestratorState) -> dict[str, Any]:
        return await run_agents(state, deps=deps)

    async def propose_node(state: OrchestratorState) -> dict[str, Any]:
        return await propose_actions(state, deps=deps)

    async def approval_node(state: OrchestratorState) -> dict[str, Any]:
        return await approval_request(state, deps=deps)

    async def execute_node(state: OrchestratorState) -> dict[str, Any]:
        return await execute_approved_actions(state, deps=deps)

    async def finalize_node(state: OrchestratorState) -> dict[str, Any]:
        return await finalize(state, deps=deps)

    builder = StateGraph(OrchestratorState)
    builder.add_node("validate_request", validate_node)
    builder.add_node("route", route_node)
    builder.add_node("run_agents", agents_node)
    builder.add_node("propose_actions", propose_node)
    builder.add_node("approval_request", approval_node)
    builder.add_node("execute_approved_actions", execute_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "validate_request")
    builder.add_edge("validate_request", "route")
    builder.add_edge("route", "run_agents")
    builder.add_edge("run_agents", "propose_actions")
    builder.add_conditional_edges(
        "propose_actions", requires_approval, {"approval": "approval_request", "finalize": "finalize"}
    )
    builder.add_conditional_edges(
        "approval_request",
        approval_route,
        {"execute": "execute_approved_actions", "finalize": "finalize"},
    )
    builder.add_edge("execute_approved_actions", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=saver)
