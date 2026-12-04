"""Create a deterministic local database and real mock run for screenshots."""

from __future__ import annotations

import json
import os
from pathlib import Path

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.mcp_http import McpHttpTransport
from tool_dock.adapters.model_http import MockModel
from tool_dock.adapters.security import SecretBox
from tool_dock.adapters.store import SqlStore
from tool_dock.app.ai import AiService
from tool_dock.app.importer import CatalogImporter
from tool_dock.app.mcp import McpService
from tool_dock.app.runs import HttpxTransport, RunService

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
DB = ARTIFACTS / "demo.db"


def main() -> None:
    ARTIFACTS.mkdir(exist_ok=True)
    if DB.exists():
        DB.unlink()
    os.environ["TOOL_DOCK_DB"] = str(DB)
    os.environ["TOOL_DOCK_ALLOW_LOCAL_TEST"] = "1"
    engine = make_engine(DB)
    create_all(engine)
    store = SqlStore(make_session_factory(engine))
    importer = CatalogImporter(store)
    source = json.loads((ROOT / "examples/order-api.json").read_text("utf-8"))
    first = importer.import_new("Order Workshop", "http://127.0.0.1:8765/v1",
                                json.dumps(source).encode("utf-8"), "order-api.json")
    source["info"]["version"] = "1.1.0"
    source["paths"]["/orders"]["post"]["summary"] = "Create an order with reviewed fields"
    second = importer.import_revision(first.connection["id"], json.dumps(source).encode("utf-8"), "order-api.json")
    revision = second.revision
    contract = next(item for item in store.list_contracts(revision["id"]) if item["name"] == "create_order")
    draft = store.create_draft(contract["id"], {"body": {"sku": "PINE", "quantity": 2}})
    runner = RunService(store, HttpxTransport())
    run = runner.execute(draft)
    mcp = McpService(store, McpHttpTransport())
    discovered = mcp.discover("Tool Dock Mock MCP", "http://127.0.0.1:8765/mcp")
    mcp_contract = next(store.get_contract(item["id"]) for item in store.list_contracts(discovered.revision["id"])
                        if item["name"] == "echo_message")
    mcp_call = mcp.call(mcp_contract, {"message": "hello from Tool Dock"})
    ai = AiService(store, SecretBox("", ARTIFACTS), MockModel(), model_mode="mock")
    ai.save_config("http://127.0.0.1:8765/v1", "mock-review", "")
    tool_ids = [item["id"] for item in store.list_contracts(revision["id"])]
    confirmation = ai.create_confirmation(
        revision["id"], "把订单 API 接给客服智能体：判断哪些工具可直接用，哪些必须人工确认，并生成带来源的接入说明。",
        tool_ids,
    )
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.run(task["id"])
    completed = store.get_ai_task(task["id"])
    result = store.get_ai_result_for_task(task["id"])
    payload = {
        "connection_id": first.connection["id"],
        "revision_v1": first.revision["id"],
        "revision_id": revision["id"],
        "contract_id": contract["id"],
        "draft_id": draft["id"],
        "run_id": run["id"],
        "status_code": run["status_code"],
        "validation": run["validation"]["state"],
        "mcp_connection_id": discovered.connection["id"],
        "mcp_revision_id": discovered.revision["id"],
        "mcp_contract_id": mcp_contract["id"],
        "mcp_call_id": mcp_call["id"],
        "mcp_result_state": mcp_call["result_state"],
        "ai_task_id": task["id"],
        "ai_status": completed["status"] if completed else "missing",
        "ai_result_id": result["id"] if result else "",
        "ai_call_count": len(store.list_ai_model_calls(task["id"])),
    }
    (ARTIFACTS / "demo.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
