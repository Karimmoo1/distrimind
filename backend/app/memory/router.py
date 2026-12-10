"""Long-term memory API. Every handler works only on the caller's own facts."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentPrincipal
from app.core.responses import success
from app.db.session import get_session
from app.memory.schemas import MemoryCreate, MemoryResult
from app.memory.service import MemoryService

router = APIRouter(prefix="/memory", tags=["memory"])


def _service(session: AsyncSession = Depends(get_session)) -> MemoryService:
    return MemoryService(session)


def _dump(memory) -> dict:  # type: ignore[no-untyped-def]
    return MemoryResult.model_validate(memory).model_dump(mode="json")


@router.get("", summary="List my remembered facts")
async def list_memories(
    request: Request,
    principal: CurrentPrincipal,
    service: MemoryService = Depends(_service),
) -> dict:
    return success(request, [_dump(row) for row in await service.list_mine(principal)])


@router.post("", summary="Save a fact about me")
async def save_memory(
    request: Request,
    payload: MemoryCreate,
    principal: CurrentPrincipal,
    service: MemoryService = Depends(_service),
) -> dict:
    memory, created = await service.save(principal, payload.content, kind=payload.kind)
    return success(request, {**_dump(memory), "created": created})


@router.delete("/{memory_id}", summary="Delete one of my facts")
async def delete_memory(
    request: Request,
    memory_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: MemoryService = Depends(_service),
) -> dict:
    await service.delete_mine(principal, memory_id)
    return success(request, {"id": str(memory_id), "deleted": True})


@router.delete("", summary="Forget everything about me")
async def forget_me(
    request: Request,
    principal: CurrentPrincipal,
    service: MemoryService = Depends(_service),
) -> dict:
    return success(request, {"deleted": await service.forget_all(principal)})
