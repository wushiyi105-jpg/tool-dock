from __future__ import annotations

import json
import socket
from pathlib import Path

import httpx
import pytest

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.store import SqlStore
from tool_dock.app.importer import CatalogImporter
from tool_dock.app.runs import HttpxTransport, RunService, validate_response

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def stable_dns(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        ip = "127.0.0.1" if host in {"127.0.0.1", "localhost", "::1"} else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 443))]

    monkeypatch.setattr("tool_dock.domain.requests.socket.getaddrinfo", fake_getaddrinfo)


def make_store(tmp_path):
    engine = make_engine(tmp_path / "runs.db")
    create_all(engine)
    return SqlStore(make_session_factory(engine))


def seed(tmp_path):
    store = make_store(tmp_path)
    importer = CatalogImporter(store)
    source = (ROOT / "examples/order-api.json").read_bytes()
    result = importer.import_new("Order Workshop", "https://api.example.com/v1", source, "order-api.json")
    contract = next(item for item in store.list_contracts(result.revision["id"]) if item["name"] == "create_order")
    draft = store.create_draft(contract["id"], {"body": {"sku": "PINE", "quantity": 2}})
    return store, contract, draft


def test_response_schema_validation_distinguishes_no_schema_and_failure():
    schema = {"type": "object", "required": ["id"], "properties": {"id": {"type": "string"}}}
    assert validate_response(None, 200, "{}")["state"] == "no_schema"
    assert validate_response(schema, 201, '{"id":"ORD-1"}')["state"] == "pass"
    failed = validate_response(schema, 201, '{"id":1}')
    assert failed["state"] == "fail"
    assert failed["errors"][0]["path"] == "id"


def test_run_service_records_redacted_request_and_response(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")
    store, contract, draft = seed(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/orders"
        assert request.headers["authorization"] == "Bearer test-secret"
        return httpx.Response(201, json={"id": "ORD-1", "sku": "PINE", "quantity": 2, "status": "open"},
                              headers={"set-cookie": "session=secret"})

    runner = RunService(store, HttpxTransport(transport=httpx.MockTransport(handler)))
    run = runner.execute(draft, "Authorization", "Bearer test-secret")
    assert run["status_code"] == 201
    assert run["request_headers"]["Authorization"] == "••••••"
    assert run["response_headers"]["set-cookie"] == "••••••"
    assert "test-secret" not in json.dumps(run["request_headers"])
    assert "session=secret" not in json.dumps(run["response_headers"])
    assert run["validation"]["state"] == "pass"


def test_run_service_records_transport_failure_without_claiming_a_status(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")
    store, contract, draft = seed(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mock refused", request=request)

    runner = RunService(store, HttpxTransport(transport=httpx.MockTransport(handler)))
    run = runner.execute(draft)
    assert run["status_code"] is None
    assert "ConnectError" in run["error"]
    assert run["validation"]["state"] == "not_run"
