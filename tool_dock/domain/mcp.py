"""Bounded MCP protocol values, tool normalization and result validation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from tool_dock.domain.canonical import canonical_hash

MCP_PROTOCOL_VERSION = "2025-06-18"
MAX_TOOL_PAGES = 10
MAX_TOOLS = 500
MAX_ARGUMENT_BYTES = 256 * 1024
TOOL_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


class McpError(ValueError):
    """An MCP exchange failed or returned a value outside the supported shape."""


class McpArgumentError(McpError):
    def __init__(self, message: str, errors: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    annotations: dict[str, Any] = field(default_factory=dict)
    title: str = ""

    @property
    def side_effect(self) -> tuple[str, str]:
        read_only = self.annotations.get("readOnlyHint")
        destructive = self.annotations.get("destructiveHint")
        if destructive is True:
            return "destructive", "mcp annotations"
        if read_only is True:
            return "read", "mcp annotations"
        if read_only is False or destructive is False:
            return "write", "mcp annotations"
        return "unknown", "mcp default"

    def contract(self) -> dict[str, Any]:
        side_effect, source = self.side_effect
        return {
            "name": self.name,
            "description": self.description or self.title or self.name,
            "method": "MCP",
            "path": self.name,
            "source_pointer": f"#/tools/{self.name.replace('~', '~0').replace('/', '~1')}",
            "input_schema": self.input_schema,
            "response_schema": self.output_schema,
            "response_status": "result",
            "security": [],
            "side_effect": side_effect,
            "side_effect_source": source,
            "schema_sha256": canonical_hash(self.input_schema),
        }


def normalize_endpoint(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise McpError("请填写 MCP 端点地址")
    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise McpError("MCP 端点必须是完整的 http(s) URL")
    if parsed.username or parsed.password or parsed.fragment or parsed.query:
        raise McpError("MCP 端点不能包含凭据、查询串或片段")
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "", ""))


def _schema(value: Any, label: str, required: bool) -> dict[str, Any] | None:
    if value is None:
        if required:
            raise McpError(f"{label} 必须是 JSON Schema 对象")
        return None
    if not isinstance(value, dict):
        raise McpError(f"{label} 必须是 JSON Schema 对象")
    try:
        Draft202012Validator.check_schema(value)
    except SchemaError as exc:
        raise McpError(f"{label} 不是有效 JSON Schema：{exc.message}") from exc
    return value


def normalize_tools(raw_tools: Any) -> list[McpTool]:
    if not isinstance(raw_tools, list):
        raise McpError("tools/list 返回的 tools 必须是数组")
    if len(raw_tools) > MAX_TOOLS:
        raise McpError(f"工具数量超过上限 {MAX_TOOLS}")
    result: list[McpTool] = []
    names: set[str] = set()
    for index, item in enumerate(raw_tools):
        if not isinstance(item, dict):
            raise McpError(f"第 {index + 1} 个工具不是对象")
        name = item.get("name")
        if not isinstance(name, str) or not TOOL_NAME.fullmatch(name):
            raise McpError(f"第 {index + 1} 个工具名不合法；只支持 1–128 位字母、数字、点、下划线和短横线")
        if name in names:
            raise McpError(f"工具名重复：{name}")
        names.add(name)
        description = item.get("description")
        if description is not None and not isinstance(description, str):
            raise McpError(f"工具 {name} 的 description 必须是字符串")
        title = item.get("title")
        if title is not None and not isinstance(title, str):
            raise McpError(f"工具 {name} 的 title 必须是字符串")
        annotations = item.get("annotations") or {}
        if not isinstance(annotations, dict):
            raise McpError(f"工具 {name} 的 annotations 必须是对象")
        input_schema = _schema(item.get("inputSchema"), f"工具 {name} 的 inputSchema", True)
        output_schema = _schema(item.get("outputSchema"), f"工具 {name} 的 outputSchema", False)
        result.append(McpTool(
            name=name,
            description=description or "",
            input_schema=input_schema or {},
            output_schema=output_schema,
            annotations=annotations,
            title=title or "",
        ))
    return result


def validate_arguments(schema: dict[str, Any], arguments: Any) -> list[dict[str, str]]:
    if not isinstance(arguments, dict):
        return [{"field": "", "path": "", "message": "工具参数必须是 JSON 对象"}]
    try:
        encoded = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        return [{"field": "", "path": "", "message": f"工具参数不能序列化为 JSON：{exc}"}]
    if len(encoded.encode("utf-8")) > MAX_ARGUMENT_BYTES:
        return [{"field": "", "path": "", "message": "工具参数超过 256 KiB 上限"}]
    errors = []
    for error in Draft202012Validator(schema).iter_errors(arguments):
        path = ".".join(str(part) for part in error.absolute_path)
        errors.append({"field": str(error.absolute_path[0]) if error.absolute_path else "",
                       "path": path, "message": error.message})
    return errors


def _parse_text_content(content: Any) -> Any:
    if not isinstance(content, list):
        return None
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
            try:
                return json.loads(item["text"])
            except ValueError:
                continue
    return None


def validate_result(
    schema: dict[str, Any] | None,
    result: dict[str, Any],
) -> dict[str, Any]:
    if result.get("isError") is True:
        return {"state": "tool_error", "errors": [], "message": "MCP 服务把本次调用标记为工具错误"}
    if not schema:
        return {"state": "no_schema", "errors": [], "message": "该工具未声明可校验的 outputSchema"}
    structured = result.get("structuredContent")
    source = "structuredContent"
    if structured is None:
        structured = _parse_text_content(result.get("content"))
        source = "text content JSON"
    if structured is None:
        return {"state": "no_structured", "errors": [],
                "message": "工具声明了 outputSchema，但响应没有 structuredContent 或可解析的 JSON text"}
    errors = []
    for error in Draft202012Validator(schema).iter_errors(structured):
        errors.append({"path": ".".join(str(part) for part in error.absolute_path), "message": error.message})
    return {"state": "pass" if not errors else "fail", "errors": errors, "source": source,
            "message": "结果符合声明的 outputSchema" if not errors else "结果与声明的 outputSchema 不一致"}


def sse_payloads(text: str) -> list[Any]:
    payloads: list[Any] = []
    data: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
            continue
        if line == "" and data:
            raw = "\n".join(data)
            data = []
            if raw.strip() and raw.strip() != "[DONE]":
                try:
                    payloads.append(json.loads(raw))
                except ValueError as exc:
                    raise McpError("MCP SSE 事件包含非 JSON 数据") from exc
    if data:
        raw = "\n".join(data)
        if raw.strip() and raw.strip() != "[DONE]":
            try:
                payloads.append(json.loads(raw))
            except ValueError as exc:
                raise McpError("MCP SSE 事件包含非 JSON 数据") from exc
    return payloads
