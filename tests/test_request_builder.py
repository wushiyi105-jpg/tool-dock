from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from tool_dock.domain.catalog import compile_contract
from tool_dock.domain.requests import RequestBuildError, parse_form, prepare_request, validate_values

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def tools():
    document = json.loads((ROOT / "examples/order-api.json").read_text("utf-8"))
    return {tool.name: asdict(tool) for tool in compile_contract(document).tools}


def test_schema_driven_form_coerces_numbers_and_reports_specific_required_field(tools):
    values, errors = parse_form(tools["create_order"]["input_schema"], {"body__sku": "PINE", "body__quantity": "2"})
    assert errors == []
    assert values == {"body": {"sku": "PINE", "quantity": 2}}
    assert validate_values(tools["create_order"]["input_schema"], values) == []

    missing = validate_values(tools["create_order"]["input_schema"], {"body": {"sku": "PINE"}})
    assert missing[0]["field"] == "body__quantity"
    assert missing[0]["path"] == "body.quantity"


def test_prepared_request_separates_path_query_and_body(tools, monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")
    cancel = prepare_request(tools["cancel_order"], "http://127.0.0.1:8765/v1",
                             {"path": {"order_id": "ORD/1"}})
    assert cancel.method == "DELETE"
    assert cancel.url == "http://127.0.0.1:8765/v1/orders/ORD%2F1"
    assert cancel.side_effect == "destructive"

    listing = prepare_request(tools["list_orders"], "http://127.0.0.1:8765/v1", {"query": {"limit": 5}})
    assert listing.url == "http://127.0.0.1:8765/v1/orders?limit=5"

    create = prepare_request(tools["create_order"], "http://127.0.0.1:8765/v1",
                             {"body": {"sku": "PINE", "quantity": 1}})
    assert create.body_text == '{"sku":"PINE","quantity":1}'
    assert create.headers["Content-Type"] == "application/json"


def test_prepare_rejects_header_injection_and_unconfirmed_private_targets(tools, monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")
    synthetic = {
        "method": "GET", "path": "/orders", "side_effect": "read",
        "input_schema": {"type": "object", "properties": {"headers": {"type": "object", "properties": {"X-Test": {"type": "string"}}, "additionalProperties": False}}, "additionalProperties": False},
    }
    with pytest.raises(RequestBuildError, match="换行"):
        prepare_request(synthetic, "http://127.0.0.1:8765/v1", {"headers": {"X-Test": "a\nb"}})
    monkeypatch.delenv("TOOL_DOCK_ALLOW_LOCAL_TEST", raising=False)
    with pytest.raises(RequestBuildError, match="私有|本机"):
        prepare_request(tools["create_order"], "http://127.0.0.1:8765/v1",
                        {"body": {"sku": "PINE", "quantity": 1}})
