"""Repository adapter over SQLite; application code receives plain dictionaries."""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from tool_dock.adapters.db import (
    AiConfigRow,
    AiConfirmationRow,
    AiModelCallRow,
    AiResultRow,
    AiTaskRow,
    ConnectionRow,
    McpCallRow,
    RequestDraftRow,
    SpecRevisionRow,
    TestRunRow,
    ToolContractRow,
    now_iso,
)
from tool_dock.domain.ai import AiTaskConflict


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

    def list_runs_for_revision(self, revision_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(TestRunRow).where(TestRunRow.revision_id == revision_id)
                .order_by(TestRunRow.created_at.desc()).limit(limit)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def list_mcp_calls_for_revision(self, revision_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(McpCallRow).where(McpCallRow.revision_id == revision_id)
                .order_by(McpCallRow.created_at.desc()).limit(limit)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    # -- AI settings and tasks -------------------------------------------
    def get_ai_config(self) -> dict[str, Any] | None:
        with self._session() as session:
            return _row(session.get(AiConfigRow, "local"))

    def save_ai_config(self, base_url: str, model: str, encrypted_key: str, key_hint: str) -> dict[str, Any]:
        with self._session() as session, session.begin():
            row = session.get(AiConfigRow, "local")
            if row is None:
                row = AiConfigRow(id="local", updated_at=now_iso())
                session.add(row)
            row.base_url = base_url.rstrip("/")
            row.model = model
            if encrypted_key:
                row.encrypted_key = encrypted_key
                row.key_hint = key_hint
            row.verified_at = ""
            row.updated_at = now_iso()
            result = _row(row) or {}
        return result

    def mark_ai_verified(self) -> None:
        with self._session() as session, session.begin():
            row = session.get(AiConfigRow, "local")
            if row is None:
                raise KeyError("local")
            row.verified_at = now_iso()
            row.updated_at = now_iso()

    def delete_ai_config(self) -> None:
        with self._session() as session, session.begin():
            row = session.get(AiConfigRow, "local")
            if row is not None:
                session.delete(row)

    def create_ai_confirmation(
        self, revision_id: str, goal: str, scope: list[str], config_fingerprint: str,
        expires_at: float, task_id: str = "",
    ) -> dict[str, Any]:
        row = AiConfirmationRow(
            id=_id("aic_"), revision_id=revision_id, goal=goal, scope=scope,
            config_fingerprint=config_fingerprint, expires_at=expires_at, used=False,
            task_id=task_id, created_at=now_iso(),
        )
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def get_ai_confirmation(self, confirmation_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            return _row(session.get(AiConfirmationRow, confirmation_id))

    def consume_ai_confirmation(self, confirmation_id: str) -> bool:
        with self._session() as session, session.begin():
            row = session.get(AiConfirmationRow, confirmation_id)
            if row is None or row.used:
                return False
            row.used = True
            return True

    def create_ai_task(
        self, revision_id: str, goal: str, scope: list[str], config_fingerprint: str,
        deadline_at: float, max_attempts: int = 3,
    ) -> dict[str, Any]:
        row = AiTaskRow(
            id=_id("ait_"), revision_id=revision_id, goal=goal, scope=scope,
            status="queued", step="queued", attempts=0, max_attempts=max_attempts,
            config_fingerprint=config_fingerprint, deadline_at=deadline_at,
            checkpoint={}, created_at=now_iso(), updated_at=now_iso(),
        )
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def get_ai_task(self, task_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            return _row(session.get(AiTaskRow, task_id))

    def list_ai_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(AiTaskRow).order_by(AiTaskRow.created_at.desc()).limit(limit)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def acquire_ai_task(self, task_id: str, owner: str, now: float, lease_until: float,
                        deadline_at: float) -> bool:
        """Atomically claim a task; no read-check-write window is allowed."""
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.status.notin_(("completed", "cancelled")),
                    AiTaskRow.cancel_requested.is_(False),
                    or_(AiTaskRow.lease_until == 0.0, AiTaskRow.lease_until <= now),
                    AiTaskRow.attempts < AiTaskRow.max_attempts,
                )
                .values(
                    lease_owner=owner,
                    lease_until=lease_until,
                    attempts=AiTaskRow.attempts + 1,
                    status="running",
                    error="",
                    deadline_at=deadline_at,
                    updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def holds_ai_lease(self, task_id: str, owner: str, now: float) -> bool:
        with self._session() as session:
            row = session.get(AiTaskRow, task_id)
            return bool(row and row.lease_owner == owner and row.lease_until > now
                        and row.status == "running" and not row.cancel_requested)

    def renew_ai_lease(self, task_id: str, owner: str, now: float, lease_until: float) -> bool:
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > now,
                )
                .values(lease_until=lease_until, updated_at=now_iso())
            )
            return result.rowcount == 1

    def reserve_ai_model_attempt(self, task_id: str, owner: str, now: float, max_calls: int) -> bool:
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > now,
                    or_(AiTaskRow.deadline_at == 0.0, AiTaskRow.deadline_at > now),
                    AiTaskRow.model_attempts < max_calls,
                )
                .values(model_attempts=AiTaskRow.model_attempts + 1, updated_at=now_iso())
            )
            return result.rowcount == 1

    def save_ai_checkpoint(self, task_id: str, owner: str, step: str,
                           checkpoint: dict[str, Any], now: float | None = None) -> bool:
        """Checkpoint writes require the current owner, running state and live lease."""
        current = time.time() if now is None else now
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > current,
                )
                .values(checkpoint=checkpoint, step=step[:80], updated_at=now_iso())
            )
            return result.rowcount == 1

    def record_ai_model_call(self, task_id: str, capability: str, request: dict[str, Any],
                             response: dict[str, Any], duration_ms: int, error: str = "",
                             success: bool = True) -> dict[str, Any]:
        row = AiModelCallRow(
            id=_id("aimc_"), task_id=task_id, capability=capability,
            request_json=json.dumps(request, ensure_ascii=False),
            response_json=json.dumps(response, ensure_ascii=False),
            error=error[:2000], success=success, duration_ms=duration_ms, created_at=now_iso(),
        )
        with self._session() as session, session.begin():
            session.add(row)
        return _row(row) or {}

    def list_ai_model_calls(self, task_id: str) -> list[dict[str, Any]]:
        with self._session() as session:
            rows = session.execute(
                select(AiModelCallRow).where(AiModelCallRow.task_id == task_id)
                .order_by(AiModelCallRow.created_at)
            ).scalars().all()
            return [_row(row) or {} for row in rows]

    def mark_ai_success(self, task_id: str) -> None:
        with self._session() as session, session.begin():
            row = session.get(AiTaskRow, task_id)
            if row is not None:
                row.model_successes += 1
                row.updated_at = now_iso()

    def finalize_ai_result(
        self, task_id: str, revision_id: str, config_summary: dict[str, Any],
        result: dict[str, Any], owner: str, now: float,
        checkpoint: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Write the only result and the completed state in one guarded transaction.

        The first conditional update claims the finalization window. If the owner
        lost the lease or the task was cancelled, no result row is written.
        """
        with self._session() as session, session.begin():
            claimed = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > now,
                    AiTaskRow.result_id == "",
                )
                .values(step="finalizing", updated_at=now_iso())
            )
            if claimed.rowcount != 1:
                return None

            existing = session.execute(
                select(AiResultRow).where(AiResultRow.task_id == task_id)
            ).scalar_one_or_none()
            if existing is not None:
                row = existing
            else:
                row = AiResultRow(
                    id=_id("air_"), task_id=task_id, revision_id=revision_id,
                    config_summary=config_summary, result=result, created_at=now_iso(),
                )
                session.add(row)

            values: dict[str, Any] = {
                "status": "completed", "step": "completed", "result_id": row.id,
                "lease_until": 0.0, "updated_at": now_iso(),
            }
            if checkpoint is not None:
                values["checkpoint"] = {
                    **checkpoint, "phase": "done", "stage": "已完成", "result_id": row.id,
                }
            completed = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.result_id == "",
                )
                .values(**values)
            )
            if completed.rowcount != 1:
                raise AiTaskConflict("任务在成品写入窗口被取消或接管，整笔回滚")
            return _row(row) or {}

    def get_ai_result(self, result_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.get(AiResultRow, result_id)
            if row is None:
                return None
            item = _row(row) or {}
            item["task"] = _row(session.get(AiTaskRow, item["task_id"]))
            return item

    def get_ai_result_for_task(self, task_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.execute(
                select(AiResultRow).where(AiResultRow.task_id == task_id)
            ).scalar_one_or_none()
            return _row(row)

    def latest_ai_result_for_revision(self, revision_id: str) -> dict[str, Any] | None:
        with self._session() as session:
            row = session.execute(
                select(AiResultRow).where(AiResultRow.revision_id == revision_id)
                .order_by(AiResultRow.created_at.desc()).limit(1)
            ).scalar_one_or_none()
            return _row(row)

    def complete_ai_task(self, task_id: str, owner: str, result_id: str,
                         now: float | None = None) -> bool:
        current = time.time() if now is None else now
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > current,
                )
                .values(
                    status="completed", step="completed", result_id=result_id,
                    lease_until=0.0, updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def fail_ai_task(self, task_id: str, owner: str, message: str,
                     now: float | None = None) -> bool:
        current = time.time() if now is None else now
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > current,
                )
                .values(
                    status="failed", error=message[:2000], lease_until=0.0,
                    updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def request_ai_cancel(self, task_id: str) -> None:
        with self._session() as session, session.begin():
            row = session.get(AiTaskRow, task_id)
            if row is None or row.status in {"completed", "cancelled"}:
                return
            row.cancel_requested = True
            row.updated_at = now_iso()

    def ai_task_cancelled(self, task_id: str) -> bool:
        with self._session() as session:
            row = session.get(AiTaskRow, task_id)
            return bool(row and row.cancel_requested)

    def cancel_ai_task(self, task_id: str) -> None:
        with self._session() as session, session.begin():
            row = session.get(AiTaskRow, task_id)
            if row is None:
                return
            row.status = "cancelled"
            row.step = "cancelled"
            row.lease_until = 0.0
            row.updated_at = now_iso()

    def prepare_ai_resume(self, task_id: str, now: float, deadline_at: float) -> bool:
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.status.notin_(("completed", "cancelled")),
                    AiTaskRow.attempts < AiTaskRow.max_attempts,
                    or_(AiTaskRow.status != "running", AiTaskRow.lease_until <= now),
                    AiTaskRow.cancel_requested.is_(False),
                )
                .values(
                    status="queued", lease_owner="", lease_until=0.0,
                    deadline_at=deadline_at, error="", updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def requeue_ai_task(self, task_id: str, config_fingerprint: str, deadline_at: float) -> bool:
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.status.in_(("paused", "failed", "queued")),
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.attempts < AiTaskRow.max_attempts,
                )
                .values(
                    status="queued", config_fingerprint=config_fingerprint,
                    deadline_at=deadline_at, error="", lease_owner="",
                    lease_until=0.0, updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def pause_ai_for_config(self, task_id: str, owner: str, checkpoint: dict[str, Any],
                            message: str, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        with self._session() as session, session.begin():
            result = session.execute(
                update(AiTaskRow)
                .where(
                    AiTaskRow.id == task_id,
                    AiTaskRow.lease_owner == owner,
                    AiTaskRow.status == "running",
                    AiTaskRow.cancel_requested.is_(False),
                    AiTaskRow.lease_until > current,
                )
                .values(
                    status="paused", checkpoint=checkpoint, error=message[:2000],
                    lease_until=0.0, updated_at=now_iso(),
                )
            )
            return result.rowcount == 1

    def stats(self) -> dict[str, int]:
        with self._session() as session:
            return {
                "connections": session.execute(select(func.count()).select_from(ConnectionRow)).scalar_one(),
                "revisions": session.execute(select(func.count()).select_from(SpecRevisionRow)).scalar_one(),
                "contracts": session.execute(select(func.count()).select_from(ToolContractRow)).scalar_one(),
                "runs": session.execute(select(func.count()).select_from(TestRunRow)).scalar_one(),
                "mcp_calls": session.execute(select(func.count()).select_from(McpCallRow)).scalar_one(),
                "ai_tasks": session.execute(select(func.count()).select_from(AiTaskRow)).scalar_one(),
                "ai_results": session.execute(select(func.count()).select_from(AiResultRow)).scalar_one(),
                "model_calls": session.execute(select(func.count()).select_from(AiModelCallRow)).scalar_one(),
            }
