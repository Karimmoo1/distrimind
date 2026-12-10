"""Manager endpoints for users, invitations and assignments."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import schemas as auth_schemas
from app.auth.dependencies import ManagerPrincipal, require_manager
from app.auth.repository import AuthRepository
from app.auth.service import AuthService
from app.business.models import RetailerAssignment
from app.core.errors import ConflictError
from app.core.responses import paginated, success
from app.db.session import get_session
from app.users import schemas
from app.users.service import AssignmentService

router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(require_manager)])


@router.get("", summary="List users (Manager only)")
async def list_users(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> dict:
    users, total = await AuthRepository(session).list_users(page_size, (page - 1) * page_size)
    items = [
        auth_schemas.UserResult(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=user.role.name,
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
        ).model_dump(mode="json")
        for user in users
    ]
    return paginated(request, items, total=total, page=page, page_size=page_size)


@router.post("/invitations", status_code=201, summary="Invite a sales rep or retailer")
async def create_invitation(
    request: Request,
    payload: auth_schemas.InvitationCreateRequest,
    principal: ManagerPrincipal,
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await AuthService(session).create_invitation(payload, principal.user_id)
    return success(request, result.model_dump(mode="json"))


@router.get("/invitations", summary="List invitations (Manager only)")
async def list_invitations(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows, total = await AuthRepository(session).list_invitations(
        page_size, (page - 1) * page_size
    )
    items = [
        auth_schemas.InvitationResult(
            id=row.id,
            email=row.email,
            role=row.role.name,
            status=row.status.value,
            expires_at=row.expires_at,
        ).model_dump(mode="json")
        for row in rows
    ]
    return paginated(request, items, total=total, page=page, page_size=page_size)


@router.post("/{user_id}/deactivate", summary="Disable a user account")
async def deactivate_user(
    request: Request,
    user_id: str,
    principal: ManagerPrincipal,
    session: AsyncSession = Depends(get_session),
) -> dict:
    target = uuid.UUID(user_id)
    if target == principal.user_id:
        raise ConflictError("Managers cannot deactivate their own account")
    await AuthRepository(session).set_user_active(target, False)
    await AuthRepository(session).revoke_all_refresh_tokens(target)
    return success(request, {"user_id": user_id, "is_active": False})


@router.post("/assignments", status_code=201, summary="Assign a retailer to a sales rep")
async def create_assignment(
    request: Request,
    payload: schemas.AssignmentCreate,
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignment: RetailerAssignment = await AssignmentService(session).assign(payload)
    return success(
        request,
        schemas.AssignmentResult.model_validate(assignment).model_dump(mode="json"),
    )
