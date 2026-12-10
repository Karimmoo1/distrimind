"""Validated outputs of the route optimizer."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field


class RouteStop(BaseModel):
    delivery_id: uuid.UUID
    order_id: uuid.UUID
    retailer_id: uuid.UUID
    business_name: str
    sequence: int = Field(ge=1)
    demand_units: int = Field(ge=0)
    distance_from_previous_km: float = Field(ge=0)


class VehicleRoute(BaseModel):
    vehicle_id: uuid.UUID
    plate_number: str
    driver_name: str
    capacity_units: int
    stops: list[RouteStop]
    total_distance_km: float = Field(ge=0)
    total_units: int = Field(ge=0)


class UnassignedStop(BaseModel):
    delivery_id: uuid.UUID
    retailer_id: uuid.UUID
    reason: str


class RoutingPlan(BaseModel):
    generated_at: datetime
    planned_date: date
    depot_warehouse_id: uuid.UUID | None = None
    method: str
    routes: list[VehicleRoute]
    unassigned_stops: list[UnassignedStop] = Field(default_factory=list)
    total_distance_km: float = Field(default=0.0, ge=0)
    total_assigned_stops: int = Field(default=0, ge=0)
    total_demand_units: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)
