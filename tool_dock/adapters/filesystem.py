"""Read one bounded JSON document; never fetch $ref targets."""

from __future__ import annotations

import json
from pathlib import Path

from tool_dock.domain.catalog import ContractError


class JsonSpecReader:
    def __init__(self, max_bytes: int = 2 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes

    def read(self, path: str) -> dict:
        source = Path(path)
        if source.is_symlink():
            raise ContractError("Select a regular specification file instead of a symbolic link")
        with source.open("rb") as handle:
            data = handle.read(self.max_bytes + 1)
        if len(data) > self.max_bytes:
            raise ContractError("Specification exceeds the configured byte limit")
        try:
            value = json.loads(data.decode("utf-8-sig"))
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise ContractError("Specification is not a supported UTF-8 JSON document") from exc
        if not isinstance(value, dict):
            raise ContractError("Specification root must be an object")
        return value
