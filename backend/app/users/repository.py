"""Data access for retailer assignments."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.models import Retailer, RetailerAssignment, SalesRepresentative
from app.core.errors import ResourceNotFoundError


class AssignmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ensure_exists(self, retailer_id: uuid.UUID, representative_id: uuid.UUID) -> None:
        retailer = await self.session.scalar(select(Retailer.id).where(Retailer.id == retailer_id))
        if retailer is None:
            raise ResourceNotFoundError("Retailer not found")
        rep = await self.session.scalar(
            select(SalesRepresentative.id).where(
                SalesRepresentative.id == representative_id
            )
        )
        if rep is None:
            raise ResourceNotFoundError("Sales representative not found")

    async def existing(self, retailer_id: uuid.UUID, representative_id: uuid.UUID) -> RetailerAssignment | None:
        return await self.session.scalar(
            select(RetailerAssignment).where(
                RetailerAssignment.retailer_id == retailer_id,
                RetailerAssignment.sales_representative_id == representative_id,
            )
        )

    async def add(self, assignment: RetailerAssignment) -> RetailerAssignment:
        self.session.add(assignment)
        await self.session.flush()
        return assignment
