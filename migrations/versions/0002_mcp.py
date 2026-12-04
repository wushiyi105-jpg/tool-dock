"""MCP connections and call evidence

Revision ID: 0002_mcp
Revises: 0001_initial
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_mcp"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("connections") as batch:
        batch.add_column(sa.Column("meta", sa.JSON(), nullable=True))
    op.create_table(
        "mcp_calls",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("connection_id", sa.String(32), sa.ForeignKey("connections.id"), nullable=False),
        sa.Column("contract_id", sa.String(40), sa.ForeignKey("tool_contracts.id"), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("tool_name", sa.String(128), nullable=False),
        sa.Column("protocol_version", sa.String(40), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("arguments_json", sa.Text(), nullable=False),
        sa.Column("arguments_sha256", sa.String(64), nullable=False),
        sa.Column("result_state", sa.String(24), nullable=False),
        sa.Column("is_error", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("response_text", sa.Text(), nullable=False),
        sa.Column("validation", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_mcp_calls_connection_id", "mcp_calls", ["connection_id"])
    op.create_index("ix_mcp_calls_contract_id", "mcp_calls", ["contract_id"])
    op.create_index("ix_mcp_calls_revision_id", "mcp_calls", ["revision_id"])


def downgrade() -> None:
    op.drop_index("ix_mcp_calls_revision_id", table_name="mcp_calls")
    op.drop_index("ix_mcp_calls_contract_id", table_name="mcp_calls")
    op.drop_index("ix_mcp_calls_connection_id", table_name="mcp_calls")
    op.drop_table("mcp_calls")
    with op.batch_alter_table("connections") as batch:
        batch.drop_column("meta")
