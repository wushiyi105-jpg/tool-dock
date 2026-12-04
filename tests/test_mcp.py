from __future__ import annotations

import json
import socket

import httpx
import pytest
from fastapi.testclient import TestClient

from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.mcp_http import McpClient, McpHttpTransport
from tool_dock.adapters.store import SqlStore
from tool_dock.app.mcp import McpService
from tool_dock.domain.canonical import canonical_hash
from tool_dock.domain.mcp import McpArgumentError, McpError, sse_payloads
from tool_dock.iface.web import create_app

ECHO = {
    "name": "echo",
    "description": "Echo a message",
    "inputSchema": {
        "type": "object",
        "required": ["message"],
        "properties": {"message": {"type": "string"}},
        "additionalProperties": False,
    },
    "outputSchema": {
        "type": "object",
        "required": ["echo"],
        "properties": {"echo": {"type": "object"}},
    },
    "annotations": {"readOnlyHint": True},
}
WRITE = {
    "name": "write.note",
    "description": "Write a note",
    "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
    "annotations": {"destructiveHint": True},
}


@pytest.fixture(autouse=True)
def stable_dns(monkeypatch):
    monkeypatch.setenv("TOOL_DOCK_ALLOW_LOCAL_TEST", "1")

    def fake_getaddrinfo(host, port, *args, **kwargs):
        ip = "127.0.0.1" if host in {"127.0.0.1", "localhost", "::1"} else "93.184.216.34"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 443))]

    monkeypatch.setattr("tool_dock.domain.requests.socket.getaddrinfo", fake_getaddrinfo)


def make_store(tmp_path):
    engine = make_engine(tmp_path / "mcp.db")
    create_all(engine)
    return SqlStore(make_session_factory(engine))


def rpc(request: httpx.Request, result):
    body = json.loads(request.content)
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": body.get("id"), "result": result})


def mock_mcp(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    method = body.get("method")
    if method == "initialize":
        return rpc(request, {"protocolVersion": "2025-06-18",
                             "serverInfo": {"name": "Echo MCP", "version": "1.0"},
                             "capabilities": {"tools": {"listChanged": False}}})
    if method == "notifications/initialized":
        return httpx.Response(202)
    if method == "tools/list":
        if body.get("params", {}).get("cursor") == "page2":
            return rpc(request, {"tools": [WRITE]})
        return rpc(request, {"tools": [ECHO], "nextCursor": "page2"})
    if method == "tools/call":
        params = body.get("params", {})
        if params.get("name") == "echo":
            return rpc(request, {"content": [{"type": "text", "text": "ok"}],
                                 "structuredContent": {"echo": params.get("arguments", {})},
                                 "isError": False})
        if params.get("name") == "write.note":
            assert request.headers["authorization"] == "Bearer mcp-secret"
            return rpc(request, {"content": [{"type": "text", "text": "written"}], "isError": False})
    return httpx.Response(404, json={"error": "unknown method"})


def test_discover_persists_versioned_mcp_tools_and_deduplicates(tmp_path):
    store = make_store(tmp_path)
    service = McpService(store, McpHttpTransport(transport=httpx.MockTransport(mock_mcp)))
    result = service.discover("", "http://127.0.0.1:8765/mcp")
    assert result.connection["kind"] == "mcp"
    assert result.connection["meta"]["protocol_version"] == "2025-06-18"
    assert result.revision["source_format"] == "mcp"
    assert result.revision["tool_count"] == 2
    assert {tool["name"] for tool in result.tools} == {"echo", "write.note"}
    contracts = {item["name"]: item for item in store.list_contracts(result.revision["id"])}
    assert contracts["echo"]["side_effect"] == "read"
    assert contracts["write.note"]["side_effect"] == "destructive"
    assert contracts["echo"]["response_schema"]["required"] == ["echo"]

    duplicate = service.refresh(result.connection["id"])
    assert duplicate.duplicate is True
    assert len(store.list_revisions(result.connection["id"])) == 1


def test_mcp_call_records_result_and_redacts_credentials(tmp_path):
    store = make_store(tmp_path)
    service = McpService(store, McpHttpTransport(transport=httpx.MockTransport(mock_mcp)))
    discovered = service.discover("Echo", "http://127.0.0.1:8765/mcp")
    tool = next(item for item in discovered.tools if item["name"] == "echo")
    contract = next(item for item in store.list_contracts(discovered.revision["id"]) if item["name"] == "echo")
    call = service.call(contract, {"message": "hello"}, "Authorization", "Bearer mcp-secret")
    assert call["result_state"] == "pass"
    assert call["is_error"] == 0
    assert call["arguments_json"] == '{"message":"hello"}'
    assert call["validation"]["state"] == "pass"
    assert "mcp-secret" not in json.dumps(call)
    assert tool["name"] == "echo"

    with pytest.raises(McpArgumentError) as exc:
        service.call(contract, {"message": 3})
    assert exc.value.errors


def test_mcp_tool_error_is_kept_as_evidence(tmp_path):
    store = make_store(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("method") == "initialize":
            return rpc(request, {"protocolVersion": "2025-06-18", "serverInfo": {"name": "Echo"},
                                 "capabilities": {}})
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        if body.get("method") == "tools/list":
            return rpc(request, {"tools": [ECHO]})
        return rpc(request, {"isError": True, "content": [{"type": "text", "text": "boom"}]})

    service = McpService(store, McpHttpTransport(transport=httpx.MockTransport(handler)))
    discovered = service.discover("Echo", "http://127.0.0.1:8765/mcp")
    contract = store.list_contracts(discovered.revision["id"])[0]
    call = service.call(contract, {"message": "hello"})
    assert call["is_error"] == 1
    assert call["result_state"] == "tool_error"
    assert "boom" in call["response_text"]


def test_sse_response_is_decoded():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        payload = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-06-18",
                                                                             "serverInfo": {"name": "SSE"},
                                                                             "capabilities": {}}})
        return httpx.Response(200, text=f"event: message\ndata: {payload}\n\n",
                              headers={"content-type": "text/event-stream"})

    client = McpClient("http://127.0.0.1:8765/mcp", transport=McpHttpTransport(transport=httpx.MockTransport(handler)))
    assert client.initialize()["serverInfo"]["name"] == "SSE"
    assert sse_payloads("data: {\"ok\": true}\n\n") == [{"ok": True}]


def test_mcp_redirect_and_bad_schema_are_rejected(tmp_path):
    store = make_store(tmp_path)

    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(307, headers={"location": "https://elsewhere.example/mcp"})

    with pytest.raises(McpError, match="重定向"):
        McpService(store, McpHttpTransport(transport=httpx.MockTransport(redirect))).discover(
            "Redirect", "http://127.0.0.1:8765/mcp")

    def bad_tool(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("method") == "initialize":
            return rpc(request, {"protocolVersion": "2025-06-18", "serverInfo": {"name": "Bad"},
                                 "capabilities": {}})
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        return rpc(request, {"tools": [{"name": "bad", "inputSchema": {"type": "bogus"}}]})

    with pytest.raises(McpError, match="inputSchema"):
        McpService(store, McpHttpTransport(transport=httpx.MockTransport(bad_tool))).discover(
            "Bad", "http://127.0.0.1:8765/mcp")


def test_mcp_web_flow_preview_confirm_execute(tmp_path):
    store = make_store(tmp_path)
    app = create_app(store=store, mcp_transport=httpx.MockTransport(mock_mcp))
    client = TestClient(app)

    created = client.post("/app/mcp/new", data={"name": "Echo MCP", "endpoint": "http://127.0.0.1:8765/mcp"},
                          follow_redirects=False)
    assert created.status_code == 303
    connection_id = created.headers["location"].rsplit("/", 1)[-1]
    detail = client.get(f"/app/mcp/{connection_id}")
    assert detail.status_code == 200
    assert "Echo MCP" in detail.text
    assert "echo" in detail.text

    revision = store.list_revisions(connection_id)[0]
    contract = next(item for item in store.list_contracts(revision["id"]) if item["name"] == "echo")
    tool_page = client.get(f"/app/mcp/contracts/{contract['id']}")
    assert tool_page.status_code == 200
    assert "INPUT SCHEMA" in tool_page.text

    invalid = client.post(f"/app/mcp/contracts/{contract['id']}/preview",
                          data={"arguments_text": "{}"})
    assert invalid.status_code == 422
    assert "message" in invalid.text

    preview = client.post(f"/app/mcp/contracts/{contract['id']}/preview",
                          data={"arguments_text": '{"message":"hello"}'})
    assert preview.status_code == 200
    assert "执行受控调用" in preview.text
    assert '"message": "hello"' in preview.text

    refused = client.post(f"/app/mcp/contracts/{contract['id']}/execute",
                          data={"arguments_text": '{"message":"hello"}',
                                "arguments_sha256": "f" * 64, "confirm": "yes"})
    assert refused.status_code == 400
    assert "发生变化" in refused.text

    executed = client.post(f"/app/mcp/contracts/{contract['id']}/execute",
                           data={"arguments_text": '{"message":"hello"}',
                                 "arguments_sha256": canonical_hash({"message": "hello"}),
                                 "confirm": "yes"},
                           follow_redirects=False)
    assert executed.status_code == 303
    call_id = executed.headers["location"].rsplit("/", 1)[-1]
    result = client.get(f"/app/mcp/calls/{call_id}")
    assert result.status_code == 200
    assert "pass" in result.text
    assert "echo" in result.text
