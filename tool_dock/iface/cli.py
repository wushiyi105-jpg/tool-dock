"""CLI composition; inspection does not call an API or a model."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from tool_dock.adapters.filesystem import JsonSpecReader
from tool_dock.app.catalog import CatalogService
from tool_dock.domain.catalog import ContractError

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """Inspect API contracts and export traceable model tool definitions."""


@app.command("inspect")
def inspect_spec(source: Path, format: str = "catalog", output: Path | None = None) -> None:
    """Inspect an OpenAPI 3.1 JSON file; FORMAT is catalog or mcp."""
    if format not in {"catalog", "mcp"}:
        typer.echo("Format must be catalog or mcp", err=True)
        raise typer.Exit(2)
    try:
        catalog = CatalogService(JsonSpecReader()).inspect(str(source))
        payload = catalog.mcp_manifest() if format == "mcp" else catalog.as_dict()
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if output:
            output.write_text(text, encoding="utf-8")
        else:
            typer.echo(text, nl=False)
    except (ContractError, OSError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if not catalog.exportable:
        raise typer.Exit(1)
