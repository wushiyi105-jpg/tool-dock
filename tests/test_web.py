from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.store import SqlStore
from tool_dock.iface.web import create_app

ROOT = Path(__file__).resolve().parents[1]


def test_real_forms_import_build_preview_and_run(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")
    engine = make_engine(tmp_path / "web.db")
    create_all(engine)
    store = SqlStore(make_session_factory(engine))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"id": "ORD-1", "sku": "PINE", "quantity": 2, "status": "open"},
                              headers={"x-mock": "yes"})

    app = create_app(store=store, transport=httpx.MockTransport(handler))
    client = TestClient(app)
    source = (ROOT / "examples/order-api.json").read_text("utf-8")
    response = client.post("/app/connections/new", data={
        "name": "Order Workshop", "base_url": "http://127.0.0.1:8765/v1", "source_text": source,
    }, follow_redirects=False)
    assert response.status_code == 303
    connection_id = response.headers["location"].rsplit("/", 1)[-1]
    assert store.get_connection(connection_id) is not None
    revision = store.list_revisions(connection_id)[0]
    create = next(item for item in store.list_contracts(revision["id"]) if item["name"] == "create_order")

    catalog = client.get(f"/app/catalogs/{revision['id']}")
    assert catalog.status_code == 200
    assert "create_order" in catalog.text

    contract = client.get(f"/app/contracts/{create['id']}")
    assert contract.status_code == 200
    assert "INPUT SCHEMA" in contract.text

    invalid = client.post(f"/app/contracts/{create['id']}/request", data={"body__sku": "PINE"})
    assert invalid.status_code == 422
    assert "body__quantity" in invalid.text

    saved = client.post(f"/app/contracts/{create['id']}/request",
                        data={"body__sku": "PINE", "body__quantity": "2"}, follow_redirects=False)
    assert saved.status_code == 303
    draft_url = saved.headers["location"]
    preview = client.get(draft_url)
    assert preview.status_code == 200
    assert "127.0.0.1:8765" in preview.text

    executed = client.post(draft_url.replace("/preview", "/execute"), data={"confirm": "yes"},
                           follow_redirects=False)
    assert executed.status_code == 303
    run_id = executed.headers["location"].rsplit("/", 1)[-1]
    run_page = client.get(f"/app/runs/{run_id}")
    assert run_page.status_code == 200
    assert "201" in run_page.text
    assert "x-mock" in run_page.text
    assert store.get_run(run_id)["request_body"] == '{"sku":"PINE","quantity":2}'


def test_missing_objects_return_404_page(tmp_path):
    engine = make_engine(tmp_path / "empty.db")
    create_all(engine)
    store = SqlStore(make_session_factory(engine))
    client = TestClient(create_app(store=store))
    response = client.get("/app/contracts/ctr_missing")
    assert response.status_code == 404
