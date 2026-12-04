from __future__ import annotations

from typing import Any, Protocol


class SpecReader(Protocol):
    def read(self, path: str) -> dict[str, Any]: ...
