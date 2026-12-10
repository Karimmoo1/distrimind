"""Identity and synthetic-data seeding for development and demos.

Development-only credentials (override in the environment):
  manager@distrimin.local    / DemoManager!2024
  salesrep1@distrimin.local  / DemoRep!2024
  retailer01@distrimin.local / DemoRetailer!2024

These accounts are never created when ENVIRONMENT is production. No production
credentials are stored in this repository.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.auth.enums import RoleName
from app.auth.models import Role, User
from app.auth.repository import AuthRepository
from app.auth.security import hash_password
from app.core.config import get_settings
from app.core.logging import logger
from app.db.base import Base
from scripts.generate_synthetic_data import (
    GenerationOptions,
    SyntheticDataGenerator,
)

DEFAULT_MANAGER_PASSWORD = "DemoManager!2024"
DEFAULT_REP_PASSWORD = "DemoRep!2024"
DEFAULT_RETAILER_PASSWORD = "DemoRetailer!2024"


@dataclass(frozen=True)
class DemoUsers:
    manager_id: uuid.UUID
    representative_user_ids: list[uuid.UUID]
    retailer_user_ids: list[uuid.UUID]


@dataclass(frozen=True)
class DemoPasswords:
    manager: str
    representative: str
    retailer: str

    @classmethod
    def from_environment(cls) -> "DemoPasswords":
        return cls(
            manager=os.getenv("DEMO_MANAGER_PASSWORD", DEFAULT_MANAGER_PASSWORD),
            representative=os.getenv("DEMO_REP_PASSWORD", DEFAULT_REP_PASSWORD),
            retailer=os.getenv("DEMO_RETAILER_PASSWORD", DEFAULT_RETAILER_PASSWORD),
        )


async def seed_roles(session: AsyncSession) -> dict[RoleName, Role]:
    """Create any missing roles and return the complete role map."""
    descriptions = {
        RoleName.MANAGER: "Full business access and approval authority",
        RoleName.SALES_REP: "Access to assigned retailers only",
        RoleName.RETAILER: "Access to own profile, orders and product catalogue",
    }
    repo = AuthRepository(session)
    roles: dict[RoleName, Role] = {}
    for name, description in descriptions.items():
        role = await repo.role_by_name(name)
        if role is None:
            role = Role(name=name, description=description)
            session.add(role)
            await session.flush()
        roles[name] = role
    return roles


async def seed_demo_users(
    session: AsyncSession,
    roles: dict[RoleName, Role],
    passwords: DemoPasswords,
    *,
    retailer_count: int = 12,
    representative_count: int = 4,
) -> DemoUsers:
    """Create (or reuse) one manager, several reps and several retailer users."""
    repo = AuthRepository(session)

    async def ensure_user(email: str, full_name: str, role: Role, password: str) -> uuid.UUID:
        existing = await repo.user_by_email(email)
        if existing is not None:
            return existing.id
        user = User(
            email=email,
            hashed_password=hash_password(password),
            full_name=full_name,
            role_id=role.id,
            is_active=True,
            is_verified=True,
        )
        return (await repo.add_user(user)).id

    manager_id = await ensure_user(
        "manager@distrimin.local", "Demo Manager", roles[RoleName.MANAGER], passwords.manager
    )
    representative_ids = [
        await ensure_user(
            f"salesrep{index + 1:02d}@distrimin.local",
            f"Demo Sales Rep {index + 1:02d}",
            roles[RoleName.SALES_REP],
            passwords.representative,
        )
        for index in range(representative_count)
    ]
    retailer_ids = [
        await ensure_user(
            f"retailer{index + 1:02d}@distrimin.local",
            f"Demo Retailer {index + 1:02d}",
            roles[RoleName.RETAILER],
            passwords.retailer,
        )
        for index in range(retailer_count)
    ]
    return DemoUsers(
        manager_id=manager_id,
        representative_user_ids=representative_ids,
        retailer_user_ids=retailer_ids,
    )


async def seed_demo(
    session: AsyncSession,
    *,
    options: GenerationOptions | None = None,
    passwords: DemoPasswords | None = None,
    minimal: bool = False,
) -> dict[str, object]:
    """Seed roles, demo users and (unless minimal) the full synthetic dataset."""
    settings = get_settings()
    if settings.is_production:
        raise RuntimeError("Demo seeding is disabled in production environments")
    options = options or GenerationOptions.from_settings(settings)
    roles = await seed_roles(session)
    users = await seed_demo_users(
        session,
        roles,
        passwords or DemoPasswords.from_environment(),
        retailer_count=options.retailer_count,
        representative_count=options.representative_count,
    )
    result: dict[str, object] = {
        "roles": sorted(role.value for role in roles),
        "users": 1 + len(users.representative_user_ids) + len(users.retailer_user_ids),
    }
    if not minimal:
        # Representative and retailer business profiles are created by the generator.
        summary = await SyntheticDataGenerator(session, options).generate(
            retailer_user_ids=users.retailer_user_ids,
            representative_user_ids=users.representative_user_ids,
            manager_user_id=users.manager_id,
        )
        result["dataset"] = summary.as_dict()
    return result


async def reset_demo_tables(engine) -> None:
    """Drop and recreate application tables; development only."""
    if get_settings().is_production:
        raise RuntimeError("Reset is disabled in production environments")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    logger.warning("development demo tables reset")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the DistriMin development database")
    parser.add_argument(
        "--mode",
        choices=("demo", "minimal", "reset"),
        default="demo",
        help="demo: full dataset; minimal: roles + users; reset: recreate tables then demo",
    )
    parser.add_argument(
        "--create-tables",
        action="store_true",
        help="Create missing tables in development (Alembic remains canonical in production)",
    )
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="Skip seeding when users already exist (safe for repeatable container starts)",
    )
    args = parser.parse_args()

    settings = get_settings()
    if settings.is_production and args.create_tables:
        raise RuntimeError("--create-tables is not allowed in production; run alembic upgrade head")
    engine = create_async_engine(settings.database_url, future=True)
    try:
        if args.mode == "reset":
            if not settings.is_production:
                await reset_demo_tables(engine)
            else:
                raise RuntimeError("Reset is disabled in production environments")
        elif args.create_tables:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

        factory = async_sessionmaker(engine, expire_on_commit=False)
        if args.if_empty:
            async with factory() as check_session:
                existing_users = await check_session.scalar(select(func.count(User.id)))
            if existing_users:
                print(
                    json.dumps(
                        {"seeded": False, "reason": "database already contains users"},
                        indent=2,
                    )
                )
                return
        async with factory() as session:
            result = await seed_demo(session, minimal=args.mode == "minimal")
            await session.commit()
        print(json.dumps(result, indent=2, default=str))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
