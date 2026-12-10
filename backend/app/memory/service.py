"""Long-term memory operations. Every query is scoped to the logged-in user's id.

There is no role exception: managers cannot read or delete other users' facts.
Logs and error messages never include the fact text.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import Principal
from app.core.errors import ConflictError, ResourceNotFoundError, ValidationError
from app.core.logging import get_logger
from app.memory.models import MEMORY_CONTENT_MAX_CHARS, MemoryKind, UserMemory
from app.memory.sensitive import sensitive_category

logger = get_logger(__name__)

MAX_FACTS_PER_USER = 50
PROMPT_FACTS_LIMIT = 10

# "remember that ..." in any letter case, and "تذكر أن ..." / "تذكر ان ..."
# (with or without the hamza, optional shadda on the kaf), after leading spaces.
_REMEMBER_PATTERNS = (
    re.compile(r"^\s*remember\s+that\b[\s:,]*(?P<fact>.*)$", re.IGNORECASE | re.DOTALL),
    re.compile(r"^\s*تذكّ?ر\s+[أا]ن(?:\s+|[:،,]\s*)(?P<fact>.*)$", re.DOTALL),
)


def parse_remember_command(text: str) -> str | None:
    """Return the fact after "remember that" / "تذكر أن", or None if not a command.

    A message ending with a question mark ("remember that order?") is a question,
    not a command, so it is not treated as a fact to save.
    """
    for pattern in _REMEMBER_PATTERNS:
        match = pattern.match(text)
        if match is None:
            continue
        fact = " ".join(match.group("fact").split())
        if not fact or fact.endswith(("?", "؟")):
            return None
        return fact
    return None


def clean_fact(content: str) -> str:
    """Single-line, 1-300 characters, not sensitive. Errors never echo the content."""
    fact = " ".join(content.split())
    if not fact or len(fact) > MEMORY_CONTENT_MAX_CHARS:
        raise ValidationError(
            f"A fact must be between 1 and {MEMORY_CONTENT_MAX_CHARS} characters"
        )
    category = sensitive_category(fact)
    if category is not None:
        raise ValidationError(
            "This looks like sensitive information and was not saved",
            details={"reason": category},
        )
    return fact


class MemoryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_mine(self, principal: Principal) -> list[UserMemory]:
        rows = await self.session.scalars(
            select(UserMemory)
            .where(UserMemory.user_id == principal.user_id, UserMemory.is_active.is_(True))
            .order_by(UserMemory.created_at.desc(), UserMemory.id.desc())
        )
        return list(rows.all())

    async def save(
        self,
        principal: Principal,
        content: str,
        *,
        kind: MemoryKind = MemoryKind.CONTEXT,
        source_message_id: uuid.UUID | None = None,
        commit: bool = True,
    ) -> tuple[UserMemory, bool]:
        """Save a fact for this user. Returns (memory, created); duplicates are reused."""
        fact = clean_fact(content)
        existing = await self.session.scalar(
            select(UserMemory).where(
                UserMemory.user_id == principal.user_id,
                func.lower(UserMemory.content) == fact.lower(),
            )
        )
        if existing is not None:
            existing.is_active = True
            if commit:
                await self.session.commit()
            return existing, False

        count = int(
            await self.session.scalar(
                select(func.count())
                .select_from(UserMemory)
                .where(UserMemory.user_id == principal.user_id)
            )
            or 0
        )
        if count >= MAX_FACTS_PER_USER:
            raise ConflictError(
                f"You already have {MAX_FACTS_PER_USER} saved facts; delete one first"
            )
        memory = UserMemory(
            user_id=principal.user_id,
            content=fact,
            kind=MemoryKind(kind).value,
            source_message_id=source_message_id,
            is_active=True,
        )
        self.session.add(memory)
        await self.session.flush()
        if commit:
            await self.session.commit()
        logger.info(
            "memory saved",
            extra={"user_id": str(principal.user_id), "memory_id": str(memory.id)},
        )
        return memory, True

    async def delete_mine(self, principal: Principal, memory_id: uuid.UUID) -> None:
        # Another user's id gives the same "not found" as a missing id.
        memory = await self.session.scalar(
            select(UserMemory).where(
                UserMemory.id == memory_id, UserMemory.user_id == principal.user_id
            )
        )
        if memory is None:
            raise ResourceNotFoundError("Memory not found")
        await self.session.delete(memory)
        await self.session.commit()
        logger.info(
            "memory deleted",
            extra={"user_id": str(principal.user_id), "memory_id": str(memory_id)},
        )

    async def forget_all(self, principal: Principal) -> int:
        result = await self.session.execute(
            delete(UserMemory).where(UserMemory.user_id == principal.user_id)
        )
        await self.session.commit()
        deleted = int(result.rowcount or 0)
        logger.info(
            "memory forgotten", extra={"user_id": str(principal.user_id), "count": deleted}
        )
        return deleted

    async def recent_for_prompt(
        self, principal: Principal, *, limit: int = PROMPT_FACTS_LIMIT
    ) -> list[str]:
        """Newest active facts of this user only, for the Retailer Agent prompt."""
        rows = await self.session.scalars(
            select(UserMemory.content)
            .where(UserMemory.user_id == principal.user_id, UserMemory.is_active.is_(True))
            .order_by(UserMemory.created_at.desc(), UserMemory.id.desc())
            .limit(max(0, min(limit, PROMPT_FACTS_LIMIT)))
        )
        return list(rows.all())
