"""Add chat_memory_settings table for configurable Redis & PostgreSQL history settings.

Revision ID: 0003_chat_memory_settings
Revises: 0002_agentic_road_rescue
Create Date: 2026-12-18 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_chat_memory_settings"
down_revision: Union[str, None] = "0002_agentic_road_rescue"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_memory_settings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("redis_memory_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("redis_inactivity_timeout_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("max_cached_messages", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("summary_ttl_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("task_state_ttl_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("pending_action_ttl_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("pg_permanent_history_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("pg_auto_persistence_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("pg_restoration_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("pg_retention_days", sa.Integer(), nullable=True),
        sa.Column("restore_previous_conversation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("show_previous_conversations", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("max_conversations_displayed", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("allow_new_conversation", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "updated_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("chat_memory_settings")
