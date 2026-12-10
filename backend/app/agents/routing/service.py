"""Capacitated vehicle routing with Google OR-Tools and a deterministic fallback."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone

from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.routing.schemas import (
    RouteStop,
    RoutingPlan,
    UnassignedStop,
    VehicleRoute,
)
from app.auth.dependencies import Principal
from app.business.models import Delivery, Retailer, Vehicle, Warehouse
from app.business.service import BusinessService
from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

DISTANCE_SCALE = 1_000  # OR-Tools expects integer arc costs.


@dataclass(frozen=True, slots=True)
class Stop:
    delivery: Delivery
    retailer: Retailer
    demand_units: int


class RoutingService:
    """Build a repeatable, capacity-feasible plan from scoped delivery data."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self.business = BusinessService(session)
        self.settings = settings or get_settings()

    async def optimize(self, principal: Principal, *, planned_date: date | None = None) -> RoutingPlan:
        target_date = planned_date or date.today()
        deliveries = list(
            await self.business.deliveries(
                principal,
                planned_from=target_date,
                planned_to=target_date,
                limit=self.settings.route_max_stops,
            )
        )
        plan = RoutingPlan(
            generated_at=datetime.now(timezone.utc),
            planned_date=target_date,
            depot_warehouse_id=None,
            method="ortools_cvrp",
            routes=[],
        )
        if not deliveries:
            plan.warnings.append("No deliveries are scheduled for the requested date")
            return plan

        warehouses = list(await self.business.warehouses(principal))
        depot = next((item for item in warehouses if item.latitude is not None and item.longitude is not None), None)
        if depot is None:
            plan.warnings.append("No warehouse with coordinates is available as a depot")
            return plan
        plan.depot_warehouse_id = depot.id

        retailers = {item.id: item for item in await self.business.retailers(principal)}
        vehicles = [
            item for item in await self.business.vehicles(principal) if item.capacity_units > 0
        ]
        if not vehicles:
            plan.warnings.append("No active vehicle with positive capacity is available")
            return plan

        demand_by_delivery = await self._demands(principal, deliveries)
        stops: list[Stop] = []
        unassigned: list[UnassignedStop] = []
        largest_capacity = max(item.capacity_units for item in vehicles)
        for delivery in deliveries:
            retailer = retailers.get(delivery.retailer_id)
            if retailer is None or retailer.latitude is None or retailer.longitude is None:
                unassigned.append(
                    UnassignedStop(
                        delivery_id=delivery.id,
                        retailer_id=delivery.retailer_id,
                        reason="Missing retailer coordinates",
                    )
                )
                continue
            demand = demand_by_delivery.get(delivery.id, 0)
            if demand > largest_capacity:
                unassigned.append(
                    UnassignedStop(
                        delivery_id=delivery.id,
                        retailer_id=delivery.retailer_id,
                        reason="Demand exceeds the largest available vehicle capacity",
                    )
                )
                continue
            stops.append(Stop(delivery, retailer, demand))

        if not stops:
            plan.unassigned_stops = unassigned
            plan.warnings.append("No delivery stop is routable with the available data")
            return plan

        coordinates = [self._point(depot)] + [self._point(stop.retailer) for stop in stops]
        distances = self._distance_matrix(coordinates)
        demands = [0] + [stop.demand_units for stop in stops]
        used_vehicles = vehicles[: min(len(vehicles), len(stops))]
        capacities = [item.capacity_units for item in used_vehicles]

        routes, solver_unassigned = self._solve(
            stops, used_vehicles, distances, demands, capacities, depot
        )
        if routes is None:
            logger.warning("route_solver_failed_using_fallback", extra={"planned_date": target_date.isoformat()})
            plan.method = "greedy_nearest_neighbor"
            plan.warnings.append("OR-Tools did not find a solution; used deterministic greedy fallback")
            routes, solver_unassigned = self._greedy(stops, used_vehicles, distances, depot)

        plan.routes = routes
        plan.unassigned_stops = [*unassigned, *solver_unassigned]
        plan.total_distance_km = round(sum(route.total_distance_km for route in routes), 2)
        plan.total_assigned_stops = sum(len(route.stops) for route in routes)
        plan.total_demand_units = sum(route.total_units for route in routes)
        return plan

    async def _demands(
        self, principal: Principal, deliveries: list[Delivery]
    ) -> dict[uuid.UUID, int]:
        order_ids = {delivery.order_id for delivery in deliveries}
        totals: dict[uuid.UUID, int] = defaultdict(int)
        items = await self.business.order_items_for_orders(principal, order_ids)
        for item in items:
            totals[item.order_id] += item.quantity
        return {
            delivery.id: totals.get(delivery.order_id, 0)
            for delivery in deliveries
        }

    @staticmethod
    def _point(entity: Retailer | Warehouse) -> tuple[float, float]:
        return float(entity.latitude), float(entity.longitude)

    @staticmethod
    def _haversine_km(first: tuple[float, float], second: tuple[float, float]) -> float:
        lat1, lon1 = math.radians(first[0]), math.radians(first[1])
        lat2, lon2 = math.radians(second[0]), math.radians(second[1])
        dlat, dlon = lat2 - lat1, lon2 - lon1
        value = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        )
        return 6_371.0 * 2 * math.asin(math.sqrt(value))

    def _distance_matrix(self, points: list[tuple[float, float]]) -> list[list[int]]:
        size = len(points)
        return [
            [
                int(round(self._haversine_km(points[from_index], points[to_index]) * DISTANCE_SCALE))
                for to_index in range(size)
            ]
            for from_index in range(size)
        ]

    def _solve(
        self,
        stops: list[Stop],
        vehicles: list[Vehicle],
        distances: list[list[int]],
        demands: list[int],
        capacities: list[int],
        depot: Warehouse,
    ) -> tuple[list[VehicleRoute] | None, list[UnassignedStop]]:
        try:
            manager = pywrapcp.RoutingIndexManager(len(distances), len(vehicles), 0)
            routing = pywrapcp.RoutingModel(manager)

            def distance_callback(from_index: int, to_index: int) -> int:
                return distances[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)]

            distance_id = routing.RegisterTransitCallback(distance_callback)
            routing.SetArcCostEvaluatorOfAllVehicles(distance_id)

            def demand_callback(from_index: int) -> int:
                return demands[manager.IndexToNode(from_index)]

            demand_id = routing.RegisterUnaryTransitCallback(demand_callback)
            routing.AddDimensionWithVehicleCapacity(
                demand_id, 0, capacities, True, "Capacity"
            )

            penalty = max(1, sum(sum(row) for row in distances) * 10)
            for node in range(1, len(distances)):
                routing.AddDisjunction([manager.NodeToIndex(node)], penalty)

            parameters = pywrapcp.DefaultRoutingSearchParameters()
            parameters.first_solution_strategy = (
                routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
            )
            parameters.local_search_metaheuristic = (
                routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
            )
            parameters.time_limit.FromSeconds(self.settings.route_solver_time_seconds)
            assignment = routing.SolveWithParameters(parameters)
            if assignment is None:
                return None, []

            routes = self._extract_routes(
                assignment, routing, manager, stops, vehicles, distances
            )
            visited_nodes = {
                manager.IndexToNode(node)
                for route in routes
                for stop in route.stops
                for node in [self._node_for_stop(stops, stop.delivery_id)]
            }
            dropped = [
                UnassignedStop(
                    delivery_id=stop.delivery.id,
                    retailer_id=stop.retailer.id,
                    reason="Solver left the stop unassigned to preserve capacity feasibility",
                )
                for index, stop in enumerate(stops, start=1)
                if index not in visited_nodes
            ]
            return routes, dropped
        except Exception as exc:  # noqa: BLE001 - solver errors must not crash the agent
            logger.warning(
                "route_solver_error",
                extra={"reason": type(exc).__name__},
            )
            return None, []

    @staticmethod
    def _node_for_stop(stops: list[Stop], delivery_id: uuid.UUID) -> int:
        return next(
            index for index, stop in enumerate(stops, start=1)
            if stop.delivery.id == delivery_id
        )

    def _extract_routes(
        self,
        assignment: object,
        routing: object,
        manager: object,
        stops: list[Stop],
        vehicles: list[Vehicle],
        distances: list[list[int]],
    ) -> list[VehicleRoute]:
        routes: list[VehicleRoute] = []
        for vehicle_index, vehicle in enumerate(vehicles):
            if not routing.IsVehicleUsed(assignment, vehicle_index):
                continue
            index = routing.Start(vehicle_index)
            previous_node = 0
            route_stops: list[RouteStop] = []
            total_distance = 0
            while not routing.IsEnd(index):
                node = manager.IndexToNode(index)
                if node != 0:
                    stop = stops[node - 1]
                    leg = distances[previous_node][node]
                    total_distance += leg
                    route_stops.append(
                        RouteStop(
                            delivery_id=stop.delivery.id,
                            order_id=stop.delivery.order_id,
                            retailer_id=stop.retailer.id,
                            business_name=stop.retailer.business_name,
                            sequence=len(route_stops) + 1,
                            demand_units=stop.demand_units,
                            distance_from_previous_km=round(leg / DISTANCE_SCALE, 2),
                        )
                    )
                    previous_node = node
                index = assignment.Value(routing.NextVar(index))
            return_leg = distances[previous_node][0]
            total_distance += return_leg
            routes.append(
                VehicleRoute(
                    vehicle_id=vehicle.id,
                    plate_number=vehicle.plate_number,
                    driver_name=vehicle.driver_name,
                    capacity_units=vehicle.capacity_units,
                    stops=route_stops,
                    total_distance_km=round(total_distance / DISTANCE_SCALE, 2),
                    total_units=sum(stop.demand_units for stop in route_stops),
                )
            )
        return routes

    def _greedy(
        self,
        stops: list[Stop],
        vehicles: list[Vehicle],
        distances: list[list[int]],
        depot: Warehouse,
    ) -> tuple[list[VehicleRoute], list[UnassignedStop]]:
        pending = sorted(
            enumerate(stops, start=1),
            key=lambda pair: (distances[0][pair[0]], pair[1].delivery.id),
        )
        loads = [0 for _ in vehicles]
        last_node = [0 for _ in vehicles]
        route_stops: list[list[RouteStop]] = [[] for _ in vehicles]
        distance_totals = [0 for _ in vehicles]
        unassigned: list[UnassignedStop] = []

        for node, stop in pending:
            candidates = [
                index
                for index, vehicle in enumerate(vehicles)
                if loads[index] + stop.demand_units <= vehicle.capacity_units
            ]
            if not candidates:
                unassigned.append(
                    UnassignedStop(
                        delivery_id=stop.delivery.id,
                        retailer_id=stop.retailer.id,
                        reason="No vehicle has remaining capacity",
                    )
                )
                continue
            chosen = min(
                candidates,
                key=lambda index: (distances[last_node[index]][node], loads[index], index),
            )
            leg = distances[last_node[chosen]][node]
            distance_totals[chosen] += leg
            route_stops[chosen].append(
                RouteStop(
                    delivery_id=stop.delivery.id,
                    order_id=stop.delivery.order_id,
                    retailer_id=stop.retailer.id,
                    business_name=stop.retailer.business_name,
                    sequence=len(route_stops[chosen]) + 1,
                    demand_units=stop.demand_units,
                    distance_from_previous_km=round(leg / DISTANCE_SCALE, 2),
                )
            )
            loads[chosen] += stop.demand_units
            last_node[chosen] = node

        routes: list[VehicleRoute] = []
        for index, vehicle in enumerate(vehicles):
            if not route_stops[index]:
                continue
            distance_totals[index] += distances[last_node[index]][0]
            routes.append(
                VehicleRoute(
                    vehicle_id=vehicle.id,
                    plate_number=vehicle.plate_number,
                    driver_name=vehicle.driver_name,
                    capacity_units=vehicle.capacity_units,
                    stops=route_stops[index],
                    total_distance_km=round(distance_totals[index] / DISTANCE_SCALE, 2),
                    total_units=loads[index],
                )
            )
        return routes, unassigned
