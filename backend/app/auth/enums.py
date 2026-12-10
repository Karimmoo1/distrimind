"""Identity enums shared by models, services and API schemas."""

from __future__ import annotations

from enum import StrEnum


class RoleName(StrEnum):
    MANAGER = "MANAGER"
    SALES_REP = "SALES_REP"
    RETAILER = "RETAILER"


class InvitationStatus(StrEnum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
