"""Approval and audit enumerations."""

from __future__ import annotations

from enum import StrEnum


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class OperationType(StrEnum):
    REORDER = "reorder"
    PRICE_CHANGE = "price_change"
    ROUTE_DISPATCH = "route_dispatch"
    MIXED = "mixed"
