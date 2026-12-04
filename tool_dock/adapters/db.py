"""SQLite persistence for versioned contracts and request evidence."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class ConnectionRow(Base):
    __tablename__ = "connections"

    id = Column(String(32), primary_key=True)
    name = Column(String(160), nullable=False)
    kind = Column(String(24), nullable=False, default="openapi")
    base_url = Column(String(2048), nullable=False)
    source_hint = Column(String(255), nullable=False, default="")
    meta = Column(JSON, nullable=True)
    created_at = Column(String(40), nullable=False, default=now_iso)


class SpecRevisionRow(Base):
    __tablename__ = "spec_revisions"
    __table_args__ = (
        UniqueConstraint("connection_id", "version", name="uq_revision_connection_version"),
        UniqueConstraint("connection_id", "source_sha256", name="uq_revision_connection_hash"),
    )

    id = Column(String(32), primary_key=True)
    connection_id = Column(String(32), ForeignKey("connections.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    title = Column(String(240), nullable=False)
    source_sha256 = Column(String(64), nullable=False)
    source_text = Column(Text, nullable=False)
    source_format = Column(String(12), nullable=False, default="json")
    tool_count = Column(Integer, nullable=False, default=0)
    issue_count = Column(Integer, nullable=False, default=0)
    blocking_count = Column(Integer, nullable=False, default=0)
    issues = Column(JSON, nullable=False, default=list)
    created_at = Column(String(40), nullable=False, default=now_iso)


class ToolContractRow(Base):
    __tablename__ = "tool_contracts"
    __table_args__ = (UniqueConstraint("revision_id", "name", name="uq_contract_revision_name"),)

    id = Column(String(40), primary_key=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=False, default="")
    method = Column(String(12), nullable=False)
    path = Column(String(2048), nullable=False)
    source_pointer = Column(String(4096), nullable=False)
    input_schema = Column(JSON, nullable=False)
    response_schema = Column(JSON, nullable=True)
    response_status = Column(String(12), nullable=False, default="")
    security = Column(JSON, nullable=False, default=list)
    schema_sha256 = Column(String(64), nullable=False)
    side_effect = Column(String(20), nullable=False, default="unknown")
    side_effect_source = Column(String(40), nullable=False, default="unclassified")
    created_at = Column(String(40), nullable=False, default=now_iso)


class RequestDraftRow(Base):
    __tablename__ = "request_drafts"

    id = Column(String(32), primary_key=True)
    contract_id = Column(String(40), ForeignKey("tool_contracts.id"), nullable=False, index=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    values = Column(JSON, nullable=False, default=dict)
    status = Column(String(24), nullable=False, default="draft")
    revision_no = Column(Integer, nullable=False, default=1)
    created_at = Column(String(40), nullable=False, default=now_iso)
    updated_at = Column(String(40), nullable=False, default=now_iso)


class TestRunRow(Base):
    __tablename__ = "test_runs"

    id = Column(String(32), primary_key=True)
    draft_id = Column(String(32), ForeignKey("request_drafts.id"), nullable=False, index=True)
    contract_id = Column(String(40), ForeignKey("tool_contracts.id"), nullable=False, index=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    method = Column(String(12), nullable=False)
    url = Column(Text, nullable=False)
    request_headers = Column(JSON, nullable=False, default=dict)
    request_body = Column(Text, nullable=False, default="")
    status_code = Column(Integer, nullable=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    response_headers = Column(JSON, nullable=False, default=dict)
    response_body = Column(Text, nullable=False, default="")
    validation = Column(JSON, nullable=False, default=dict)
    error = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default=now_iso)


class McpCallRow(Base):
    __tablename__ = "mcp_calls"

    id = Column(String(32), primary_key=True)
    connection_id = Column(String(32), ForeignKey("connections.id"), nullable=False, index=True)
    contract_id = Column(String(40), ForeignKey("tool_contracts.id"), nullable=False, index=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    tool_name = Column(String(128), nullable=False)
    protocol_version = Column(String(40), nullable=False, default="")
    endpoint = Column(Text, nullable=False)
    arguments_json = Column(Text, nullable=False, default="{}")
    arguments_sha256 = Column(String(64), nullable=False)
    result_state = Column(String(24), nullable=False, default="not_run")
    is_error = Column(Integer, nullable=False, default=0)
    duration_ms = Column(Integer, nullable=False, default=0)
    result_json = Column(JSON, nullable=True)
    response_text = Column(Text, nullable=False, default="")
    validation = Column(JSON, nullable=False, default=dict)
    error = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default=now_iso)


class AiConfigRow(Base):
    __tablename__ = "ai_configs"

    id = Column(String(20), primary_key=True, default="local")
    base_url = Column(Text, nullable=False, default="")
    model = Column(String(160), nullable=False, default="")
    encrypted_key = Column(Text, nullable=False, default="")
    key_hint = Column(String(40), nullable=False, default="")
    verified_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default=now_iso)


class AiConfirmationRow(Base):
    __tablename__ = "ai_confirmations"

    id = Column(String(32), primary_key=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    goal = Column(Text, nullable=False)
    scope = Column(JSON, nullable=False, default=list)
    config_fingerprint = Column(String(64), nullable=False)
    expires_at = Column(Float, nullable=False)
    used = Column(Boolean, nullable=False, default=False)
    task_id = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default=now_iso)


class AiTaskRow(Base):
    __tablename__ = "ai_tasks"

    id = Column(String(40), primary_key=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    goal = Column(Text, nullable=False)
    scope = Column(JSON, nullable=False, default=list)
    status = Column(String(24), nullable=False, default="queued")
    step = Column(String(80), nullable=False, default="queued")
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=3)
    config_fingerprint = Column(String(64), nullable=False, default="")
    model_attempts = Column(Integer, nullable=False, default=0)
    model_successes = Column(Integer, nullable=False, default=0)
    deadline_at = Column(Float, nullable=False, default=0.0)
    lease_owner = Column(String(64), nullable=False, default="")
    lease_until = Column(Float, nullable=False, default=0.0)
    cancel_requested = Column(Boolean, nullable=False, default=False)
    checkpoint = Column(JSON, nullable=False, default=dict)
    result_id = Column(String(40), nullable=False, default="")
    error = Column(Text, nullable=False, default="")
    created_at = Column(String(40), nullable=False, default=now_iso)
    updated_at = Column(String(40), nullable=False, default=now_iso)


class AiResultRow(Base):
    __tablename__ = "ai_results"

    id = Column(String(40), primary_key=True)
    task_id = Column(String(40), ForeignKey("ai_tasks.id"), nullable=False, unique=True)
    revision_id = Column(String(32), ForeignKey("spec_revisions.id"), nullable=False, index=True)
    config_summary = Column(JSON, nullable=False, default=dict)
    result = Column(JSON, nullable=False, default=dict)
    created_at = Column(String(40), nullable=False, default=now_iso)


class AiModelCallRow(Base):
    __tablename__ = "ai_model_calls"

    id = Column(String(40), primary_key=True)
    task_id = Column(String(40), ForeignKey("ai_tasks.id"), nullable=False, index=True)
    capability = Column(String(24), nullable=False)
    request_json = Column(Text, nullable=False, default="{}")
    response_json = Column(Text, nullable=False, default="{}")
    error = Column(Text, nullable=False, default="")
    success = Column(Boolean, nullable=False, default=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    created_at = Column(String(40), nullable=False, default=now_iso)


def make_engine(db_path: str | Path) -> Engine:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    url = URL.create("sqlite", database=str(path))
    return create_engine(url, connect_args={"check_same_thread": False}, future=True)


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def create_all(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value
