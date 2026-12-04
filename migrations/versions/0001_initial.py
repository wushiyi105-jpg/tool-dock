"""initial versioned catalog and request evidence

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connections",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("base_url", sa.String(2048), nullable=False),
        sa.Column("source_hint", sa.String(255), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_table(
        "spec_revisions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("connection_id", sa.String(32), sa.ForeignKey("connections.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_format", sa.String(12), nullable=False),
        sa.Column("tool_count", sa.Integer(), nullable=False),
        sa.Column("issue_count", sa.Integer(), nullable=False),
        sa.Column("blocking_count", sa.Integer(), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("connection_id", "version", name="uq_revision_connection_version"),
        sa.UniqueConstraint("connection_id", "source_sha256", name="uq_revision_connection_hash"),
    )
    op.create_index("ix_spec_revisions_connection_id", "spec_revisions", ["connection_id"])
    op.create_table(
        "tool_contracts",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("method", sa.String(12), nullable=False),
        sa.Column("path", sa.String(2048), nullable=False),
        sa.Column("source_pointer", sa.String(4096), nullable=False),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("response_schema", sa.JSON(), nullable=True),
        sa.Column("response_status", sa.String(12), nullable=False),
        sa.Column("security", sa.JSON(), nullable=False),
        sa.Column("schema_sha256", sa.String(64), nullable=False),
        sa.Column("side_effect", sa.String(20), nullable=False),
        sa.Column("side_effect_source", sa.String(40), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("revision_id", "name", name="uq_contract_revision_name"),
    )
    op.create_index("ix_tool_contracts_revision_id", "tool_contracts", ["revision_id"])
    op.create_table(
        "request_drafts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("contract_id", sa.String(40), sa.ForeignKey("tool_contracts.id"), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_request_drafts_contract_id", "request_drafts", ["contract_id"])
    op.create_index("ix_request_drafts_revision_id", "request_drafts", ["revision_id"])
    op.create_table(
        "test_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("draft_id", sa.String(32), sa.ForeignKey("request_drafts.id"), nullable=False),
        sa.Column("contract_id", sa.String(40), sa.ForeignKey("tool_contracts.id"), nullable=False),
        sa.Column("revision_id", sa.String(32), sa.ForeignKey("spec_revisions.id"), nullable=False),
        sa.Column("method", sa.String(12), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("request_headers", sa.JSON(), nullable=False),
        sa.Column("request_body", sa.Text(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("response_headers", sa.JSON(), nullable=False),
        sa.Column("response_body", sa.Text(), nullable=False),
        sa.Column("validation", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_test_runs_draft_id", "test_runs", ["draft_id"])
    op.create_index("ix_test_runs_contract_id", "test_runs", ["contract_id"])
    op.create_index("ix_test_runs_revision_id", "test_runs", ["revision_id"])


def downgrade() -> None:
    op.drop_table("test_runs")
    op.drop_table("request_drafts")
    op.drop_table("tool_contracts")
    op.drop_table("spec_revisions")
    op.drop_table("connections")
