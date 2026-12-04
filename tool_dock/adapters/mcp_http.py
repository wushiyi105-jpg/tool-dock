"""Bounded Streamable HTTP MCP client; no SDK and no ambient proxy use."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from tool_dock import __version__
from tool_dock.domain.mcp import (
    MAX_TOOL_PAGES,
    MCP_PROTOCOL_VERSION,
    McpError,
    normalize_endpoint,
    sse_payloads,
)
from tool_dock.domain.requests import RESERVED_HEADERS, RequestBuildError, assert_safe_url

MAX_MCP_RESPONSE_BYTES = 512 * 1024


@dataclass
class McpHttpResponse:
    status_code: int | None
    headers: dict[str, str] = field(default_factory=dict)
    body_text: str = ""
    truncated: bool = False
    duration_ms: int = 0
    error: str = ""


class McpHttpTransport:
    def __init__(self, timeout: float = 10.0, transport: httpx.BaseTransport | None = None) -> None:
        self.timeout = timeout
        self.transport = transport

    def post(
        self,
        endpoint: str,
        payload: dict[str, Any],
        protocol_version: str = "",
        session_id: str = "",
        credential_header: str = "",
        credential_value: str = "",
        timeout: float | None = None,
    ) -> McpHttpResponse:
        try:
            assert_safe_url(endpoint)
        except RequestBuildError as exc:
            raise McpError(str(exc)) from exc
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if protocol_version:
            headers["MCP-Protocol-Version"] = protocol_version
        if session_id:
            headers["Mcp-Session-Id"] = session_id
        if credential_value:
            name = credential_header.strip() or "Authorization"
            if name.lower() in RESERVED_HEADERS:
                raise McpError("凭据头名称不被允许")
            if "\r" in credential_value or "\n" in credential_value:
                raise McpError("凭据值含有换行")
            headers[name] = credential_value
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout or self.timeout, follow_redirects=False, trust_env=False,
                              transport=self.transport) as client:
                with client.stream("POST", endpoint, headers=headers,
                                   content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                                   ) as response:
                    chunks: list[bytes] = []
                    total = 0
                    truncated = False
                    for chunk in response.iter_bytes():
                        if total + len(chunk) > MAX_MCP_RESPONSE_BYTES:
                            chunks.append(chunk[: MAX_MCP_RESPONSE_BYTES - total])
                            truncated = True
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                    body = b"".join(chunks)
                    return McpHttpResponse(
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        body_text=body.decode("utf-8", errors="replace"),
                        truncated=truncated,
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
        except httpx.HTTPError as exc:
            return McpHttpResponse(status_code=None, duration_ms=int((time.perf_counter() - started) * 1000),
                                   error=f"{type(exc).__name__}: {exc}")


class McpClient:
    def __init__(
        self,
        endpoint: str,
        transport: McpHttpTransport | None = None,
        credential_header: str = "",
        credential_value: str = "",
        timeout: float = 10.0,
    ) -> None:
        self.endpoint = normalize_endpoint(endpoint)
        self.transport = transport or McpHttpTransport()
        self.credential_header = credential_header
        self.credential_value = credential_value
        self.timeout = timeout
        self.protocol_version = ""
        self.session_id = ""
        self.server_info: dict[str, Any] = {}
        self.capabilities: dict[str, Any] = {}
        self._next_id = 1

    def _send(self, method: str, params: dict[str, Any] | None, notification: bool = False) -> Any:
        request_id = None if notification else self._next_id
        if request_id is not None:
            self._next_id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if request_id is not None:
            payload["id"] = request_id
        response = self.transport.post(
            self.endpoint,
            payload,
            protocol_version=self.protocol_version,
            session_id=self.session_id,
            credential_header=self.credential_header,
            credential_value=self.credential_value,
            timeout=self.timeout,
        )
        if response.error:
            raise McpError(f"MCP 请求失败：{response.error}")
        if response.status_code is None:
            raise McpError("MCP 请求未取得 HTTP 状态")
        if 300 <= response.status_code < 400:
            raise McpError(f"MCP 端点返回重定向 {response.status_code}，已拒绝跟随")
        if response.status_code >= 400:
            raise McpError(f"MCP 端点返回 HTTP {response.status_code}")
        if not self.session_id:
            session = response.headers.get("mcp-session-id") or response.headers.get("Mcp-Session-Id")
            if session:
                self.session_id = session
        if notification:
            if response.status_code not in {200, 202, 204}:
                raise McpError(f"MCP 通知返回 HTTP {response.status_code}")
            return None
        if response.status_code != 200:
            raise McpError(f"MCP 请求返回 HTTP {response.status_code}，期望 200")
        message = self._decode(response, request_id)
        if "error" in message:
            error = message.get("error")
            if isinstance(error, dict):
                code = error.get("code", "")
                text = error.get("message", "未知错误")
                raise McpError(f"MCP 服务返回错误 {code}: {text}")
            raise McpError("MCP 服务返回未知错误结构")
        if "result" not in message:
            raise McpError("MCP 响应缺少 result")
        return message["result"]

    @staticmethod
    def _decode(response: McpHttpResponse, request_id: int | None) -> dict[str, Any]:
        content_type = response.headers.get("content-type", "").lower()
        if "text/event-stream" in content_type:
            payloads = sse_payloads(response.body_text)
            candidates = [item for item in payloads if isinstance(item, dict) and item.get("id") == request_id]
            if not candidates:
                raise McpError("MCP SSE 流中没有匹配的 JSON-RPC 响应")
            message = candidates[0]
        else:
            try:
                message = json.loads(response.body_text)
            except ValueError as exc:
                raise McpError("MCP 响应不是 JSON") from exc
        if not isinstance(message, dict):
            raise McpError("MCP 响应必须是 JSON 对象")
        return message

    def initialize(self) -> dict[str, Any]:
        result = self._send("initialize", {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "Tool Dock", "version": __version__},
        })
        if not isinstance(result, dict):
            raise McpError("MCP initialize 结果必须是对象")
        protocol = result.get("protocolVersion")
        if protocol is not None and not isinstance(protocol, str):
            raise McpError("MCP protocolVersion 必须是字符串")
        self.protocol_version = protocol or MCP_PROTOCOL_VERSION
        info = result.get("serverInfo") or {}
        if not isinstance(info, dict):
            raise McpError("MCP serverInfo 必须是对象")
        self.server_info = info
        capabilities = result.get("capabilities") or {}
        if not isinstance(capabilities, dict):
            raise McpError("MCP capabilities 必须是对象")
        self.capabilities = capabilities
        self._send("notifications/initialized", None, notification=True)
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = ""
        for _ in range(MAX_TOOL_PAGES):
            params: dict[str, Any] = {}
            if cursor:
                params["cursor"] = cursor
            result = self._send("tools/list", params)
            if not isinstance(result, dict):
                raise McpError("MCP tools/list 结果必须是对象")
            page = result.get("tools")
            if not isinstance(page, list):
                raise McpError("MCP tools/list 的 tools 必须是数组")
            tools.extend(page)
            cursor = result.get("nextCursor") or ""
            if not isinstance(cursor, str):
                raise McpError("MCP nextCursor 必须是字符串")
            if not cursor:
                return tools
        raise McpError(f"MCP 工具分页超过上限 {MAX_TOOL_PAGES} 页")

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = self._send("tools/call", {"name": name, "arguments": arguments})
        if not isinstance(result, dict):
            raise McpError("MCP tools/call 结果必须是对象")
        return result
