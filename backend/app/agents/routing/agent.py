"""Routing Agent: optimized, capacity-aware delivery plans."""

from __future__ import annotations

from datetime import date

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import AgentRequest, AgentResult, BaseAgent, Citation
from app.agents.question import parse_target_date
from app.agents.routing.schemas import RoutingPlan
from app.agents.routing.service import RoutingService
from app.chat.enums import AgentSlug
from app.core.errors import ValidationError
from app.db.session import get_session


class RoutingAgent(BaseAgent):
    slug = AgentSlug.ROUTING

    def __init__(self, service: RoutingService) -> None:
        self.service = service

    async def run(self, request: AgentRequest) -> AgentResult:
        value = request.metadata.get("planned_date")
        planned_date: date | None = None
        if value:
            try:
                planned_date = date.fromisoformat(value)
            except ValueError as exc:
                raise ValidationError("planned_date must be an ISO date (YYYY-MM-DD)") from exc
        else:
            # "tomorrow" or an ISO date in the question; otherwise the service default (today).
            planned_date = parse_target_date(request.question)
        result = await self.service.optimize(request.principal, planned_date=planned_date)
        return self._to_agent_result(request, result)

    @staticmethod
    def _to_agent_result(request: AgentRequest, result: RoutingPlan) -> AgentResult:
        lines = "\n".join(
            f"- {route.plate_number} ({route.driver_name}): "
            f"{len(route.stops)} stops, {route.total_units}/{route.capacity_units} units, "
            f"{route.total_distance_km:.1f} km"
            for route in result.routes
        )
        answer = (
            f"Delivery plan for {result.planned_date.isoformat()} using {result.method}: "
            f"{result.total_assigned_stops} stops across {len(result.routes)} vehicles, "
            f"{result.total_distance_km:.1f} km total distance.\n"
            f"Vehicle routes:\n{lines or '- No routes were required.'}"
        )
        if result.unassigned_stops:
            answer += f"\n{len(result.unassigned_stops)} stop(s) could not be assigned; see structured data."
        if result.warnings:
            answer += "\nNotes: " + " ".join(result.warnings)
        citations = [
            Citation(
                source_id=str(route.vehicle_id),
                title=f"Vehicle {route.plate_number}",
                excerpt=f"Capacity {route.capacity_units} units; assigned {route.total_units} units",
                source="deliveries_vehicles_warehouses",
            )
            for route in result.routes
        ]
        return AgentResult(
            agent=AgentSlug.ROUTING,
            answer=answer,
            citations=citations,
            data=result.model_dump(mode="json"),
            metadata={
                "conversation_id": str(request.conversation_id or ""),
                "planned_date": result.planned_date.isoformat(),
                "method": result.method,
                "approval_required": "true" if result.routes else "false",
            },
        )


def get_routing_agent(
    session: AsyncSession = Depends(get_session),
) -> RoutingAgent:
    return RoutingAgent(RoutingService(session))
