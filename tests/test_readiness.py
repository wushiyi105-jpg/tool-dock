from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.store import SqlStore
from tool_dock.app.readiness import build_readiness
from tool_dock.domain.readiness import evidence_state, tool_evidence
from tool_dock.iface.web import create_app


@pytest.mark.parametrize(("record", "mcp", "expected"), [
    ({"status_code": 200, "validation": {"state": "pass"}}, False, "schema_pass"),
    ({"status_code": 200, "validation": {"state": "no_schema"}}, False, "unvalidated"),
    ({"status_code": 200, "validation": {"state": "pass", "truncated": True}}, False, "unvalidated"),
    ({"status_code": 503, "validation": {"state": "pass"}}, False, "failed"),
    ({"status_code": None, "error": "timeout"}, False, "failed"),
    ({"validation": {"state": "pass"}, "is_error": 1}, True, "failed"),
    ({"validation": {"state": "no_structured"}}, True, "failed"),
    ({"validation": {"state": "pass"}}, True, "schema_pass"),
    ({"validation": {"state": "no_schema"}}, True, "unvalidated"),
])
def test_evidence_is_not_http_success_or_business_approval(record, mcp, expected):
    assert evidence_state(record, mcp=mcp) == expected


def test_latest_failure_wins_and_equal_time_disagreement_is_explicit():
    passed = {"id": "old", "created_at": "2026-12-01T10:00:00", "status_code": 200,
              "validation": {"state": "pass"}}
    failed = {"id": "new", "created_at": "2026-12-02T10:00:00", "status_code": 500}
    result = tool_evidence([passed, failed], mcp=False)
    assert result["state"] == "failed" and result["records"][0]["id"] == "new"
    passed["created_at"] = failed["created_at"]
    assert tool_evidence([passed, failed], mcp=False)["state"] == "conflict"


def test_version_scope_does_not_reuse_old_evidence():
    class Store:
        def get_revision(self, _):
            return {"id": "v2", "connection_id": "conn", "version": 2, "title": "Orders",
                    "source_sha256": "new-hash", "blocking_count": 1}

        def get_connection(self, _):
            return {"kind": "openapi"}

        def list_contracts(self, _):
            return [{"id": "tool", "name": "create_order", "method": "POST", "path": "/orders",
                     "schema_sha256": "schema", "source_pointer": "/paths/orders", "side_effect": "write"}]

        def list_runs(self, _, limit):
            return [{"id": "old", "revision_id": "v1", "contract_id": "tool", "status_code": 200,
                     "validation": {"state": "pass"}, "request_headers": {"Authorization": "secret"}}]

    result = build_readiness(Store(), "v2")
    assert result["counts"]["untested"] == 1
    assert result["blocking_count"] == 1 and result["tools"][0]["manual_review"]
    assert "secret" not in str(result) and "request_headers" not in str(result)


def test_readiness_routes_filter_export_and_unknown_revision(tmp_path):
    engine = make_engine(tmp_path / "readiness.db")
    create_all(engine)
    store = SqlStore(make_session_factory(engine))
    client = TestClient(create_app(store=store))
    source = (Path(__file__).resolve().parents[1] / "examples/order-api.json").read_text("utf-8")
    client.post("/app/connections/new", data={"name": "Orders", "base_url": "https://example.com",
                "source_text": source})
    revision = store.list_revisions(store.list_connections()[0]["id"])[0]
    path = f"/app/catalogs/{revision['id']}/readiness"
    report = client.get(path + ".json")
    assert report.status_code == 200 and "attachment" in report.headers["content-disposition"]
    data = report.json()
    assert data["total"] > 0 and data["counts"]["untested"] == data["total"]
    page = client.get(path, params={"q": "create_order", "state": "untested"})
    assert page.status_code == 200 and "create_order" in page.text
    assert page.text.count('class="evidence-tool"') == 1
    assert 'class="evidence-tool"' not in client.get(path, params={"q": "not-present"}).text
    escaped = client.get(path, params={"q": '<script>alert(1)</script>'})
    assert '<script>alert(1)</script>' not in escaped.text
    assert client.get(path, params={"state": "invented"}).status_code == 422
    assert client.get("/app/catalogs/missing/readiness").status_code == 404
