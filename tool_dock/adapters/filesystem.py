"""Read one bounded JSON or safe YAML document; never fetch reference targets."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tool_dock.domain.catalog import ContractError


@dataclass(frozen=True)
class SpecPayload:
    document: dict[str, Any]
    text: str
    filename: str
    source_format: str


def decode_spec(data: bytes, filename: str, max_bytes: int = 2 * 1024 * 1024) -> SpecPayload:
    if len(data) > max_bytes:
        raise ContractError("Specification exceeds the configured byte limit")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ContractError("Specification is not a supported UTF-8 document") from exc
    suffix = Path(filename or "").suffix.lower()
    source_format = "yaml" if suffix in {".yaml", ".yml"} else "json"
    try:
        if source_format == "yaml":
            value = yaml.safe_load(text)
        else:
            value = json.loads(text)
    except (ValueError, yaml.YAMLError, RecursionError) as exc:
        raise ContractError(f"Specification is not valid {source_format.upper()}") from exc
    if not isinstance(value, dict):
        raise ContractError("Specification root must be an object")
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ContractError("Specification contains unsupported YAML aliases or non-JSON values") from exc
    return SpecPayload(value, text, filename or "pasted-spec", source_format)


class SpecFileReader:
    def __init__(self, max_bytes: int = 2 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes

    def read(self, path: str) -> dict[str, Any]:
        return self.read_payload(path).document

    def read_payload(self, path: str) -> SpecPayload:
        source = Path(path)
        if source.is_symlink():
            raise ContractError("Select a regular specification file instead of a symbolic link")
        with source.open("rb") as handle:
            data = handle.read(self.max_bytes + 1)
        return decode_spec(data, source.name, self.max_bytes)


JsonSpecReader = SpecFileReader
