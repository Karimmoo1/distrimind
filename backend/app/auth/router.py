"""Authentication API: signup, login, refresh, logout, profile, invitations, password reset."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import schemas
from app.auth.dependencies import CurrentPrincipal
from app.auth.service import AuthService
from app.core.responses import success
from app.db.session import get_session

router = APIRouter(prefix="/auth", tags=["authentication"])


def service(session: AsyncSession = Depends(get_session)) -> AuthService:
    return AuthService(session)


@router.post("/signup", status_code=status.HTTP_201_CREATED, summary="Public retailer registration")
async def signup(
    request: Request,
    payload: schemas.SignupRequest,
    svc: AuthService = Depends(service),
) -> dict:
    pair = await svc.signup(payload)
    return success(request, pair.model_dump())


@router.post("/login", summary="Authenticate and issue tokens")
async def login(
    request: Request,
    payload: schemas.LoginRequest,
    svc: AuthService = Depends(service),
) -> dict:
    pair = await svc.login(payload)
    return success(request, pair.model_dump())


@router.post("/refresh", summary="Rotate a refresh token")
async def refresh(
    request: Request,
    payload: schemas.RefreshRequest,
    svc: AuthService = Depends(service),
) -> dict:
    pair = await svc.refresh(payload.refresh_token)
    return success(request, pair.model_dump())


@router.post("/logout", summary="Revoke the refresh token family")
async def logout(
    request: Request,
    payload: schemas.LogoutRequest,
    svc: AuthService = Depends(service),
) -> dict:
    await svc.logout(payload.refresh_token)
    return success(request, {"logged_out": True})


@router.get("/me", summary="Current authenticated user")
async def me(
    request: Request,
    principal: CurrentPrincipal,
    svc: AuthService = Depends(service),
) -> dict:
    result = await svc.me(principal)
    return success(request, result.model_dump(mode="json"))


@router.post("/forgot-password", summary="Request a password reset token")
async def forgot_password(
    request: Request,
    payload: schemas.ForgotPasswordRequest,
    svc: AuthService = Depends(service),
) -> dict:
    result = await svc.forgot_password(payload.email)
    return success(request, result.model_dump())


@router.post("/reset-password", summary="Reset a password using a valid token")
async def reset_password(
    request: Request,
    payload: schemas.ResetPasswordRequest,
    svc: AuthService = Depends(service),
) -> dict:
    await svc.reset_password(payload)
    return success(request, {"password_reset": True})


@router.post(
    "/accept-invitation",
    status_code=status.HTTP_201_CREATED,
    summary="Accept a manager-issued invitation",
)
async def accept_invitation(
    request: Request,
    payload: schemas.AcceptInvitationRequest,
    svc: AuthService = Depends(service),
) -> dict:
    pair = await svc.accept_invitation(payload)
    return success(request, pair.model_dump())
