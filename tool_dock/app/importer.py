"""Application service that turns a source document into a versioned catalog."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from tool_dock.adapters.filesystem import decode_spec
from tool_dock.domain.catalog import Catalog, ContractError, compile_contract
from tool_dock.domain.requests import RequestBuildError, normalize_base_url


@dataclass(frozen=True)
class ImportResult:
    connection: dict[str, Any]
    revision: dict[str, Any]
    duplicate: bool


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class CatalogImporter:
    def __init__(self, store: Any) -> None:
        self.store = store

    def _compile(self, data: bytes, filename: str, base_url: str) -> tuple[Any, Catalog, str]:
        payload = decode_spec(data, filename)
        catalog = compile_contract(payload.document)
        resolved_base = base_url.strip()
        if not resolved_base:
            servers = payload.document.get("servers")
            if isinstance(servers, list) and servers and isinstance(servers[0], dict):
                candidate = servers[0].get("url")
                if isinstance(candidate, str) and candidate:
                    resolved_base = candidate
        try:
            resolved_base = normalize_base_url(resolved_base)
        except RequestBuildError as exc:
            raise ContractError(f"API 基础地址无效：{exc}") from exc
        return payload, catalog, resolved_base

    def import_new(self, name: str, base_url: str, data: bytes, filename: str) -> ImportResult:
        payload, catalog, resolved_base = self._compile(data, filename, base_url)
        title = (name or catalog.title).strip()[:160] or catalog.title
        connection = self.store.create_connection(title, resolved_base, filename)
        revision = self._save(connection["id"], payload, catalog)
        return ImportResult(connection, revision, False)

    def import_revision(self, connection_id: str, data: bytes, filename: str) -> ImportResult:
        connection = self.store.get_connection(connection_id)
        if connection is None:
            raise KeyError(connection_id)
        payload, catalog, resolved_base = self._compile(data, filename, connection["base_url"])
        if resolved_base != connection["base_url"]:
            raise ContractError("同一连接的版本必须使用相同 API 基础地址；请新建连接")
        digest = hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
        existing = self.store.find_revision_by_hash(connection_id, digest)
        if existing is not None:
            return ImportResult(connection, existing, True)
        revision = self._save(connection_id, payload, catalog)
        return ImportResult(connection, revision, False)

    def _save(self, connection_id: str, payload: Any, catalog: Catalog) -> dict[str, Any]:
        digest = hashlib.sha256(payload.text.encode("utf-8")).hexdigest()
        existing = self.store.find_revision_by_hash(connection_id, digest)
        if existing is not None:
            return existing
        tools = []
        for tool in catalog.tools:
            item = asdict(tool)
            item["schema_sha256"] = canonical_hash(tool.input_schema)
            tools.append(item)
        issues = [asdict(issue) for issue in catalog.issues]
        return self.store.add_revision(
            connection_id=connection_id,
            title=catalog.title,
            source_sha256=digest,
            source_text=payload.text,
            source_format=payload.source_format,
            issues=issues,
            tools=tools,
        )
