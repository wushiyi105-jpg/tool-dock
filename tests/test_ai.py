from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.model_http import MockModel
from tool_dock.adapters.security import SecretBox
from tool_dock.adapters.store import SqlStore
from tool_dock.app.ai import AiService
from tool_dock.app.importer import CatalogImporter
from tool_dock.app.pack import build_pack
from tool_dock.domain.ai import AiTaskConflict, AiToolError
from tool_dock.iface.web import create_app

ROOT = Path(__file__).resolve().parents[1]


def make_store(tmp_path):
    engine = make_engine(tmp_path / "ai.db")
    create_all(engine)
    return SqlStore(make_session_factory(engine))


def seed(store):
    source = (ROOT / "examples/order-api.json").read_bytes()
    result = CatalogImporter(store).import_new("Order Workshop", "http://127.0.0.1:8765/v1", source, "order-api.json")
    contracts = store.list_contracts(result.revision["id"])
    contract = next(item for item in contracts if item["name"] == "create_order")
    run = store.create_run({
        "draft_id": "drf_test", "contract_id": contract["id"], "revision_id": result.revision["id"],
        "method": "POST", "url": "http://127.0.0.1:8765/v1/orders", "request_headers": {"Authorization": "Bearer secret"},
        "request_body": "{}", "status_code": 201, "duration_ms": 12, "response_headers": {"X-Token": "secret"},
        "response_body": '{"id":"ord_1"}', "validation": {"state": "pass", "errors": []}, "error": "",
    })
    return result.revision, contracts, contract, run


def make_ai(store, tmp_path, model=None, **kwargs):
    return AiService(store, SecretBox("", tmp_path), model or MockModel(), model_mode="mock", **kwargs)


def test_byok_encrypts_key_and_changes_fingerprint(tmp_path):
    store = make_store(tmp_path)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1/", "model-a", "sk-secret-value")
    config = store.get_ai_config()
    assert config is not None
    assert "sk-secret-value" not in config["encrypted_key"]
    assert config["key_hint"] == "sk-…alue"
    assert config["base_url"] == "https://api.example.com/v1"
    first = ai.config_fingerprint()
    ai.save_config("https://api.example.com/v1", "model-b", "")
    assert ai.config_fingerprint() != first
    assert store.get_ai_config()["encrypted_key"] == config["encrypted_key"]


def test_confirmation_is_bound_to_model_config(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "接入订单工具", [item["id"] for item in contracts])
    old_fingerprint = ai.config_fingerprint()
    ai.save_config("https://api.example.com/v1", "model-b", "sk-b")
    with pytest.raises(AiTaskConflict):
        ai.confirm(confirmation["id"], old_fingerprint)
    assert store.list_ai_tasks() == []


def test_four_capabilities_persist_evidence_and_export(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, contract, run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "把订单工具接给客服智能体",
                                          [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.run(task["id"])
    completed = store.get_ai_task(task["id"])
    assert completed["status"] == "completed"
    assert completed["result_id"]
    calls = store.list_ai_model_calls(task["id"])
    assert [item["capability"] for item in calls] == ["plan", "plan", "judge", "explain", "generate"]
    assert all(item["success"] for item in calls)
    result = store.get_ai_result_for_task(task["id"])
    assert result is not None
    judgments = result["result"]["judgments"]
    judged = next(item for item in judgments if item["contract_id"] == contract["id"])
    assert any(item["kind"] == "test_run" and item["id"] == run["id"] for item in judged["evidence"])
    assert result["result"]["generated"]["regression_cases"]
    pack = build_pack(store, revision["id"], task["id"])
    assert pack["status"] == "reviewed"
    assert pack["revision"]["source_sha256"] == revision["source_sha256"]
    assert pack["test_evidence"][0]["run_id"] == run["id"]
    assert "sk-a" not in json.dumps(pack)


def test_planner_reacts_to_tool_error_then_changes_action(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)

    class ErrorThenListModel(MockModel):
        def _plan(self, context):
            observations = context.get("observations", [])
            if not observations:
                return {"action": "read_schema", "args": {"contract_id": "ctr_missing"},
                        "reason": "先读取一个不存在的契约，模拟工具拒绝"}
            if len(observations) == 1:
                return {"action": "list_contracts", "args": {}, "reason": "改用目录清单"}
            return {"action": "finish", "args": {"reason": "证据足够"}, "reason": "结束规划"}

    ai = make_ai(store, tmp_path, ErrorThenListModel())
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "检查错误恢复", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.run(task["id"])
    completed = store.get_ai_task(task["id"])
    assert completed["status"] == "completed"
    checkpoint = completed["checkpoint"]
    assert checkpoint["observations"][0]["ok"] is False
    assert "只允许本次确认范围" in checkpoint["observations"][0]["error"]
    assert [step["action"] for step in checkpoint["plan_trace"]] == ["read_schema", "list_contracts"]


def test_budget_exhaustion_fails_without_extra_call(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path, max_model_calls=2)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "预算不足", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.run(task["id"])
    failed = store.get_ai_task(task["id"])
    assert failed["status"] == "failed"
    assert failed["model_attempts"] == 2
    assert "预算" in failed["error"] or "截止" in failed["error"]


def test_config_change_pauses_before_any_new_model_call(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "配置变化", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.save_config("https://api.example.com/v1", "model-b", "sk-b")
    ai.run(task["id"])
    paused = store.get_ai_task(task["id"])
    assert paused["status"] == "paused"
    assert "配置已变化" in paused["error"]
    assert store.list_ai_model_calls(task["id"]) == []
    reconfirm = ai.create_reconfirmation(task["id"])
    resumed = ai.confirm(reconfirm["id"], ai.config_fingerprint())
    assert resumed["id"] == task["id"]
    ai.run(task["id"])
    assert store.get_ai_task(task["id"])["status"] == "completed"


def test_cancel_marks_task_cancelled(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "取消测试", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.cancel(task["id"])
    ai.run(task["id"])
    assert store.get_ai_task(task["id"])["status"] == "cancelled"


def test_web_flow_saves_config_reviews_and_exports_pack(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, run = seed(store)
    app = create_app(store=store, model=MockModel(), model_mode="mock", data_dir=tmp_path)
    client = TestClient(app)

    saved = client.post("/app/settings/ai", data={
        "base_url": "https://api.example.com/v1", "model": "model-a", "api_key": "sk-web-secret",
    }, follow_redirects=False)
    assert saved.status_code == 303
    settings = client.get("/app/settings/ai")
    assert settings.status_code == 200
    assert "sk-web-secret" not in settings.text
    assert "sk-…cret" in settings.text

    preview = client.post("/app/ai/preview", data={
        "revision_id": revision["id"], "goal": "把订单工具接给客服", "scope": [item["id"] for item in contracts],
    })
    assert preview.status_code == 200
    assert "确认 AI 复核范围" in preview.text
    assert "允许来源" in preview.text
    confirmation_id = preview.text.split('/app/ai/confirm/')[1].split('"')[0]

    task_response = client.post(f"/app/ai/confirm/{confirmation_id}",
                                data={"page_fingerprint": app.state.ai.config_fingerprint()},
                                follow_redirects=False)
    assert task_response.status_code == 303
    task_id = task_response.headers["location"].rsplit("/", 1)[-1]
    task_page = client.get(f"/app/ai/tasks/{task_id}")
    assert task_page.status_code == 200
    assert "接入判断" in task_page.text
    exported = client.get(f"/app/ai/tasks/{task_id}/export")
    assert exported.status_code == 200
    payload = exported.json()
    assert payload["test_evidence"][0]["run_id"] == run["id"]
    assert payload["model_review"]["task_id"] == task_id
    pack_page = client.get(f"/app/catalogs/{revision['id']}/pack?task_id={task_id}")
    assert pack_page.status_code == 200
    assert "接入包预览" in pack_page.text


def _scoped_source() -> bytes:
    return json.dumps({
        "openapi": "3.1.0",
        "info": {"title": "Scoped Workshop"},
        "paths": {
            "/alpha": {"post": {
                "operationId": "alpha",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Alpha"}}}},
                "responses": {"200": {"description": "ok"}},
            }},
            "/alphabet": {"post": {
                "operationId": "alphabet",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Beta"}}}},
                "responses": {"200": {"description": "ok"}},
            }},
        },
        "components": {"schemas": {
            "Alpha": {"type": "object", "properties": {"alphaId": {"type": "string"}}},
            "Beta": {"type": "object", "properties": {"bMarker": {"const": "B-LEAK"}}},
        }},
    }, ensure_ascii=False).encode("utf-8")


def test_resolve_pointer_is_bound_to_contract_and_dependency_closure(tmp_path):
    store = make_store(tmp_path)
    imported = CatalogImporter(store).import_new(
        "Scoped Workshop", "http://127.0.0.1:8765/v1", _scoped_source(), "scoped.json",
    )
    revision = store.get_revision(imported.revision["id"])
    contracts = store.list_contracts(revision["id"])
    alpha = next(item for item in contracts if item["name"] == "alpha")
    beta = next(item for item in contracts if item["name"] == "alphabet")
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "只检查 alpha", [alpha["id"]])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())

    roots = ai.source_scope(revision, alpha)
    assert "#/components/schemas/Alpha" in roots
    assert "#/components/schemas/Beta" not in roots

    allowed = ai._execute_tool(task, revision, [alpha], "resolve_pointer", {
        "contract_id": alpha["id"], "pointer": "#/components/schemas/Alpha",
    })
    assert allowed["contract_id"] == alpha["id"]
    assert "B-LEAK" not in json.dumps(allowed, ensure_ascii=False)

    allowed_child = ai._execute_tool(task, revision, [alpha], "resolve_pointer", {
        "contract_id": alpha["id"],
        "pointer": "#/components/schemas/Alpha/properties/alphaId",
    })
    assert allowed_child["value"]["type"] == "string"

    for bad in [
        {"contract_id": "", "pointer": "#/paths/~1alpha/post"},
        {"contract_id": beta["id"], "pointer": "#/paths/~1alphabet/post"},
        {"contract_id": alpha["id"], "pointer": ""},
        {"contract_id": alpha["id"], "pointer": "/"},
        {"contract_id": alpha["id"], "pointer": "#/paths/~1alpha"},
        {"contract_id": alpha["id"], "pointer": "#/paths/~1alphabet/post"},
        {"contract_id": alpha["id"], "pointer": "#/components/schemas/Beta"},
        {"contract_id": alpha["id"], "pointer": "#/components/schemas/Alpha~2"},
    ]:
        with pytest.raises(AiToolError):
            ai._execute_tool(task, revision, [alpha], "resolve_pointer", bad)


def test_scope_traversal_uses_untruncated_nodes_for_large_contracts(tmp_path):
    huge = "说明" * 4000
    source = json.dumps({
        "openapi": "3.1.0",
        "info": {"title": "Large Scope"},
        "paths": {
            "/alpha": {"post": {
                "operationId": "alpha",
                "description": huge,
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Alpha"}}}},
                "responses": {"200": {"description": "ok"}},
            }},
            "/beta": {"post": {
                "operationId": "beta",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/Beta"}}}},
                "responses": {"200": {"description": "ok"}},
            }},
        },
        "components": {"schemas": {
            "Alpha": {
                "type": "object", "description": huge,
                "properties": {"leaf": {"$ref": "#/components/schemas/Leaf"}},
            },
            "Leaf": {"type": "string", "description": "leaf"},
            "Beta": {"type": "object", "properties": {"marker": {"const": "B-LEAK"}}},
        }},
    }, ensure_ascii=False).encode("utf-8")
    store = make_store(tmp_path)
    imported = CatalogImporter(store).import_new(
        "Large Scope", "http://127.0.0.1:8765/v1", source, "large.json",
    )
    revision = store.get_revision(imported.revision["id"])
    contracts = store.list_contracts(revision["id"])
    alpha = next(item for item in contracts if item["name"] == "alpha")
    beta = next(item for item in contracts if item["name"] == "beta")
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "大契约", [alpha["id"]])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())

    roots = ai.source_scope(revision, alpha)
    assert "#/components/schemas/Alpha" in roots
    assert "#/components/schemas/Leaf" in roots
    assert "#/components/schemas/Beta" not in roots

    leaf = ai._execute_tool(task, revision, [alpha], "resolve_pointer", {
        "contract_id": alpha["id"], "pointer": "#/components/schemas/Leaf",
    })
    assert leaf["value"]["type"] == "string"
    with pytest.raises(AiToolError):
        ai._execute_tool(task, revision, [alpha], "resolve_pointer", {
            "contract_id": beta["id"], "pointer": "#/components/schemas/Beta",
        })


def test_planner_scope_rejection_never_contains_unconfirmed_marker(tmp_path):
    store = make_store(tmp_path)
    imported = CatalogImporter(store).import_new(
        "Scoped Workshop", "http://127.0.0.1:8765/v1", _scoped_source(), "scoped.json",
    )
    revision = store.get_revision(imported.revision["id"])
    contracts = store.list_contracts(revision["id"])
    alpha = next(item for item in contracts if item["name"] == "alpha")
    beta = next(item for item in contracts if item["name"] == "alphabet")

    class ProbeModel(MockModel):
        def _plan(self, context):
            observations = context.get("observations", [])
            if not observations:
                return {"action": "resolve_pointer", "args": {
                    "contract_id": beta["id"], "pointer": "#/components/schemas/Beta",
                }, "reason": "尝试越界"}
            return {"action": "finish", "args": {"reason": "确认越界被拒绝"}, "reason": "结束"}

    ai = make_ai(store, tmp_path, ProbeModel())
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "只检查 alpha", [alpha["id"]])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    ai.run(task["id"])
    completed = store.get_ai_task(task["id"])
    assert completed["status"] == "completed"
    checkpoint = completed["checkpoint"]
    assert checkpoint["observations"][0]["ok"] is False
    assert "只允许" in checkpoint["observations"][0]["error"]
    assert "B-LEAK" not in json.dumps(checkpoint, ensure_ascii=False)


def test_concurrent_acquire_and_budget_are_single_writer(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "并发领取", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    now = time.time()

    barrier = threading.Barrier(2)
    def claim(owner):
        barrier.wait()
        return store.acquire_ai_task(task["id"], owner, now, now + 60, now + 600)

    with ThreadPoolExecutor(max_workers=2) as pool:
        acquired = list(pool.map(claim, ["owner-a", "owner-b"]))
    assert sorted(acquired) == [False, True]
    winner = "owner-a" if acquired[0] else "owner-b"

    barrier = threading.Barrier(2)
    def reserve(_index):
        barrier.wait()
        return store.reserve_ai_model_attempt(task["id"], winner, now, 1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reserved = list(pool.map(reserve, [0, 1]))
    assert sorted(reserved) == [False, True]


def test_cancel_window_and_expired_owner_cannot_write_result(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    ai = make_ai(store, tmp_path)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "取消窗口", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())
    now = time.time()
    assert store.acquire_ai_task(task["id"], "owner-a", now, now + 60, now + 600)

    store.request_ai_cancel(task["id"])
    assert not store.save_ai_checkpoint(task["id"], "owner-a", "generate", {"phase": "generate"}, now)
    assert store.finalize_ai_result(
        task["id"], revision["id"], {}, {"generated": "must-not-exist"},
        "owner-a", now, checkpoint={"phase": "finalizing"},
    ) is None
    assert store.get_ai_result_for_task(task["id"]) is None

    store.cancel_ai_task(task["id"])
    confirmation = ai.create_confirmation(revision["id"], "租约接管", [item["id"] for item in contracts])
    second = ai.confirm(confirmation["id"], ai.config_fingerprint())
    assert store.acquire_ai_task(second["id"], "owner-a", now, now + 1, now + 600)
    assert store.acquire_ai_task(second["id"], "owner-b", now + 2, now + 60, now + 600)
    assert not store.save_ai_checkpoint(second["id"], "owner-a", "generate", {"phase": "generate"}, now + 2)
    assert store.finalize_ai_result(
        second["id"], revision["id"], {}, {"generated": "stale-owner"},
        "owner-a", now + 2, checkpoint={"phase": "finalizing"},
    ) is None
    result = store.finalize_ai_result(
        second["id"], revision["id"], {}, {"generated": "new-owner"},
        "owner-b", now + 2, checkpoint={"phase": "finalizing"},
    )
    assert result is not None
    assert store.get_ai_task(second["id"])["status"] == "completed"
    assert store.get_ai_result_for_task(second["id"])["result"]["generated"] == "new-owner"


def test_resume_reuses_completed_phases_and_only_retries_generate(tmp_path):
    store = make_store(tmp_path)
    revision, contracts, _contract, _run = seed(store)
    model = MockModel(fail_capability="generate")
    ai = make_ai(store, tmp_path, model)
    ai.save_config("https://api.example.com/v1", "model-a", "sk-a")
    confirmation = ai.create_confirmation(revision["id"], "断点复用", [item["id"] for item in contracts])
    task = ai.confirm(confirmation["id"], ai.config_fingerprint())

    ai.run(task["id"])
    failed = store.get_ai_task(task["id"])
    assert failed["status"] == "failed"
    checkpoint = failed["checkpoint"]
    assert checkpoint["plan_done"] is True
    assert checkpoint["judge_result"]["judgments"]
    assert checkpoint["explain_result"]["explanations"]
    assert "generate_result" not in checkpoint
    first_calls = [item["capability"] for item in store.list_ai_model_calls(task["id"])]
    assert first_calls.count("plan") == 2
    assert first_calls.count("judge") == 1
    assert first_calls.count("explain") == 1
    assert first_calls.count("generate") == 1

    ai.run(task["id"])
    completed = store.get_ai_task(task["id"])
    assert completed["status"] == "completed"
    assert completed["checkpoint"]["generate_result"]["title"]
    calls = [item["capability"] for item in store.list_ai_model_calls(task["id"])]
    assert calls.count("plan") == 2
    assert calls.count("judge") == 1
    assert calls.count("explain") == 1
    assert calls.count("generate") == 2
    assert store.get_ai_result_for_task(task["id"]) is not None
