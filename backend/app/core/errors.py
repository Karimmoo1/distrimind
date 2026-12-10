"""Domain errors and centralized FastAPI exception handling."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core.logging import logger

ERROR_STATUS = {
    "AUTHENTICATION_FAILED": status.HTTP_401_UNAUTHORIZED,
    "TOKEN_EXPIRED": status.HTTP_401_UNAUTHORIZED,
    "TOKEN_INVALID": status.HTTP_401_UNAUTHORIZED,
    "PERMISSION_DENIED": status.HTTP_403_FORBIDDEN,
    "RESOURCE_NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "CONFLICT": status.HTTP_409_CONFLICT,
    "VALIDATION_ERROR": 422,
    "RATE_LIMITED": status.HTTP_429_TOO_MANY_REQUESTS,
    "AGENT_ERROR": status.HTTP_502_BAD_GATEWAY,
    "DEPENDENCY_UNAVAILABLE": status.HTTP_503_SERVICE_UNAVAILABLE,
    "APPROVAL_REQUIRED": status.HTTP_409_CONFLICT,
    "INTERNAL_ERROR": status.HTTP_500_INTERNAL_SERVER_ERROR,
}


class AppError(Exception):
    """Base application error with a stable machine-readable code."""

    code = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.details = details or {}
        self.status_code = status_code or ERROR_STATUS.get(
            self.code, status.HTTP_500_INTERNAL_SERVER_ERROR
        )


class AuthenticationError(AppError):
    code = "AUTHENTICATION_FAILED"


class TokenExpiredError(AppError):
    code = "TOKEN_EXPIRED"


class TokenInvalidError(AppError):
    code = "TOKEN_INVALID"


class PermissionDeniedError(AppError):
    code = "PERMISSION_DENIED"


class ResourceNotFoundError(AppError):
    code = "RESOURCE_NOT_FOUND"


class ConflictError(AppError):
    code = "CONFLICT"


class ValidationError(AppError):
    code = "VALIDATION_ERROR"


class AgentError(AppError):
    code = "AGENT_ERROR"


class DependencyUnavailableError(AppError):
    code = "DEPENDENCY_UNAVAILABLE"


class ApprovalRequiredError(AppError):
    code = "APPROVAL_REQUIRED"


def error_response(
    request: Request, code: str, message: str, details: dict[str, Any], status_code: int
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details,
                "request_id": getattr(request.state, "request_id", "-"),
            }
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "application error",
            extra={"code": exc.code, "path": request.url.path, "detail": exc.message},
        )
        return error_response(
            request, exc.code, exc.message, exc.details, exc.status_code
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(
            request,
            "VALIDATION_ERROR",
            "Request validation failed",
            {"errors": _serialize_validation_errors(exc.errors())},
            422,
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity(request: Request, exc: IntegrityError) -> JSONResponse:
        logger.warning("database integrity error", extra={"path": request.url.path})
        return error_response(
            request,
            "CONFLICT",
            "The request conflicts with existing data",
            {},
            status.HTTP_409_CONFLICT,
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_database(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.exception("database error", extra={"path": request.url.path})
        return error_response(
            request,
            "DEPENDENCY_UNAVAILABLE",
            "Database is temporarily unavailable",
            {},
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled exception", extra={"path": request.url.path, "type": type(exc).__name__}
        )
        return error_response(
            request,
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            {},
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


def _serialize_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for error in errors:
        serialized.append(
            {
                "location": list(error.get("loc", [])),
                "message": str(error.get("msg", "")),
                "type": str(error.get("type", "")),
            }
        )
    return serialized
