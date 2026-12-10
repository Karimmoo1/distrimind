"""Create LangGraph checkpoint tables with the official saver schema.

Revision ID: c4f9a1b2d3e7
Revises: 27e12f5a54d0
"""

from __future__ import annotations

import logging

import sqlalchemy as sa
from alembic import op
from langgraph.checkpoint.postgres import PostgresSaver

from app.core.config import get_settings

revision: str = "c4f9a1b2d3e7"
down_revision: str | None = "27e12f5a54d0"
branch_labels: str | None = None
depends_on: str | None = None

logger = logging.getLogger("alembic.runtime.migration")

CHECKPOINT_TABLES = (
    "checkpoint_writes",
    "checkpoint_blobs",
    "checkpoints",
    "checkpoint_migrations",
)


def upgrade() -> None:
    # The saver is PostgreSQL-only. SQLite is supported for application tests;
    # checkpoint persistence is intentionally skipped there instead of faked.
    if op.get_bind().dialect.name != "postgresql":
        logger.info("Skipping LangGraph checkpoint setup on non-PostgreSQL dialect")
        return
    with PostgresSaver.from_conn_string(get_settings().checkpoint_database_url) as saver:
        saver.setup()


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    bind = op.get_bind()
    for table in CHECKPOINT_TABLES:
        if sa.inspect(bind).has_table(table):
            op.drop_table(table)
