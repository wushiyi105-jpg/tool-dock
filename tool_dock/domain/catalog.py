"""Compile a bounded OpenAPI 3.1 subset without contacting described servers."""

from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
GROUPS = {"path": "path", "query": "query", "header": "headers", "cookie": "cookies"}


class ContractError(ValueError):
    """A source cannot be represented faithfully by this compiler."""


@dataclass(frozen=True)
class Issue:
    pointer: str
    message: str
    severity: str = "blocking"


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    method: str
    path: str
    source_pointer: str
    input_schema: dict[str, Any]
    security: list[Any]
    response_status: str = ""
    response_schema: dict[str, Any] | None = None
    side_effect: str = "unknown"
    side_effect_source: str = "unclassified"

    def mcp_definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": copy.deepcopy(self.input_schema),
            "_meta": {"toolDock": {"sourcePointer": self.source_pointer,
                                    "method": self.method, "path": self.path,
                                    "sideEffect": self.side_effect,
                                    "sideEffectSource": self.side_effect_source}},
        }


@dataclass
class Catalog:
    title: str
    tools: list[Tool] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def exportable(self) -> bool:
        return not any(issue.severity == "blocking" for issue in self.issues)

    def as_dict(self) -> dict[str, Any]:
        return {"title": self.title, "exportable": self.exportable,
                "tools": [asdict(tool) for tool in self.tools],
                "issues": [asdict(issue) for issue in self.issues],
                "boundary": "Static contract inspection only; no server or model was called."}

    def mcp_manifest(self) -> dict[str, Any]:
        if not self.exportable:
            raise ContractError("Resolve blocking contract issues before exporting tools")
        return {"tools": [tool.mcp_definition() for tool in self.tools]}


def _escape(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def _resolve(value: Any, document: dict, stack: tuple[str, ...] = (), depth: int = 0) -> Any:
    if depth > 24:
        raise ContractError("Reference or schema nesting exceeds the supported depth of 24")
    if isinstance(value, list):
        return [_resolve(item, document, stack, depth + 1) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        ref = value["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise ContractError("Only local JSON Pointer references are supported; no remote fetch occurs")
        if ref in stack:
            raise ContractError(f"Recursive reference is not supported in this compiler: {ref}")
        target: Any = document
        try:
            for segment in ref[2:].split("/"):
                target = target[segment.replace("~1", "/").replace("~0", "~")]
        except (KeyError, TypeError, IndexError) as exc:
            raise ContractError(f"Unresolved reference: {ref}") from exc
        resolved = _resolve(target, document, (*stack, ref), depth + 1)
        siblings = {key: val for key, val in value.items() if key != "$ref"}
        if siblings:
            raise ContractError("Reference siblings require explicit review; flattening them could change semantics")
        return resolved
    return {key: _resolve(item, document, stack, depth + 1) for key, item in value.items()}


def _object_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def _response_schema(operation: dict, document: dict) -> tuple[str, dict[str, Any] | None]:
    responses = operation.get("responses")
    if not isinstance(responses, dict):
        return "", None
    for status, response in sorted(responses.items()):
        code = str(status)
        if not (code.startswith("2") or code.upper() == "2XX"):
            continue
        resolved = _resolve(response, document)
        if not isinstance(resolved, dict):
            raise ContractError(f"Response {code} must be an object")
        content = resolved.get("content")
        if not isinstance(content, dict):
            return code, None
        media = content.get("application/json")
        if not isinstance(media, dict) or "schema" not in media:
            return code, None
        schema = _resolve(media["schema"], document)
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ContractError(f"Invalid response schema for {code}: {exc.message}") from exc
        return code, schema
    return "", None


def _side_effect(operation: dict, method: str) -> tuple[str, str]:
    explicit = operation.get("x-tool-dock-side-effect")
    if explicit is not None:
        if explicit not in {"read", "write", "destructive", "unknown"}:
            raise ContractError("x-tool-dock-side-effect must be read, write, destructive, or unknown")
        return explicit, "explicit extension"
    if method in {"get", "head", "options"}:
        return "read", "method inference"
    if method == "delete":
        return "destructive", "method inference"
    if method in {"post", "put", "patch"}:
        return "write", "method inference"
    return "unknown", "method inference"


def _operation(document: dict, path: str, method: str, item: dict, operation: dict) -> Tool:
    raw_name = operation.get("operationId") or f"{method}_{path}"
    if not isinstance(raw_name, str):
        raise ContractError("operationId must be a string")
    split = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw_name)
    name = re.sub(r"[^a-zA-Z0-9_]+", "_", split).strip("_").lower()
    if not name or not name[0].isalpha() or len(name) > 64:
        raise ContractError("Tool name must begin with an English letter and contain at most 64 characters")
    pointer = f"#/paths/{_escape(path)}/{method}"
    params: dict[tuple[str, str], dict] = {}
    for owner in (item, operation):
        raw_params = owner.get("parameters", [])
        if not isinstance(raw_params, list):
            raise ContractError("parameters must be an array")
        local_seen = set()
        for raw in raw_params:
            param = _resolve(raw, document)
            if not isinstance(param, dict):
                raise ContractError("Each parameter must be an object")
            location, param_name = param.get("in"), param.get("name")
            if not isinstance(location, str) or location not in GROUPS or not isinstance(param_name, str) or not param_name:
                raise ContractError("Parameter needs a supported location and a nonempty name")
            identity = (location, param_name)
            if identity in local_seen:
                raise ContractError(f"Duplicate parameter: {location}.{param_name}")
            local_seen.add(identity)
            if location == "path" and param.get("required") is not True:
                raise ContractError(f"Path parameter must be required: {param_name}")
            if "schema" not in param or "content" in param:
                raise ContractError("Only schema-based parameters are supported in this compiler")
            params[identity] = param
    placeholders = set(re.findall(r"\{([^{}]+)\}", path))
    declared = {param_name for location, param_name in params if location == "path"}
    if placeholders != declared:
        raise ContractError("Path placeholders and declared path parameters differ")
    schema = _object_schema()
    required_groups = []
    for (location, param_name), param in sorted(params.items()):
        group_name = GROUPS[location]
        group = schema["properties"].setdefault(group_name, _object_schema())
        group["properties"][param_name] = _resolve(param["schema"], document)
        if param.get("required") is True:
            group.setdefault("required", []).append(param_name)
            if group_name not in required_groups:
                required_groups.append(group_name)
    if "requestBody" in operation:
        body = _resolve(operation["requestBody"], document)
        if not isinstance(body, dict):
            raise ContractError("requestBody must be an object")
        content = body.get("content", {})
        if not isinstance(content, dict) or set(content) != {"application/json"}:
            raise ContractError("Only a single application/json request body is supported")
        media = content["application/json"]
        if not isinstance(media, dict) or "schema" not in media:
            raise ContractError("JSON requestBody needs a schema")
        schema["properties"]["body"] = _resolve(media["schema"], document)
        if body.get("required") is True:
            required_groups.append("body")
    if required_groups:
        schema["required"] = sorted(required_groups)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ContractError(f"Invalid generated input schema: {exc.message}") from exc
    security = operation.get("security", document.get("security", []))
    if not isinstance(security, list):
        raise ContractError("security must be an array")
    response_status, response_schema = _response_schema(operation, document)
    side_effect, side_effect_source = _side_effect(operation, method)
    description = operation.get("summary") or operation.get("description") or f"{method.upper()} {path}"
    return Tool(name, str(description), method.upper(), path, pointer, schema, copy.deepcopy(security),
                response_status, response_schema, side_effect, side_effect_source)


def compile_contract(document: dict[str, Any]) -> Catalog:
    if not isinstance(document, dict) or not re.fullmatch(r"3\.1\.\d+", str(document.get("openapi", ""))):
        raise ContractError("This compiler supports OpenAPI 3.1.x JSON documents")
    paths = document.get("paths")
    if not isinstance(paths, dict):
        raise ContractError("paths must be an object")
    info = document.get("info")
    catalog = Catalog(str(info.get("title", "Untitled API")) if isinstance(info, dict) else "Untitled API")
    used_names = set()
    for path, item in sorted(paths.items()):
        if not path.startswith("/") or not isinstance(item, dict):
            catalog.issues.append(Issue(f"#/paths/{_escape(path)}", "Path must begin with / and have an object value"))
            continue
        if "$ref" in item:
            catalog.issues.append(Issue(f"#/paths/{_escape(path)}", "Referenced path items need review; not exported"))
            continue
        for method in sorted(METHODS.intersection(item)):
            pointer = f"#/paths/{_escape(path)}/{method}"
            try:
                operation = item[method]
                if not isinstance(operation, dict):
                    raise ContractError("Operation must be an object")
                tool = _operation(document, path, method, item, operation)
                if tool.name in used_names:
                    raise ContractError(f"Tool name collision after normalization: {tool.name}")
                used_names.add(tool.name)
                catalog.tools.append(tool)
            except ContractError as exc:
                catalog.issues.append(Issue(pointer, str(exc)))
    if not catalog.tools and not catalog.issues:
        catalog.issues.append(Issue("#/paths", "No HTTP operations found"))
    return catalog
