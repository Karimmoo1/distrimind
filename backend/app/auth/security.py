"""Password hashing, JWT access tokens and opaque refresh token primitives."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import BaseModel, Field

from app.auth.enums import RoleName
from app.core.config import get_settings
from app.core.errors import TokenExpiredError, TokenInvalidError

_password_hasher = PasswordHasher()


class AccessTokenClaims(BaseModel):
    subject: uuid.UUID = Field(alias="sub")
    role: RoleName
    token_id: str = Field(alias="jti")
    expires_at: int = Field(alias="exp")
    issued_at: int = Field(alias="iat")
    token_type: str = Field(alias="type")


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(stored_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    return _password_hasher.check_needs_rehash(stored_hash)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def tokens_match(raw_token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_token(raw_token), token_hash)


def create_access_token(
    user_id: uuid.UUID,
    role: RoleName,
    *,
    secret_key: str | None = None,
    algorithm: str | None = None,
    ttl_seconds: int | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role.value,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds or settings.access_token_ttl_seconds)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(
        payload,
        secret_key or settings.jwt_secret_key,
        algorithm=algorithm or settings.jwt_algorithm,
    )


def decode_access_token(
    token: str,
    *,
    secret_key: str | None = None,
    algorithm: str | None = None,
) -> AccessTokenClaims:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            secret_key or settings.jwt_secret_key,
            algorithms=[algorithm or settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat", "jti", "type", "role"]},
        )
        claims = AccessTokenClaims.model_validate(payload)
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Access token has expired") from exc
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise TokenInvalidError("Access token is invalid") from exc
    if claims.token_type != "access":
        raise TokenInvalidError("Token type is not an access token")
    return claims
