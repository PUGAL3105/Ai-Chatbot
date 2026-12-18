"""Add Road Rescue domain tables, system prompt config, and agent execution records.

Revision ID: 0002_agentic_road_rescue
Revises: 0001_initial_schema
Create Date: 2026-12-16 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_agentic_road_rescue"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_t = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

    op.create_table(
        "vehicles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("make", sa.String(80), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("license_plate", sa.String(32), nullable=False),
        sa.Column("color", sa.String(40), nullable=True),
        sa.Column("fuel_type", sa.String(32), nullable=True),
        sa.Column("default_location", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_vehicles_user_id", "vehicles", ["user_id"])

    op.create_table(
        "service_providers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("phone", sa.String(32), nullable=False),
        sa.Column("vehicle_number", sa.String(32), nullable=False),
        sa.Column("specialty_services", json_t, nullable=False),
        sa.Column("city_area", sa.String(120), nullable=False),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("rating", sa.Float(), nullable=False, server_default="4.8"),
        sa.Column("eta_minutes", sa.Integer(), nullable=False, server_default="18"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_service_providers_city_area", "service_providers", ["city_area"])

    op.create_table(
        "roadside_bookings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("booking_code", sa.String(32), nullable=False, unique=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vehicle_id", sa.Uuid(), sa.ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider_id", sa.Uuid(), sa.ForeignKey("service_providers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("service_type", sa.String(80), nullable=False),
        sa.Column("location_text", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("eta_minutes", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_roadside_bookings_booking_code", "roadside_bookings", ["booking_code"])
    op.create_index("ix_roadside_bookings_user_id", "roadside_bookings", ["user_id"])
    op.create_index("ix_roadside_bookings_user_created", "roadside_bookings", ["user_id", "created_at"])

    op.create_table(
        "payment_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("booking_id", sa.Uuid(), sa.ForeignKey("roadside_bookings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("method_last4", sa.String(4), nullable=False, server_default="4242"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_payment_records_booking_id", "payment_records", ["booking_id"])
    op.create_index("ix_payment_records_user_id", "payment_records", ["user_id"])

    op.create_table(
        "system_prompt_configs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("identity", sa.Text(), nullable=False),
        sa.Column("personality", sa.Text(), nullable=False),
        sa.Column("capabilities", json_t, nullable=False),
        sa.Column("execution_policy", sa.Text(), nullable=False),
        sa.Column("security_policy", sa.Text(), nullable=False),
        sa.Column("response_format", sa.Text(), nullable=False),
        sa.Column("max_iterations", sa.Integer(), nullable=False, server_default="6"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("updated_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_system_prompt_configs_is_active", "system_prompt_configs", ["is_active"])

    op.create_table(
        "agent_execution_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("command_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="started"),
        sa.Column("steps", json_t, nullable=False),
        sa.Column("tool_calls_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_execution_records_user_id", "agent_execution_records", ["user_id"])
    op.create_index("ix_agent_execution_records_session_id", "agent_execution_records", ["session_id"])
    op.create_index("ix_agent_executions_user_created", "agent_execution_records", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_table("agent_execution_records")
    op.drop_table("system_prompt_configs")
    op.drop_table("payment_records")
    op.drop_table("roadside_bookings")
    op.drop_table("service_providers")
    op.drop_table("vehicles")
