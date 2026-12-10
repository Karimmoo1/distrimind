"""add user_memories table for long-term memory

Revision ID: 5b8e2d7a9c41
Revises: c4f9a1b2d3e7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "5b8e2d7a9c41"
down_revision: str | None = "c4f9a1b2d3e7"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "user_memories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("source_message_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('preference', 'profile', 'context')",
            name=op.f("ck_user_memories_kind"),
        ),
        sa.CheckConstraint("length(content) >= 1", name=op.f("ck_user_memories_content_not_empty")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name=op.f("fk_user_memories_user_id_users"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_message_id"], ["messages.id"],
            name=op.f("fk_user_memories_source_message_id_messages"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_memories")),
        sa.UniqueConstraint("user_id", "content", name=op.f("uq_user_memories_user_id")),
    )
    op.create_index(op.f("ix_user_memories_user_id"), "user_memories", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_user_memories_user_id"), table_name="user_memories")
    op.drop_table("user_memories")
