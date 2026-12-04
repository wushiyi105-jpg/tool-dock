"""MCP discovery and controlled tool calls over the bounded HTTP client."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any

from tool_dock.adapters.mcp_http import McpClient, McpHttpTransport
from tool_dock.domain.canonical import canonical_hash
from tool_dock.domain.mcp import (
    McpArgumentError,
    McpError,
    normalize_endpoint,
    normalize_tools,
    validate_arguments,
    validate_result,
)


@dataclass(frozen=True)
class McpDiscoveryResult:
    connection: dict[str, Any]
    revision: dict[str, Any]
    tools: list[dict[str, Any]]
    duplicate: bool


class McpService:
    def __init__(self, store: Any, transport: McpHttpTransport | None = None) -> None:
        self.store = store
        self.transport = transport

    def _client(self, endpoint: str, credential_header: str, credential_value: str) -> McpClient:
        return McpClient(endpoint, transport=self.transport,
                         credential_header=credential_header, credential_value=credential_value)

    def discover(self, name: str, endpoint: str, credential_header: str = "",
                 credential_value: str = "") -> McpDiscoveryResult:
        normalized = normalize_endpoint(endpoint)
        client = self._client(normalized, credential_header, credential_value)
        client.initialize()
        raw_tools = client.list_tools()
        tools = normalize_tools(raw_tools)
        server_name = client.server_info.get("name") if isinstance(client.server_info.get("name"), str) else ""
        title = (name or server_name or normalized).strip()[:160] or normalized
        meta = {
            "protocol_version": client.protocol_version,
            "server_info": client.server_info,
            "capabilities": client.capabilities,
        }
        connection = self.store.create_connection(title, normalized, "MCP", kind="mcp", meta=meta)
        revision, duplicate = self._save(connection["id"], meta, raw_tools, tools)
        return McpDiscoveryResult(connection, revision, [tool.contract() for tool in tools], duplicate)

    def refresh(self, connection_id: str, credential_header: str = "",
                credential_value: str = "") -> McpDiscoveryResult:
        connection = self.store.get_connection(connection_id)
        if connection is None:
            raise KeyError(connection_id)
        if connection.get("kind") != "mcp":
            raise McpError("该连接不是 MCP 服务")
        client = self._client(connection["base_url"], credential_header, credential_value)
        client.initialize()
        raw_tools = client.list_tools()
        tools = normalize_tools(raw_tools)
        meta = {
            "protocol_version": client.protocol_version,
            "server_info": client.server_info,
            "capabilities": client.capabilities,
        }
        connection = self.store.update_connection_meta(connection_id, meta)
        revision, duplicate = self._save(connection_id, meta, raw_tools, tools)
        return McpDiscoveryResult(connection, revision, [tool.contract() for tool in tools], duplicate)

    def _save(self, connection_id: str, meta: dict[str, Any], raw_tools: list[dict[str, Any]],
              tools: list[Any]) -> tuple[dict[str, Any], bool]:
        manifest = {
            "protocolVersion": meta.get("protocol_version", ""),
            "serverInfo": meta.get("server_info", {}),
            "capabilities": meta.get("capabilities", {}),
            "tools": raw_tools,
        }
        text = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = self.store.find_revision_by_hash(connection_id, digest)
        if existing is not None:
            return existing, True
        server_info = meta.get("server_info") or {}
        title = str(server_info.get("name") or "MCP service")[:240]
        revision = self.store.add_revision(
            connection_id=connection_id,
            title=title,
            source_sha256=digest,
            source_text=text,
            source_format="mcp",
            issues=[],
            tools=[tool.contract() for tool in tools],
        )
        return revision, False

    def call(self, contract: dict[str, Any], arguments: Any, credential_header: str = "",
             credential_value: str = "") -> dict[str, Any]:
        if "connection" not in contract:
            hydrated = self.store.get_contract(contract["id"])
            if hydrated is None:
                raise KeyError(contract["id"])
            contract = hydrated
        connection = contract.get("connection") or {}
        if connection.get("kind") != "mcp":
            raise McpError("该工具不是 MCP 工具")
        errors = validate_arguments(contract["input_schema"], arguments)
        if errors:
            raise McpArgumentError("MCP 工具参数未通过 schema 校验", errors)
        encoded = json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        arguments_sha256 = canonical_hash(arguments)
        protocol = ""
        meta = connection.get("meta") or {}
        if isinstance(meta, dict):
            protocol = str(meta.get("protocol_version") or "")
        started = time.perf_counter()
        payload = {
            "connection_id": connection["id"],
            "contract_id": contract["id"],
            "revision_id": contract["revision_id"],
            "tool_name": contract["name"],
            "protocol_version": protocol,
            "endpoint": connection["base_url"],
            "arguments_json": encoded,
            "arguments_sha256": arguments_sha256,
            "is_error": 0,
            "duration_ms": 0,
            "result_json": None,
            "response_text": "",
            "validation": {"state": "not_run", "errors": [], "message": "调用未完成"},
            "error": "",
        }
        try:
            client = self._client(connection["base_url"], credential_header, credential_value)
            client.initialize()
            result = client.call_tool(contract["name"], arguments)
            validation = validate_result(contract.get("response_schema"), result)
            payload.update({
                "protocol_version": client.protocol_version,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "result_state": validation["state"],
                "is_error": 1 if result.get("isError") is True else 0,
                "result_json": result,
                "response_text": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                "validation": validation,
            })
        except McpError as exc:
            payload.update({
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "result_state": "error",
                "validation": {"state": "error", "errors": [], "message": str(exc)},
                "error": str(exc),
            })
        return self.store.create_mcp_call(payload)
