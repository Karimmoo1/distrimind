"""Use cases for manager-controlled assignments."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.users.repository import AssignmentRepository
from app.users.schemas import AssignmentCreate
from app.business.models import RetailerAssignment


class AssignmentService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = AssignmentRepository(session)

    async def assign(self, payload: AssignmentCreate) -> RetailerAssignment:
        await self.repo.ensure_exists(payload.retailer_id, payload.sales_representative_id)
        existing = await self.repo.existing(
            payload.retailer_id, payload.sales_representative_id
        )
        if existing is not None:
            if existing.is_active:
                raise ConflictError("Retailer is already assigned to this representative")
            existing.is_active = True
            return existing
        return await self.repo.add(
            RetailerAssignment(
                retailer_id=payload.retailer_id,
                sales_representative_id=payload.sales_representative_id,
                is_active=True,
            )
        )
