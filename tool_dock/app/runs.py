"""Controlled HTTP test runs with response validation and redacted evidence."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from jsonschema import Draft202012Validator

from tool_dock.domain.requests import PreparedRequest, prepare_request

MAX_RESPONSE_BYTES = 256 * 1024
SENSITIVE_HEADERS = {"authorization", "cookie", "set-cookie", "x-api-key"}


@dataclass
class HttpResponse:
    status_code: int | None
    headers: dict[str, str] = field(default_factory=dict)
    body_text: str = ""
    truncated: bool = False
    duration_ms: int = 0
    error: str = ""


class HttpTransport(Protocol):
    def send(self, request: PreparedRequest, timeout: float) -> HttpResponse: ...


def _redact(headers: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in dict(headers).items():
        result[str(key)] = "••••••" if str(key).lower() in SENSITIVE_HEADERS else str(value)
    return result


class HttpxTransport:
    def __init__(self, timeout: float = 10.0, transport: httpx.BaseTransport | None = None) -> None:
        self.timeout = timeout
        self.transport = transport

    def send(self, request: PreparedRequest, timeout: float | None = None) -> HttpResponse:
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout or self.timeout, follow_redirects=False, trust_env=False,
                              transport=self.transport) as client:
                with client.stream(request.method, request.url, headers=request.headers,
                                   content=request.body_text.encode("utf-8") if request.body_text else None) as response:
                    chunks: list[bytes] = []
                    total = 0
                    truncated = False
                    for chunk in response.iter_bytes():
                        if total + len(chunk) > MAX_RESPONSE_BYTES:
                            chunks.append(chunk[: MAX_RESPONSE_BYTES - total])
                            truncated = True
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                    body = b"".join(chunks)
                    return HttpResponse(
                        status_code=response.status_code,
                        headers=_redact(response.headers),
                        body_text=body.decode("utf-8", errors="replace"),
                        truncated=truncated,
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
        except httpx.HTTPError as exc:
            return HttpResponse(status_code=None, duration_ms=int((time.perf_counter() - started) * 1000),
                                error=f"{type(exc).__name__}: {exc}")


def validate_response(schema: dict[str, Any] | None, status_code: int | None, body_text: str) -> dict[str, Any]:
    if status_code is None:
        return {"state": "not_run", "errors": [], "message": "请求未完成，未进行响应校验"}
    if not schema:
        return {"state": "no_schema", "errors": [], "message": "该操作未声明可校验的 2xx JSON 响应 schema"}
    if not 200 <= status_code < 300:
        return {"state": "skipped", "errors": [], "message": "非 2xx 响应，未按成功 schema 校验"}
    try:
        body = json.loads(body_text)
    except ValueError:
        return {"state": "invalid_json", "errors": [{"path": "", "message": "响应不是 JSON"}],
                "message": "响应体无法解析为 JSON"}
    errors = []
    for error in Draft202012Validator(schema).iter_errors(body):
        errors.append({"path": ".".join(str(part) for part in error.absolute_path), "message": error.message})
    return {"state": "pass" if not errors else "fail", "errors": errors,
            "message": "响应符合声明的 JSON schema" if not errors else "响应与声明的 JSON schema 不一致"}


class RunService:
    def __init__(self, store: Any, transport: HttpTransport | None = None) -> None:
        self.store = store
        self.transport = transport or HttpxTransport()

    def execute(
        self,
        draft: dict[str, Any],
        credential_header: str = "",
        credential_value: str = "",
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        if "contract" not in draft:
            hydrated = self.store.get_draft(draft["id"])
            if hydrated is None:
                raise KeyError(draft["id"])
            draft = hydrated
        contract = draft["contract"]
        connection = contract["connection"]
        prepared = prepare_request(contract, connection["base_url"], draft["values"],
                                   credential_header, credential_value)
        response = self.transport.send(prepared, timeout)
        validation = validate_response(contract.get("response_schema"), response.status_code, response.body_text)
        payload = {
            "draft_id": draft["id"],
            "contract_id": contract["id"],
            "revision_id": contract["revision_id"],
            "method": prepared.method,
            "url": prepared.url,
            "request_headers": prepared.display_headers,
            "request_body": prepared.body_text,
            "status_code": response.status_code,
            "duration_ms": response.duration_ms,
            "response_headers": response.headers,
            "response_body": response.body_text,
            "validation": {**validation, "truncated": response.truncated},
            "error": response.error,
        }
        return self.store.create_run(payload)
