"""The user_memories table: short facts owned by exactly one user."""

from __future__ import annotations

import uuid
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, UniqueConstraint, Uuid, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

MEMORY_CONTENT_MAX_CHARS = 300


class MemoryKind(StrEnum):
    PREFERENCE = "preference"
    PROFILE = "profile"
    CONTEXT = "context"


class UserMemory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_memories"
    __table_args__ = (
        # No duplicate facts for the same user (case variants are blocked in the service).
        UniqueConstraint("user_id", "content"),
        CheckConstraint("kind IN ('preference', 'profile', 'context')", name="kind"),
        CheckConstraint("length(content) >= 1", name="content_not_empty"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    content: Mapped[str] = mapped_column(String(MEMORY_CONTENT_MAX_CHARS), nullable=False)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MemoryKind.CONTEXT.value
    )
    # SET NULL: deleting a conversation (and its messages) keeps the fact.
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
