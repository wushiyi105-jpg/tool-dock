"""CLI composition; inspection does not call an API or a model."""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer

from tool_dock.adapters.filesystem import SpecFileReader
from tool_dock.app.catalog import CatalogService
from tool_dock.domain.catalog import ContractError

app = typer.Typer(no_args_is_help=True)


@app.callback()
def main() -> None:
    """Inspect API contracts and test traceable model tool definitions."""


@app.command("inspect")
def inspect_spec(source: Path, format: str = "catalog", output: Path | None = None) -> None:
    """Inspect an OpenAPI 3.1 JSON/YAML file; FORMAT is catalog or mcp."""
    if format not in {"catalog", "mcp"}:
        typer.echo("Format must be catalog or mcp", err=True)
        raise typer.Exit(2)
    try:
        catalog = CatalogService(SpecFileReader()).inspect(str(source))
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


@app.command("init-db")
def init_db(path: Path = typer.Option(Path("data/tool_dock.db"), "--path")) -> None:
    """Create the local SQLite schema if it does not exist."""
    from tool_dock.adapters.db import create_all, make_engine

    try:
        create_all(make_engine(path))
    except OSError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"initialized {path}")


@app.command("export-pack")
def export_pack(
    revision_id: str,
    db: Path = typer.Option(Path("data/tool_dock.db"), "--db"),
    task_id: str = typer.Option("", "--task"),
    output: Path | None = typer.Option(None, "--output"),
    format: str = typer.Option("json", "--format"),
) -> None:
    """Export a traceable integration pack for one catalog revision."""
    from tool_dock.adapters.db import make_engine, make_session_factory
    from tool_dock.adapters.store import SqlStore
    from tool_dock.app.pack import build_pack, dumps as pack_json, pack_markdown

    if format not in {"json", "md"}:
        typer.echo("Format must be json or md", err=True)
        raise typer.Exit(2)
    if not db.exists():
        typer.echo(f"Database not found: {db}", err=True)
        raise typer.Exit(1)
    store = SqlStore(make_session_factory(make_engine(db)))
    try:
        pack = build_pack(store, revision_id, task_id)
    except KeyError as exc:
        typer.echo(f"Revision or AI result not found: {exc}", err=True)
        raise typer.Exit(1) from exc
    text = pack_json(pack) if format == "json" else pack_markdown(pack)
    target = output or Path(f"tool-dock-pack-{revision_id}.{format}")
    target.write_text(text, encoding="utf-8")
    typer.echo(f"wrote {target}")


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8050, "--port"),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Start the local web workbench."""
    import uvicorn

    os.environ.setdefault("TOOL_DOCK_DB", "data/tool_dock.db")
    uvicorn.run("tool_dock.iface.web:app", host=host, port=port, reload=reload)
