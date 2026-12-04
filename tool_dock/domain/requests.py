"""Schema-driven request construction with explicit validation and URL guardrails."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

from jsonschema import Draft202012Validator

GROUPS = ("path", "query", "headers", "cookies", "body")
SCALAR_TYPES = {"string", "integer", "number", "boolean"}
RESERVED_HEADERS = {"host", "content-length", "transfer-encoding", "connection"}


class RequestBuildError(ValueError):
    def __init__(self, message: str, errors: list[dict[str, str]] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    group: str
    prop: str
    kind: str
    required: bool
    description: str = ""
    enum: tuple[Any, ...] = ()
    default: Any = None
    example: Any = None


@dataclass(frozen=True)
class PreparedRequest:
    method: str
    url: str
    headers: dict[str, str]
    body_text: str
    display_headers: dict[str, str]
    query_pairs: list[tuple[str, str]]
    path_values: dict[str, str]
    warnings: tuple[str, ...] = ()
    side_effect: str = "unknown"
    validation: dict[str, Any] = field(default_factory=dict)


def _group_schema(schema: dict[str, Any], group: str) -> dict[str, Any] | None:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return None
    value = properties.get(group)
    return value if isinstance(value, dict) else None


def _scalar_kind(schema: dict[str, Any]) -> str:
    if "enum" in schema:
        return "enum"
    kind = schema.get("type")
    return kind if kind in SCALAR_TYPES else "json"


def field_defs(schema: dict[str, Any]) -> list[Field]:
    fields: list[Field] = []
    for group in GROUPS:
        group_schema = _group_schema(schema, group)
        if group_schema is None:
            continue
        properties = group_schema.get("properties")
        if not isinstance(properties, dict):
            continue
        required_names = set(group_schema.get("required", [])) if isinstance(group_schema.get("required"), list) else set()
        for prop, prop_schema in properties.items():
            if not isinstance(prop_schema, dict):
                prop_schema = {}
            kind = _scalar_kind(prop_schema)
            fields.append(Field(
                name=(f"{group}__{prop}__json" if kind == "json" else f"{group}__{prop}"),
                label=str(prop),
                group=group,
                prop=str(prop),
                kind=kind,
                required=str(prop) in required_names,
                description=str(prop_schema.get("description", "")),
                enum=tuple(prop_schema.get("enum", [])) if isinstance(prop_schema.get("enum"), list) else (),
                default=prop_schema.get("default"),
                example=(prop_schema.get("examples") or [None])[0] if isinstance(prop_schema.get("examples"), list) else None,
            ))
    if not fields and not any(_group_schema(schema, group) for group in GROUPS):
        fields.append(Field("body__raw", "整个输入", "body", "", "json", False, "该工具输入不是分组对象"))
    return fields


def field_name(group: str, prop: str) -> str:
    return f"{group}__{prop}"


def raw_name(group: str) -> str:
    return f"{group}__raw"


def _coerce(value: str, schema: dict[str, Any], label: str) -> Any:
    kind = schema.get("type")
    if kind == "integer":
        try:
            return int(value)
        except ValueError as exc:
            raise RequestBuildError(f"{label} 需要整数") from exc
    if kind == "number":
        try:
            return float(value)
        except ValueError as exc:
            raise RequestBuildError(f"{label} 需要数字") from exc
    if kind == "boolean":
        if value not in {"true", "false"}:
            raise RequestBuildError(f"{label} 需要 true 或 false")
        return value == "true"
    if kind == "null":
        return None
    return value


def parse_form(schema: dict[str, Any], form: Mapping[str, str]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    values: dict[str, Any] = {}
    errors: list[dict[str, str]] = []
    for group in GROUPS:
        group_schema = _group_schema(schema, group)
        if group_schema is None:
            continue
        properties = group_schema.get("properties")
        obj: dict[str, Any] = {}
        if isinstance(properties, dict):
            for prop, prop_schema in properties.items():
                if not isinstance(prop_schema, dict):
                    prop_schema = {}
                kind = _scalar_kind(prop_schema)
                if kind == "json":
                    raw = form.get(f"{group}__{prop}__json", "")
                    if raw.strip():
                        try:
                            obj[prop] = json.loads(raw)
                        except ValueError as exc:
                            errors.append({"field": f"{group}__{prop}__json", "message": f"{prop} 不是有效 JSON：{exc}"})
                    continue
                raw = form.get(field_name(group, prop), "")
                if raw == "":
                    continue
                try:
                    obj[prop] = _coerce(raw, prop_schema, prop)
                except RequestBuildError as exc:
                    errors.append({"field": field_name(group, prop), "message": str(exc)})
        raw_group = form.get(raw_name(group), "")
        if raw_group.strip():
            try:
                parsed = json.loads(raw_group)
            except ValueError as exc:
                errors.append({"field": raw_name(group), "message": f"{group} 整组 JSON 无效：{exc}"})
            else:
                if not isinstance(parsed, dict):
                    errors.append({"field": raw_name(group), "message": f"{group} 整组 JSON 必须是对象"})
                else:
                    obj.update(parsed)
        if obj:
            values[group] = obj
    return values, errors


def field_for_path(path: tuple[Any, ...], schema: dict[str, Any]) -> str:
    if not path:
        return ""
    group = str(path[0])
    group_schema = _group_schema(schema, group) or {}
    properties = group_schema.get("properties") if isinstance(group_schema.get("properties"), dict) else {}
    if len(path) == 1:
        return raw_name(group)
    prop = str(path[1])
    prop_schema = properties.get(prop, {}) if isinstance(properties, dict) else {}
    if len(path) == 2 and isinstance(prop_schema, dict) and _scalar_kind(prop_schema) != "json":
        return field_name(group, prop)
    return f"{group}__{prop}__json"


def validate_values(schema: dict[str, Any], values: dict[str, Any]) -> list[dict[str, str]]:
    validator = Draft202012Validator(schema)
    errors = []
    for error in validator.iter_errors(values):
        path = tuple(error.absolute_path)
        if error.validator == "required" and isinstance(error.instance, dict):
            missing = [name for name in error.validator_value if name not in error.instance]
            if missing:
                path = path + (missing[0],)
        errors.append({
            "field": field_for_path(path, schema),
            "path": ".".join(str(part) for part in path),
            "message": error.message,
        })
    return errors


def _assert_safe_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise RequestBuildError("只允许 http 或 https 地址")
    if not parsed.hostname:
        raise RequestBuildError("目标地址缺少主机名")
    if parsed.username or parsed.password:
        raise RequestBuildError("目标地址不能内嵌用户名或密码")
    if parsed.fragment:
        raise RequestBuildError("目标地址不能包含片段")
    allow_local = os.environ.get("TOOL_DOCK_ALLOW_LOCAL_TEST") == "1"
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise RequestBuildError("目标主机无法解析") from exc
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if address.is_link_local:
            raise RequestBuildError("拒绝访问链路本地或云元数据地址")
        if address.is_private or address.is_loopback or address.is_reserved or address.is_unspecified:
            if not (allow_local and address.is_loopback):
                raise RequestBuildError("该地址属于本机或私有网段；仅在显式开启本地测试时允许回环地址")


def normalize_base_url(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise RequestBuildError("请填写 API 基础地址")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RequestBuildError("API 基础地址必须是完整的 http(s) URL")
    if parsed.username or parsed.password or parsed.fragment or parsed.query:
        raise RequestBuildError("API 基础地址不能包含凭据、查询串或片段")
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", "", ""))


def _query_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def prepare_request(
    tool: Mapping[str, Any],
    base_url: str,
    values: dict[str, Any],
    credential_header: str = "",
    credential_value: str = "",
) -> PreparedRequest:
    schema = tool["input_schema"]
    errors = validate_values(schema, values)
    if errors:
        raise RequestBuildError("参数未通过 schema 校验", errors)
    base = normalize_base_url(base_url)
    path_template = str(tool["path"])
    path_values = values.get("path", {}) if isinstance(values.get("path"), dict) else {}
    path = path_template
    for key, value in path_values.items():
        path = path.replace("{" + str(key) + "}", quote(_query_value(value), safe=""))
    if "{" in path or "}" in path:
        raise RequestBuildError("路径仍有未填写的占位参数")
    url = base + (path if path.startswith("/") else "/" + path)
    query_pairs: list[tuple[str, str]] = []
    for key, value in (values.get("query", {}) or {}).items():
        items = value if isinstance(value, list) else [value]
        for item in items:
            if item is not None:
                query_pairs.append((str(key), _query_value(item)))
    if query_pairs:
        url += "?" + urlencode(query_pairs, doseq=True)
    _assert_safe_url(url)
    headers: dict[str, str] = {"Accept": "application/json"}
    warnings: list[str] = []
    for key, value in (values.get("headers", {}) or {}).items():
        if str(key).lower() in RESERVED_HEADERS:
            raise RequestBuildError(f"不允许覆盖受控请求头：{key}")
        if "\r" in str(value) or "\n" in str(value):
            raise RequestBuildError(f"请求头 {key} 含有换行")
        headers[str(key)] = _query_value(value)
    cookies = values.get("cookies", {}) or {}
    if cookies:
        headers["Cookie"] = "; ".join(f"{key}={_query_value(value)}" for key, value in cookies.items())
    body = values.get("body")
    body_text = ""
    if body is not None:
        body_text = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        headers["Content-Type"] = "application/json"
    if credential_value:
        name = credential_header.strip() or "Authorization"
        if name.lower() in RESERVED_HEADERS:
            raise RequestBuildError("凭据头名称不被允许")
        if "\r" in credential_value or "\n" in credential_value:
            raise RequestBuildError("凭据值含有换行")
        headers[name] = credential_value
        warnings.append(f"本次请求会临时使用 {name} 凭据；凭据不会写入草稿或测试记录")
    if tool.get("side_effect") in {"write", "destructive"}:
        warnings.append("该操作被标记为有副作用；执行前必须确认目标和版本")
    display_headers = {
        key: ("••••••" if key.lower() in {"authorization", "cookie", "x-api-key"} else value)
        for key, value in headers.items()
    }
    return PreparedRequest(
        method=str(tool["method"]).upper(),
        url=url,
        headers=headers,
        body_text=body_text,
        display_headers=display_headers,
        query_pairs=query_pairs,
        path_values={str(key): _query_value(value) for key, value in path_values.items()},
        warnings=tuple(warnings),
        side_effect=str(tool.get("side_effect", "unknown")),
        validation={"valid": True, "errors": []},
    )


def parse_raw_query(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlparse(url).query, keep_blank_values=True)
