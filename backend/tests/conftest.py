"""Shared test fixtures: SQLite unit-of-work and HTTP client without external services."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator

import pytest_asyncio

# Tests exercise orchestration inline; no Redis broker is required.
os.environ.setdefault("CELERY_TASK_ALWAYS_EAGER", "true")

from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.auth import models as auth_models  # noqa: F401 - register tables
from app.auth.enums import RoleName
from app.auth.models import Role, User
from app.auth.security import hash_password
from app.approvals import models as approval_models  # noqa: F401
from app.business import models as business_models  # noqa: F401
from app.chat import models as chat_models  # noqa: F401
from app.memory import models as memory_models  # noqa: F401
from app.db.base import Base
from app.db.session import get_session
from app.main import app

TEST_PASSWORD = "DemoPassw0rd!2024"


@pytest_asyncio.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        yield db
    await engine.dispose()


@pytest_asyncio.fixture
async def client(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[get_session] = lambda: session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def seeded(session: AsyncSession) -> dict[RoleName, Role]:
    roles: dict[RoleName, Role] = {}
    for name in RoleName:
        role = Role(name=name, description=f"{name.value} role")
        session.add(role)
        roles[name] = role
    await session.flush()
    return roles


async def make_user(
    session: AsyncSession,
    roles: dict[RoleName, Role],
    role: RoleName,
    email: str,
    password: str = TEST_PASSWORD,
) -> User:
    user = User(
        email=email,
        hashed_password=hash_password(password),
        full_name="Test User",
        role_id=roles[role].id,
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.flush()
    return user


async def auth_headers(
    client: AsyncClient, email: str, password: str = TEST_PASSWORD
) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def new_id() -> uuid.UUID:
    return uuid.uuid4()
