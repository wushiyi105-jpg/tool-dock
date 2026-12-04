from __future__ import annotations

import json
from pathlib import Path

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.store import SqlStore
from tool_dock.app.importer import CatalogImporter

ROOT = Path(__file__).resolve().parents[1]


def make_store(tmp_path):
    engine = make_engine(tmp_path / "catalog.db")
    create_all(engine)
    return SqlStore(make_session_factory(engine))


def test_import_creates_versioned_catalog_and_keeps_old_contract(tmp_path):
    store = make_store(tmp_path)
    importer = CatalogImporter(store)
    source = (ROOT / "examples/order-api.json").read_bytes()
    result = importer.import_new("Order Workshop", "https://api.example.com/v1", source, "order-api.json")
    assert result.duplicate is False
    assert result.revision["version"] == 1
    assert result.revision["tool_count"] == 3
    assert result.revision["blocking_count"] == 0
    tools = store.list_contracts(result.revision["id"])
    assert {tool["name"] for tool in tools} == {"list_orders", "create_order", "cancel_order"}
    old_id = next(tool["id"] for tool in tools if tool["name"] == "create_order")

    changed = json.loads(source)
    changed["info"]["title"] = "Order Workshop v2"
    changed["paths"]["/orders"]["post"]["summary"] = "Create an order with reviewed fields"
    second = importer.import_revision(result.connection["id"], json.dumps(changed).encode(), "order-api.json")
    assert second.duplicate is False
    assert second.revision["version"] == 2
    assert second.revision["title"] == "Order Workshop v2"
    assert store.get_contract(old_id)["revision"]["version"] == 1

    duplicate = importer.import_revision(result.connection["id"], json.dumps(changed).encode(), "order-api.json")
    assert duplicate.duplicate is True
    assert duplicate.revision["id"] == second.revision["id"]
    assert len(store.list_revisions(result.connection["id"])) == 2


def test_import_keeps_blocking_issues_instead_of_dropping_them(tmp_path):
    store = make_store(tmp_path)
    importer = CatalogImporter(store)
    source = json.loads((ROOT / "examples/order-api.json").read_text("utf-8"))
    source["paths"]["/orders"]["post"]["operationId"] = "list_orders"
    result = importer.import_new("Broken", "https://api.example.com/v1", json.dumps(source).encode(), "broken.json")
    assert result.revision["blocking_count"] == 1
    assert "collision" in result.revision["issues"][0]["message"]
    assert len(store.list_contracts(result.revision["id"])) == 2
