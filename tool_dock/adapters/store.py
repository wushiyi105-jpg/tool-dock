"""Repository adapter over SQLite; application code receives plain dictionaries."""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from tool_dock.adapters.db import (
    ConnectionRow,
    McpCallRow,
    RequestDraftRow,
    SpecRevisionRow,
    TestRunRow,
    ToolContractRow,
    now_iso,
)


def _id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(8)}"


def _row(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    return {column.name: getattr(value, column.name) for column in value.__table__.columns}


class SqlStore:
    def __init__(self, sessions: sessionmaker) -> None:
        self.sessions = sessions

    def _session(self) -> Session:
        return self.sessions()

    def create_connection(self, name: str, base_url: str, source_hint: str = "",
                          kind: str = "openapi", meta: dict[str, Any] | None = None) -> dict[str, Any]:
        row = ConnectionRow(id=_id("con_"), name=name, kind=kind, base_url=base_url,
                            source_hint=source_hint, meta=meta or {}, created_at=now_iso())
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def update_connection_meta(self, connection_id: str, meta: dict[str, Any]) -> dict[str, Any]:
        with self._session() as session, session.begin():
            row = session.get(ConnectionRow, connection_id)
            if row is None:
                raise KeyError(connection_id)
            row.meta = meta
            result = _row(row) or {}
        return result

    def get_connection(self, connection_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            return _row(session.get(ConnectionRow, connection_id))

    def list_connections(self) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(select(ConnectionRow).order_by(ConnectionRow.created_at.desc())).scalars().all()
            result = []
            for row in rows:
                latest = session.execute(
                    select(SpecRevisionRow).where(SpecRevisionRow.connection_id == row.id)
                    .order_by(SpecRevisionRow.version.desc()).limit(1)
                ).scalar_one_or_none()
                count = session.execute(
                    select(func.count()).select_from(SpecRevisionRow)
                    .where(SpecRevisionRow.connection_id == row.id)
                ).scalar_one()
                item = _row(row) or {}
                item["latest_version"] = latest.version if latest else 0
                item["latest_revision_id"] = latest.id if latest else ""
                item["revision_count"] = count
                result.append(item)
            return result

    def find_revision_by_hash(self, connection_id: str, source_sha256: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.execute(
                select(SpecRevisionRow).where(
                    SpecRevisionRow.connection_id == connection_id,
                    SpecRevisionRow.source_sha256 == source_sha256,
                )
            ).scalar_one_or_none()
            return _row(row)

    def add_revision(
        self,
        connection_id: str,
        title: str,
        source_sha256: str,
        source_text: str,
        source_format: str,
        issues: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._session() as session, session.begin():
            latest = session.execute(
                select(func.max(SpecRevisionRow.version)).where(SpecRevisionRow.connection_id == connection_id)
            ).scalar_one()
            revision = SpecRevisionRow(
                id=_id("rev_"),
                connection_id=connection_id,
                version=(latest or 0) + 1,
                title=title,
                source_sha256=source_sha256,
                source_text=source_text,
                source_format=source_format,
                tool_count=len(tools),
                issue_count=len(issues),
                blocking_count=sum(1 for issue in issues if issue.get("severity") == "blocking"),
                issues=issues,
                created_at=now_iso(),
            )
            session.add(revision)
            session.flush()
            for tool in tools:
                session.add(ToolContractRow(
                    id=_id("ctr_"),
                    revision_id=revision.id,
                    name=tool["name"],
                    description=tool["description"],
                    method=tool["method"],
                    path=tool["path"],
                    source_pointer=tool["source_pointer"],
                    input_schema=tool["input_schema"],
                    response_schema=tool.get("response_schema"),
                    response_status=tool.get("response_status", ""),
                    security=tool.get("security", []),
                    schema_sha256=tool["schema_sha256"],
                    side_effect=tool["side_effect"],
                    side_effect_source=tool["side_effect_source"],
                    created_at=now_iso(),
                ))
            result = _row(revision) or {}
        return result

    def get_revision(self, revision_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            return _row(session.get(SpecRevisionRow, revision_id))

    def list_revisions(self, connection_id: str) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(SpecRevisionRow).where(SpecRevisionRow.connection_id == connection_id)
                .order_by(SpecRevisionRow.version.desc())
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def get_contract(self, contract_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.get(ToolContractRow, contract_id)
            item = _row(row)
            if item is None:
                return None
            revision = session.get(SpecRevisionRow, item["revision_id"])
            item["revision"] = _row(revision)
            if revision:
                item["connection"] = _row(session.get(ConnectionRow, revision.connection_id))
            return item

    def list_contracts(self, revision_id: str) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(ToolContractRow).where(ToolContractRow.revision_id == revision_id)
                .order_by(ToolContractRow.name)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def create_draft(self, contract_id: str, values: dict[str, Any]) -> dict[str, Any]:
        contract = self.get_contract(contract_id)
        if contract is None:
            raise KeyError(contract_id)
        row = RequestDraftRow(
            id=_id("drf_"), contract_id=contract_id, revision_id=contract["revision_id"],
            values=values, status="draft", revision_no=1, created_at=now_iso(), updated_at=now_iso(),
        )
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def update_draft(self, draft_id: str, values: dict[str, Any], expected_revision: int) -> dict[str, Any]:
        with self._session() as session, session.begin():
            row = session.get(RequestDraftRow, draft_id)
            if row is None:
                raise KeyError(draft_id)
            if row.revision_no != expected_revision:
                raise ValueError("Draft changed since it was loaded")
            row.values = values
            row.status = "ready"
            row.revision_no += 1
            row.updated_at = now_iso()
            result = _row(row) or {}
        return result

    def get_draft(self, draft_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.get(RequestDraftRow, draft_id)
            item = _row(row)
            if item is None:
                return None
            item["contract"] = self.get_contract(item["contract_id"])
            return item

    def create_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        row = TestRunRow(id=_id("run_"), created_at=now_iso(), **payload)
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.get(TestRunRow, run_id)
            item = _row(row)
            if item is None:
                return None
            item["contract"] = self.get_contract(item["contract_id"])
            return item

    def list_runs(self, contract_id: str, limit: int = 8) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(TestRunRow).where(TestRunRow.contract_id == contract_id)
                .order_by(TestRunRow.created_at.desc()).limit(limit)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def create_mcp_call(self, payload: dict[str, Any]) -> dict[str, Any]:
        row = McpCallRow(id=_id("mcp_"), created_at=now_iso(), **payload)
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def get_mcp_call(self, call_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.get(McpCallRow, call_id)
            item = _row(row)
            if item is None:
                return None
            item["contract"] = self.get_contract(item["contract_id"])
            return item

    def list_mcp_calls(self, contract_id: str, limit: int = 8) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(McpCallRow).where(McpCallRow.contract_id == contract_id)
                .order_by(McpCallRow.created_at.desc()).limit(limit)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def stats(self) -> dict[str, int]:
        with self._session() as session:
            return {
                "connections": session.execute(select(func.count()).select_from(ConnectionRow)).scalar_one(),
                "revisions": session.execute(select(func.count()).select_from(SpecRevisionRow)).scalar_one(),
                "contracts": session.execute(select(func.count()).select_from(ToolContractRow)).scalar_one(),
                "runs": session.execute(select(func.count()).select_from(TestRunRow)).scalar_one(),
                "mcp_calls": session.execute(select(func.count()).select_from(McpCallRow)).scalar_one(),
            }
