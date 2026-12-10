"""Data access for identity and token records."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.enums import InvitationStatus, RoleName
from app.auth.models import (
    PasswordResetToken,
    RefreshToken,
    Role,
    User,
    UserInvitation,
)
from app.business.models import Retailer, SalesRepresentative


class AuthRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def role_by_name(self, name: RoleName) -> Role | None:
        return await self.session.scalar(select(Role).where(Role.name == name))

    async def role_by_id(self, role_id: uuid.UUID) -> Role | None:
        return await self.session.scalar(select(Role).where(Role.id == role_id))

    async def user_by_email(self, email: str) -> User | None:
        return await self.session.scalar(select(User).where(User.email == email.lower()))

    async def user_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self.session.scalar(select(User).where(User.id == user_id))

    async def add_user(self, user: User) -> User:
        self.session.add(user)
        await self.session.flush()
        return user

    async def list_users(self, limit: int, offset: int) -> tuple[list[User], int]:
        total = int(await self.session.scalar(select(func.count()).select_from(User)) or 0)
        users = list(
            (
                await self.session.scalars(
                    select(User).order_by(User.created_at.desc()).limit(limit).offset(offset)
                )
            ).all()
        )
        return users, total

    async def set_user_active(self, user_id: uuid.UUID, active: bool) -> None:
        await self.session.execute(
            update(User).where(User.id == user_id).values(is_active=active)
        )

    async def record_login(self, user_id: uuid.UUID, success: bool) -> None:
        if success:
            await self.session.execute(
                update(User)
                .where(User.id == user_id)
                .values(last_login_at=datetime.now().astimezone(), failed_login_attempts=0)
            )
        else:
            await self.session.execute(
                update(User)
                .where(User.id == user_id)
                .values(failed_login_attempts=User.failed_login_attempts + 1)
            )

    async def refresh_token_by_hash(self, token_hash: str) -> RefreshToken | None:
        return await self.session.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )

    async def add_refresh_token(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        family_id: uuid.UUID,
        expires_at: datetime,
    ) -> RefreshToken:
        token = RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            expires_at=expires_at,
        )
        self.session.add(token)
        await self.session.flush()
        return token

    async def revoke_refresh_token(
        self, token: RefreshToken, replaced_by_hash: str | None = None
    ) -> None:
        token.revoked_at = datetime.now().astimezone()
        token.replaced_by_hash = replaced_by_hash

    async def revoke_refresh_family(self, family_id: uuid.UUID) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now().astimezone())
        )

    async def revoke_all_refresh_tokens(self, user_id: uuid.UUID) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now().astimezone())
        )

    async def reset_token_by_hash(self, token_hash: str) -> PasswordResetToken | None:
        return await self.session.scalar(
            select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
        )

    async def add_reset_token(
        self, *, user_id: uuid.UUID, token_hash: str, expires_at: datetime
    ) -> PasswordResetToken:
        token = PasswordResetToken(
            user_id=user_id, token_hash=token_hash, expires_at=expires_at
        )
        self.session.add(token)
        await self.session.flush()
        return token

    async def mark_reset_token_used(self, token: PasswordResetToken) -> None:
        token.used_at = datetime.now().astimezone()

    async def invitation_by_hash(self, token_hash: str) -> UserInvitation | None:
        return await self.session.scalar(
            select(UserInvitation).where(UserInvitation.token_hash == token_hash)
        )

    async def add_invitation(
        self,
        *,
        email: str,
        role_id: uuid.UUID,
        invited_by: uuid.UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> UserInvitation:
        invitation = UserInvitation(
            email=email.lower(),
            role_id=role_id,
            invited_by=invited_by,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        self.session.add(invitation)
        await self.session.flush()
        return invitation

    async def list_invitations(
        self, limit: int, offset: int
    ) -> tuple[list[UserInvitation], int]:
        total = int(
            await self.session.scalar(select(func.count()).select_from(UserInvitation)) or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(UserInvitation)
                    .order_by(UserInvitation.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            ).all()
        )
        return rows, total

    async def retailer_by_user_id(self, user_id: uuid.UUID) -> Retailer | None:
        return await self.session.scalar(select(Retailer).where(Retailer.user_id == user_id))

    async def sales_rep_by_user_id(
        self, user_id: uuid.UUID
    ) -> SalesRepresentative | None:
        return await self.session.scalar(
            select(SalesRepresentative).where(SalesRepresentative.user_id == user_id)
        )

    async def add_retailer(self, retailer: Retailer) -> Retailer:
        self.session.add(retailer)
        await self.session.flush()
        return retailer

    async def add_sales_representative(
        self, representative: SalesRepresentative
    ) -> SalesRepresentative:
        self.session.add(representative)
        await self.session.flush()
        return representative

    async def expire_pending_invitations(self) -> int:
        result = await self.session.execute(
            update(UserInvitation)
            .where(
                UserInvitation.status == InvitationStatus.PENDING,
                UserInvitation.expires_at <= datetime.now().astimezone(),
            )
            .values(status=InvitationStatus.EXPIRED)
        )
        return int(result.rowcount or 0)
