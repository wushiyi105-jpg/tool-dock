"""Traceable tool integration pack export.

The pack carries source versions, schema hashes, real test/MCP evidence and
the model review output. It deliberately excludes credentials and request
headers.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from tool_dock.adapters.store import SqlStore

PACK_VERSION = "tool-dock-pack/1"


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if any(word in str(key).lower() for word in ("token", "secret", "password", "authorization", "api_key")):
                result[str(key)] = "••••"
            else:
                result[str(key)] = _redact(item)
        return result
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str) and value.lower().startswith("bearer "):
        return "Bearer ••••"
    return value


def build_pack(store: SqlStore, revision_id: str, task_id: str = "") -> dict[str, Any]:
    revision = store.get_revision(revision_id)
    if not revision:
        raise KeyError(revision_id)
    connection = revision.get("connection") or store.get_connection(revision["connection_id"]) or {}
    contracts = store.list_contracts(revision_id)
    contract_ids = {item["id"] for item in contracts}
    result = None
    if task_id:
        candidate = store.get_ai_result_for_task(task_id)
        if not candidate or candidate["revision_id"] != revision_id:
            raise KeyError(task_id)
        result = candidate
    else:
        result = store.latest_ai_result_for_revision(revision_id)
    task = store.get_ai_task(result["task_id"]) if result else None
    runs = []
    for run in store.list_runs_for_revision(revision_id, 100):
        if run["contract_id"] not in contract_ids:
            continue
        runs.append({
            "run_id": run["id"], "contract_id": run["contract_id"], "method": run["method"],
            "url": run["url"], "status_code": run["status_code"], "duration_ms": run["duration_ms"],
            "validation": run["validation"], "error": run["error"],
            "response_headers": _redact(run["response_headers"]), "created_at": run["created_at"],
        })
    calls = []
    for call in store.list_mcp_calls_for_revision(revision_id, 100):
        if call["contract_id"] not in contract_ids:
            continue
        calls.append({
            "call_id": call["id"], "contract_id": call["contract_id"], "tool_name": call["tool_name"],
            "protocol_version": call["protocol_version"], "endpoint": call["endpoint"],
            "arguments_sha256": call["arguments_sha256"], "result_state": call["result_state"],
            "is_error": bool(call["is_error"]), "duration_ms": call["duration_ms"],
            "validation": call["validation"], "error": call["error"], "created_at": call["created_at"],
        })
    model_calls = []
    if result and task:
        for call in store.list_ai_model_calls(task["id"]):
            model_calls.append({
                "call_id": call["id"], "capability": call["capability"], "success": bool(call["success"]),
                "duration_ms": call["duration_ms"], "error": call["error"], "created_at": call["created_at"],
            })
    model_review = None
    if result:
        model_review = {
            "task_id": result["task_id"],
            "task_status": task["status"] if task else "",
            "config": _redact(result["config_summary"]),
            "result": _redact(result["result"]),
            "model_calls": model_calls,
        }
    uncertainties = list((result["result"] if result else {}).get("uncertainties", []))
    if not runs and not calls:
        uncertainties.append("当前版本没有真实 HTTP 测试或 MCP 调用记录")
    if not result:
        uncertainties.append("尚未完成模型复核；本包只含静态目录与测试证据")
    return {
        "pack_version": PACK_VERSION,
        "generated_at": _now(),
        "status": "blocked" if revision["blocking_count"] else ("reviewed" if result else "static_only"),
        "revision": {
            "id": revision["id"], "version": revision["version"], "title": revision["title"],
            "source_sha256": revision["source_sha256"], "source_format": revision["source_format"],
            "tool_count": revision["tool_count"], "issue_count": revision["issue_count"],
            "blocking_count": revision["blocking_count"], "created_at": revision["created_at"],
        },
        "connection": {
            "id": connection.get("id", ""), "name": connection.get("name", ""),
            "kind": connection.get("kind", ""), "base_url": connection.get("base_url", ""),
        },
        "source": {
            "sha256": revision["source_sha256"],
            "download": f"/app/revisions/{revision['id']}/source",
        },
        "tools": [{
            "contract_id": item["id"], "name": item["name"], "description": item["description"],
            "method": item["method"], "path": item["path"], "source_pointer": item["source_pointer"],
            "schema_sha256": item["schema_sha256"], "side_effect": item["side_effect"],
            "side_effect_source": item["side_effect_source"], "security": item["security"],
            "input_schema": item["input_schema"], "response_schema": item["response_schema"],
        } for item in contracts],
        "static_issues": revision["issues"],
        "test_evidence": runs,
        "mcp_evidence": calls,
        "model_review": model_review,
        "uncertainties": list(dict.fromkeys(item for item in uncertainties if item)),
        "boundaries": [
            "没有真实第三方 Key，外部业务正确性未验证。",
            "静态 schema 通过不等于真实服务可用。",
            "写入或破坏性动作仍需预览、人工确认和参数哈希绑定。",
            "模型输出不是测试结果，不能替代真实 HTTP/MCP 证据。",
        ],
    }


def pack_markdown(pack: dict[str, Any]) -> str:
    revision = pack["revision"]
    lines = [
        f"# {revision['title']} · 接入包",
        "",
        f"- 版本：v{revision['version']}（`{revision['id']}`）",
        f"- 源 SHA-256：`{revision['source_sha256']}`",
        f"- 连接：{pack['connection']['name']}（{pack['connection']['kind']}）",
        f"- 状态：{pack['status']}；工具 {revision['tool_count']} 个；阻断项 {revision['blocking_count']} 个",
        f"- 生成时间：{pack['generated_at']}",
        "",
        "## 工具契约",
    ]
    for tool in pack["tools"]:
        lines += [
            f"### {tool['name']}",
            "",
            f"- `{tool['method']} {tool['path']}`",
            f"- 副作用：{tool['side_effect']}（{tool['side_effect_source']}）",
            f"- Schema SHA-256：`{tool['schema_sha256']}`",
            f"- 来源指针：`{tool['source_pointer']}`",
            "",
        ]
        if tool["description"]:
            lines += [tool["description"], ""]
    lines += ["## 真实测试证据"]
    if pack["test_evidence"]:
        for run in pack["test_evidence"]:
            lines.append(f"- `{run['run_id']}` {run['method']} {run['url']} → {run['status_code']}；"
                         f"校验 {run['validation'].get('state', 'unknown') if isinstance(run['validation'], dict) else 'unknown'}")
    else:
        lines.append("- 无")
    lines += ["", "## MCP 调用证据"]
    if pack["mcp_evidence"]:
        for call in pack["mcp_evidence"]:
            lines.append(f"- `{call['call_id']}` {call['tool_name']} → {call['result_state']}"
                         f"{'（错误）' if call['is_error'] else ''}")
    else:
        lines.append("- 无")
    review = pack.get("model_review")
    lines += ["", "## 模型复核"]
    if not review:
        lines.append("- 尚未完成模型复核。")
    else:
        result = review["result"]
        lines.append(f"- 任务：`{review['task_id']}`；模型：{review['config'].get('model', '')}")
        for item in result.get("judgments", []):
            lines.append(f"- 判断 {item['contract_id']}：{item['verdict']} / {item['priority']}；{item['gap']}")
        lines.append("")
        lines.append(result.get("generated", {}).get("summary", ""))
    lines += ["", "## 待核实"]
    lines += [f"- {item}" for item in pack["uncertainties"]] or ["- 无"]
    lines += ["", "## 边界"]
    lines += [f"- {item}" for item in pack["boundaries"]]
    return "\n".join(lines).strip() + "\n"


def dumps(pack: dict[str, Any]) -> str:
    return json.dumps(pack, ensure_ascii=False, indent=2, default=str) + "\n"
