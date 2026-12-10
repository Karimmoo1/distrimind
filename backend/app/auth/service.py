"""Authentication use cases: signup, login, token rotation, invitations, password reset."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import schemas
from app.auth.dependencies import Principal
from app.auth.enums import InvitationStatus, RoleName
from app.auth.models import User
from app.auth.repository import AuthRepository
from app.auth.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)
from app.business.enums import EntityStatus
from app.business.models import Retailer, SalesRepresentative
from app.core.config import get_settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    PermissionDeniedError,
    ResourceNotFoundError,
    TokenExpiredError,
    TokenInvalidError,
    ValidationError,
)
from app.core.logging import logger
from app.db.base import ensure_aware

INVITATION_TTL_SECONDS = 7 * 24 * 3600
PASSWORD_RESET_TTL_SECONDS = 3600


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = AuthRepository(session)
        self.settings = get_settings()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    async def _issue_tokens(
        self, user_id: uuid.UUID, role: RoleName, family_id: uuid.UUID | None = None
    ) -> schemas.TokenPair:
        access = create_access_token(user_id, role)
        refresh_raw = generate_opaque_token()
        await self.repo.add_refresh_token(
            user_id=user_id,
            token_hash=hash_token(refresh_raw),
            family_id=family_id or uuid.uuid4(),
            expires_at=self._now()
            + timedelta(seconds=self.settings.refresh_token_ttl_seconds),
        )
        return schemas.TokenPair(
            access_token=access,
            refresh_token=refresh_raw,
            expires_in=self.settings.access_token_ttl_seconds,
        )

    async def signup(self, payload: schemas.SignupRequest) -> schemas.TokenPair:
        """Public registration: only the RETAILER role can ever be created here."""
        email = payload.email.strip().lower()
        if await self.repo.user_by_email(email):
            raise ConflictError("An account with this email already exists")
        role = await self.repo.role_by_name(RoleName.RETAILER)
        if role is None:
            raise DependencyMissing("Identity roles have not been seeded")
        user = await self.repo.add_user(
            _new_user(email=email, password=payload.password, full_name=payload.full_name,
                      phone=payload.phone, role_id=role.id, verified=False)
        )
        await self.repo.add_retailer(
            Retailer(
                user_id=user.id,
                business_name=payload.business_name or payload.full_name,
                contact_email=email,
                phone=payload.phone,
                city=payload.city,
                status=EntityStatus.ACTIVE,
            )
        )
        logger.info("retailer self-registration", extra={"user_id": str(user.id)})
        return await self._issue_tokens(user.id, RoleName.RETAILER)

    async def login(self, payload: schemas.LoginRequest) -> schemas.TokenPair:
        email = payload.email.strip().lower()
        user = await self.repo.user_by_email(email)
        if user is None:
            # Constant-ish work to reduce user enumeration timing differences.
            verify_password(hash_password(generate_opaque_token()), payload.password)
            raise AuthenticationError("Invalid email or password")
        if not user.is_active:
            raise AuthenticationError("Account is disabled")
        if not verify_password(user.hashed_password, payload.password):
            await self.repo.record_login(user.id, success=False)
            raise AuthenticationError("Invalid email or password")
        if needs_rehash(user.hashed_password):
            user.hashed_password = hash_password(payload.password)
        await self.repo.record_login(user.id, success=True)
        logger.info("user login", extra={"user_id": str(user.id)})
        return await self._issue_tokens(user.id, user.role_name)

    async def refresh(self, raw_token: str) -> schemas.TokenPair:
        token_hash = hash_token(raw_token)
        token = await self.repo.refresh_token_by_hash(token_hash)
        if token is None:
            raise TokenInvalidError("Refresh token is not recognized")
        if token.is_revoked:
            # Reuse of a rotated token means it leaked: revoke the whole family.
            await self.repo.revoke_refresh_family(token.family_id)
            raise TokenInvalidError("Refresh token has been revoked")
        if token.is_expired:
            raise TokenExpiredError("Refresh token has expired")
        user = await self.repo.user_by_id(token.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("User account is inactive or does not exist")
        pair = await self._issue_tokens(user.id, user.role_name, family_id=token.family_id)
        await self.repo.revoke_refresh_token(token, hash_token(pair.refresh_token))
        logger.info("refresh token rotated", extra={"user_id": str(user.id)})
        return pair

    async def logout(self, raw_token: str) -> None:
        token = await self.repo.refresh_token_by_hash(hash_token(raw_token))
        if token is not None and not token.is_revoked:
            await self.repo.revoke_refresh_family(token.family_id)
            logger.info("user logout", extra={"user_id": str(token.user_id)})

    async def me(self, principal: Principal) -> schemas.MeResult:
        user = await self.repo.user_by_id(principal.user_id)
        if user is None:
            raise ResourceNotFoundError("User account not found")
        return schemas.MeResult(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=principal.role,
            is_active=user.is_active,
            is_verified=user.is_verified,
            created_at=user.created_at,
            retailer_id=principal.retailer_id,
            sales_representative_id=principal.sales_representative_id,
        )

    async def forgot_password(
        self, email: str
    ) -> schemas.ForgotPasswordResult:
        user = await self.repo.user_by_email(email.strip().lower())
        if user is None:
            logger.info("password reset requested for unknown account")
            return schemas.ForgotPasswordResult()
        raw = generate_opaque_token()
        await self.repo.add_reset_token(
            user_id=user.id,
            token_hash=hash_token(raw),
            expires_at=self._now() + timedelta(seconds=PASSWORD_RESET_TTL_SECONDS),
        )
        logger.info("password reset token issued", extra={"user_id": str(user.id)})
        # No mail provider is part of the blueprint; development exposes the token
        # explicitly so the reset flow can be validated locally.
        return schemas.ForgotPasswordResult(
            dev_reset_token=None if self.settings.is_production else raw
        )

    async def reset_password(self, payload: schemas.ResetPasswordRequest) -> None:
        token = await self.repo.reset_token_by_hash(hash_token(payload.token))
        if token is None or token.used_at is not None:
            raise TokenInvalidError("Password reset token is invalid or already used")
        if ensure_aware(token.expires_at) <= self._now():
            raise TokenExpiredError("Password reset token has expired")
        user = await self.repo.user_by_id(token.user_id)
        if user is None:
            raise ResourceNotFoundError("User account not found")
        user.hashed_password = hash_password(payload.password)
        await self.repo.mark_reset_token_used(token)
        await self.repo.revoke_all_refresh_tokens(user.id)
        logger.info("password reset completed", extra={"user_id": str(user.id)})

    async def create_invitation(
        self, payload: schemas.InvitationCreateRequest, inviter_id: uuid.UUID
    ) -> schemas.InvitationResult:
        if payload.role not in {RoleName.SALES_REP, RoleName.RETAILER}:
            raise PermissionDeniedError("Managers cannot invite managers")
        email = payload.email.strip().lower()
        if await self.repo.user_by_email(email):
            raise ConflictError("An account with this email already exists")
        role = await self.repo.role_by_name(payload.role)
        if role is None:
            raise DependencyMissing("Identity roles have not been seeded")
        raw = generate_opaque_token()
        invitation = await self.repo.add_invitation(
            email=email,
            role_id=role.id,
            invited_by=inviter_id,
            token_hash=hash_token(raw),
            expires_at=self._now() + timedelta(seconds=INVITATION_TTL_SECONDS),
        )
        logger.info(
            "invitation created",
            extra={"invitation_id": str(invitation.id), "role": payload.role.value},
        )
        return schemas.InvitationResult(
            id=invitation.id,
            email=invitation.email,
            role=payload.role,
            status=invitation.status.value,
            expires_at=invitation.expires_at,
            invite_token=raw,
        )

    async def accept_invitation(
        self, payload: schemas.AcceptInvitationRequest
    ) -> schemas.TokenPair:
        invitation = await self.repo.invitation_by_hash(hash_token(payload.token))
        if invitation is None:
            raise TokenInvalidError("Invitation token is invalid")
        if invitation.status != InvitationStatus.PENDING:
            raise ValidationError("Invitation is no longer pending")
        if ensure_aware(invitation.expires_at) <= self._now():
            invitation.status = InvitationStatus.EXPIRED
            raise TokenExpiredError("Invitation has expired")
        email = invitation.email.lower()
        if await self.repo.user_by_email(email):
            raise ConflictError("An account with this email already exists")
        user = await self.repo.add_user(
            _new_user(
                email=email,
                password=payload.password,
                full_name=payload.full_name,
                phone=payload.phone,
                role_id=invitation.role_id,
                verified=True,
            )
        )
        role = await self.repo.role_by_id(invitation.role_id)
        if role is None:
            raise DependencyMissing("Invitation role no longer exists")
        if role.name == RoleName.RETAILER:
            await self.repo.add_retailer(
                Retailer(
                    user_id=user.id,
                    business_name=payload.business_name or payload.full_name,
                    contact_email=email,
                    phone=payload.phone,
                    status=EntityStatus.ACTIVE,
                )
            )
        elif role.name == RoleName.SALES_REP:
            await self.repo.add_sales_representative(
                SalesRepresentative(
                    user_id=user.id, manager_id=invitation.invited_by, is_active=True
                )
            )
        invitation.status = InvitationStatus.ACCEPTED
        invitation.accepted_at = self._now()
        logger.info(
            "invitation accepted",
            extra={"user_id": str(user.id), "role": role.name.value},
        )
        return await self._issue_tokens(user.id, role.name)


def _new_user(
    *,
    email: str,
    password: str,
    full_name: str,
    phone: str | None,
    role_id: uuid.UUID,
    verified: bool,
) -> User:
    return User(
        email=email,
        hashed_password=hash_password(password),
        full_name=full_name.strip(),
        phone=phone,
        role_id=role_id,
        is_active=True,
        is_verified=verified,
    )


class DependencyMissing(ConflictError):
    """Raised when required seed data (roles) is absent."""
