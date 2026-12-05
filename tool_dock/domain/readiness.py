"""Conservative evidence labels, distinct from business approval."""

from __future__ import annotations

from typing import Any

LABELS = {
    "untested": "尚未测试", "schema_pass": "Schema 已验证", "failed": "测试失败",
    "unvalidated": "响应未验证", "conflict": "记录待核对",
}


def evidence_state(record: dict[str, Any], *, mcp: bool) -> str:
    validation = record.get("validation") or {}
    if record.get("error") or record.get("is_error") or validation.get("state") in {
        "fail", "invalid_json", "tool_error", "error", "no_structured",
    }:
        return "failed"
    if not mcp:
        status = record.get("status_code")
        if not isinstance(status, int) or isinstance(status, bool) or not 200 <= status < 300:
            return "failed"
    if validation.get("truncated"):
        return "unvalidated"
    return "schema_pass" if validation.get("state") == "pass" else "unvalidated"


def tool_evidence(records: list[dict[str, Any]], *, mcp: bool) -> dict[str, Any]:
    if not records:
        return {"state": "untested", "label": LABELS["untested"], "records": []}
    latest_time = max(str(item.get("created_at", "")) for item in records)
    latest = [item for item in records if str(item.get("created_at", "")) == latest_time]
    states = {evidence_state(item, mcp=mcp) for item in latest}
    state = states.pop() if len(states) == 1 else "conflict"
    return {
        "state": state, "label": LABELS[state], "created_at": latest_time,
        "records": [{"id": item["id"], "href": (
            f"/app/mcp/calls/{item['id']}" if mcp else f"/app/runs/{item['id']}"
        )} for item in latest],
    }
