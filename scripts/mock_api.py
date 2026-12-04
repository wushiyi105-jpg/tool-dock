"""Small deterministic HTTP API used by CI and local screenshots."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    server_version = "ToolDockMock/1.0"

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send(self, status: int, payload: dict | None = None) -> None:
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Mock-Server", "tool-dock")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/v1/orders"):
            self._send(200, {"items": [{"id": "ORD-1", "sku": "PINE", "quantity": 2, "status": "open"}],
                             "next": None})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(min(length, 65536))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return
        if self.path == "/v1/orders":
            self._send(201, {"id": "ORD-2", "sku": body.get("sku", ""), "quantity": body.get("quantity", 0),
                             "status": "open"})
        elif self.path == "/mcp":
            self._mcp(body)
        else:
            self._send(404, {"error": "not found"})

    def _mcp(self, body: dict) -> None:
        method = body.get("method")
        request_id = body.get("id")
        if method == "notifications/initialized":
            self.send_response(202)
            self.send_header("X-Mock-Server", "tool-dock")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if method == "initialize":
            self._send(200, {"jsonrpc": "2.0", "id": request_id, "result": {
                "protocolVersion": "2025-06-18",
                "serverInfo": {"name": "Tool Dock Mock MCP", "version": "1.0.0"},
                "capabilities": {"tools": {"listChanged": False}},
            }})
            return
        if method == "tools/list":
            self._send(200, {"jsonrpc": "2.0", "id": request_id, "result": {"tools": [
                {
                    "name": "echo_message",
                    "description": "Echo a reviewed message",
                    "inputSchema": {"type": "object", "required": ["message"],
                                    "properties": {"message": {"type": "string", "description": "Text to echo"}},
                                    "additionalProperties": False},
                    "outputSchema": {"type": "object", "required": ["echo"],
                                     "properties": {"echo": {"type": "string"}}},
                    "annotations": {"readOnlyHint": True},
                },
                {
                    "name": "append_note",
                    "description": "Append a note in the mock service",
                    "inputSchema": {"type": "object", "required": ["note"],
                                    "properties": {"note": {"type": "string"}}},
                    "outputSchema": {"type": "object", "required": ["note", "status"],
                                     "properties": {"note": {"type": "string"}, "status": {"type": "string"}}},
                    "annotations": {"destructiveHint": True},
                },
            ]}})
            return
        if method == "tools/call":
            params = body.get("params") or {}
            arguments = params.get("arguments") or {}
            if params.get("name") == "echo_message":
                self._send(200, {"jsonrpc": "2.0", "id": request_id, "result": {
                    "content": [{"type": "text", "text": str(arguments.get("message", ""))}],
                    "structuredContent": {"echo": str(arguments.get("message", ""))},
                    "isError": False,
                }})
                return
            if params.get("name") == "append_note":
                self._send(200, {"jsonrpc": "2.0", "id": request_id, "result": {
                    "content": [{"type": "text", "text": "note stored"}],
                    "structuredContent": {"note": str(arguments.get("note", "")), "status": "stored"},
                    "isError": False,
                }})
                return
            self._send(200, {"jsonrpc": "2.0", "id": request_id,
                             "error": {"code": -32601, "message": "unknown tool"}})
            return
        self._send(200, {"jsonrpc": "2.0", "id": request_id,
                         "error": {"code": -32601, "message": "unknown method"}})

    def do_DELETE(self) -> None:
        if self.path.startswith("/v1/orders/"):
            self.send_response(204)
            self.send_header("X-Mock-Server", "tool-dock")
            self.end_headers()
        else:
            self._send(404, {"error": "not found"})


def main() -> None:
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()


if __name__ == "__main__":
    main()
