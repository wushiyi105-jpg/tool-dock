"""BYOK model settings, confirmed review tasks and evidence

Revision ID: 0003_ai
Revises: 0002_mcp
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_ai"
down_revision = "0002_mcp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_configs",
        sa.Column("id", sa.String(20), primary_key=True),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("model", sa.String(160), nullable=False),
        sa.Column("encrypted_key", sa.Text(), nullable=False),
        sa.Column("key_hint", sa.String(40), nullable=False),
        sa.Column("verified_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )
    op.create_table(
        "ai_confirmations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
        sa.Column("task_id", sa.String(40), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_ai_confirmations_revision_id", "ai_confirmations", ["revision_id"])
    op.create_table(
        "ai_tasks",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("step", sa.String(80), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("model_attempts", sa.Integer(), nullable=False),
        sa.Column("model_successes", sa.Integer(), nullable=False),
        sa.Column("deadline_at", sa.Float(), nullable=False),
        sa.Column("lease_owner", sa.String(64), nullable=False),
        sa.Column("lease_until", sa.Float(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("result_id", sa.String(40), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_ai_tasks_revision_id", "ai_tasks", ["revision_id"])
    op.create_table(
        "ai_results",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("task_id", sa.String(40), sa.ForeignKey("ai_tasks.id"), nullable=False, unique=True),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("config_summary", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_ai_results_revision_id", "ai_results", ["revision_id"])
    op.create_table(
        "ai_model_calls",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("task_id", sa.String(40), sa.ForeignKey("ai_tasks.id"), nullable=False),
        sa.Column("capability", sa.String(24), nullable=False),
        sa.Column("request_json", sa.Text(), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_ai_model_calls_task_id", "ai_model_calls", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_model_calls_task_id", table_name="ai_model_calls")
    op.drop_table("ai_model_calls")
    op.drop_index("ix_ai_results_revision_id", table_name="ai_results")
    op.drop_table("ai_results")
    op.drop_index("ix_ai_tasks_revision_id", table_name="ai_tasks")
    op.drop_table("ai_tasks")
    op.drop_index("ix_ai_confirmations_revision_id", table_name="ai_confirmations")
    op.drop_table("ai_confirmations")
    op.drop_table("ai_configs")
