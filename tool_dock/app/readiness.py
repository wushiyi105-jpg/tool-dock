"""Version-scoped integration evidence; never sends requests or credentials."""

from __future__ import annotations

from typing import Any, Protocol

from tool_dock.domain.readiness import LABELS, tool_evidence


class ReadinessStore(Protocol):
    def get_revision(self, revision_id: str) -> dict[str, Any] | None: ...
    def get_connection(self, connection_id: str) -> dict[str, Any] | None: ...
    def list_contracts(self, revision_id: str) -> list[dict[str, Any]]: ...
    def list_runs(self, contract_id: str, limit: int = 8) -> list[dict[str, Any]]: ...
    def list_mcp_calls(self, contract_id: str, limit: int = 8) -> list[dict[str, Any]]: ...


def build_readiness(store: ReadinessStore, revision_id: str) -> dict[str, Any]:
    revision = store.get_revision(revision_id)
    if revision is None:
        raise KeyError(revision_id)
    connection = store.get_connection(revision["connection_id"]) or {}
    mcp = connection.get("kind") == "mcp"
    rows = []
    for contract in store.list_contracts(revision_id):
        # Fetch per contract so a busy endpoint cannot hide untested tools.
        records = (store.list_mcp_calls(contract["id"], 100) if mcp
                   else store.list_runs(contract["id"], 100))
        records = [item for item in records if item.get("revision_id") == revision_id
                   and item.get("contract_id") == contract["id"]]
        evidence = tool_evidence(records, mcp=mcp)
        risky = contract.get("side_effect") not in {"read", "read_only"}
        base = (f"/app/mcp/contracts/{contract['id']}" if mcp
                else f"/app/contracts/{contract['id']}")
        rows.append({
            "id": contract["id"], "name": contract["name"], "method": contract["method"],
            "path": contract["path"], "schema_sha256": contract["schema_sha256"],
            "source_pointer": contract["source_pointer"], "side_effect": contract["side_effect"],
            "manual_review": risky, "href": base,
            "action_href": base + ("/call" if mcp else "/request"),
            "next_action": ("查看冲突记录并重新验证" if evidence["state"] == "conflict" else
                            "核对副作用与业务断言" if evidence["state"] == "schema_pass" else
                            "准备参数并确认测试"),
            **evidence,
        })
    counts = {state: sum(row["state"] == state for row in rows) for state in LABELS}
    return {
        "report_version": "tool-dock-evidence/1", "revision_id": revision_id,
        "version": revision["version"], "title": revision["title"],
        "source_sha256": revision["source_sha256"], "connection_id": revision["connection_id"],
        "kind": "mcp" if mcp else "openapi", "blocking_count": revision["blocking_count"],
        "counts": counts, "total": len(rows), "tools": rows,
        "notice": "只统计当前版本的最近测试。Schema 已验证不等于业务正确或生产可用；副作用仍需人工确认。",
    }
