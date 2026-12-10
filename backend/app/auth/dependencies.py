"""Principal extraction, token validation and role-based authorization."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.enums import RoleName
from app.auth.repository import AuthRepository
from app.auth.security import decode_access_token
from app.business.models import RetailerAssignment
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.logging import user_id_var
from app.db.session import get_session

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token")


@dataclass(frozen=True, slots=True)
class Principal:
    """Authenticated user plus their resolved data scope. Built only from the token + DB."""

    user_id: uuid.UUID
    email: str
    role: RoleName
    retailer_id: uuid.UUID | None = None
    sales_representative_id: uuid.UUID | None = None
    assigned_retailer_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    @property
    def is_manager(self) -> bool:
        return self.role == RoleName.MANAGER

    @property
    def is_sales_rep(self) -> bool:
        return self.role == RoleName.SALES_REP

    @property
    def is_retailer(self) -> bool:
        return self.role == RoleName.RETAILER

    def require_role(self, roles: Iterable[RoleName]) -> None:
        if self.role not in set(roles):
            raise PermissionDeniedError(
                f"Requires one of: {', '.join(role.value for role in roles)}"
            )

    def require_manager(self) -> None:
        self.require_role({RoleName.MANAGER})

    def can_access_retailer(self, retailer_id: uuid.UUID) -> bool:
        if self.is_manager:
            return True
        if self.is_retailer:
            return self.retailer_id == retailer_id
        return retailer_id in self.assigned_retailer_ids

    def require_retailer_access(self, retailer_id: uuid.UUID) -> None:
        if not self.can_access_retailer(retailer_id):
            raise PermissionDeniedError("Retailer data is outside your assigned scope")

    def require_self(self, user_id: uuid.UUID) -> None:
        if not self.is_manager and self.user_id != user_id:
            raise PermissionDeniedError("You can only access your own resources")


async def build_principal(session: AsyncSession, user_id: uuid.UUID, email: str, role: RoleName) -> Principal:
    repo = AuthRepository(session)
    retailer_id: uuid.UUID | None = None
    sales_rep_id: uuid.UUID | None = None
    assigned: frozenset[uuid.UUID] = frozenset()

    if role == RoleName.RETAILER:
        retailer = await repo.retailer_by_user_id(user_id)
        if retailer is not None:
            retailer_id = retailer.id
    elif role == RoleName.SALES_REP:
        representative = await repo.sales_rep_by_user_id(user_id)
        if representative is not None:
            sales_rep_id = representative.id
            rows = await session.scalars(
                select(RetailerAssignment.retailer_id).where(
                    RetailerAssignment.sales_representative_id == representative.id,
                    RetailerAssignment.is_active.is_(True),
                )
            )
            assigned = frozenset(rows.all())

    return Principal(
        user_id=user_id,
        email=email,
        role=role,
        retailer_id=retailer_id,
        sales_representative_id=sales_rep_id,
        assigned_retailer_ids=assigned,
    )


async def get_current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Bearer token is required")
    claims = decode_access_token(credentials.credentials)
    repo = AuthRepository(session)
    user = await repo.user_by_id(claims.subject)
    if user is None or not user.is_active:
        raise AuthenticationError("User account is inactive or does not exist")
    principal = await build_principal(session, user.id, user.email, user.role_name)
    if claims.role != principal.role:
        raise AuthenticationError("Token role no longer matches the user account")
    request.state.user_id = str(principal.user_id)
    token = user_id_var.set(str(principal.user_id))
    request.state._user_id_token = token
    return principal


def require_roles(*roles: RoleName) -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        principal: Annotated[Principal, Depends(get_current_principal)],
    ) -> Principal:
        principal.require_role(roles)
        return principal

    return dependency


require_manager = require_roles(RoleName.MANAGER)
require_manager_or_rep = require_roles(RoleName.MANAGER, RoleName.SALES_REP)
require_retailer = require_roles(RoleName.RETAILER)
CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]
ManagerPrincipal = Annotated[Principal, Depends(require_manager)]
ManagerOrRepPrincipal = Annotated[Principal, Depends(require_manager_or_rep)]
