"""FastAPI interface for Tool Dock's versioned catalog and request workbench."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from tool_dock import __version__
from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.store import SqlStore
from tool_dock.app.importer import CatalogImporter
from tool_dock.app.runs import HttpxTransport, RunService
from tool_dock.domain.catalog import ContractError
from tool_dock.domain.requests import RequestBuildError, field_defs, parse_form, prepare_request, validate_values

PACKAGE = Path(__file__).resolve().parents[1]
TEMPLATES = PACKAGE / "templates"
STATIC = PACKAGE / "static"
MAX_BYTES = 2 * 1024 * 1024


def _pretty(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def _short(value: str, size: int = 12) -> str:
    return value if len(value) <= size else value[:size] + "…"


def create_app(
    db_path: str | Path | None = None,
    transport: Any | None = None,
    store: SqlStore | None = None,
) -> FastAPI:
    app = FastAPI(title="Tool Dock", version=__version__, docs_url=None, redoc_url=None)
    if store is None:
        path = Path(db_path or os.environ.get("TOOL_DOCK_DB", "data/tool_dock.db"))
        engine = make_engine(path)
        create_all(engine)
        store = SqlStore(make_session_factory(engine))
    app.state.store = store
    app.state.importer = CatalogImporter(store)
    if transport is not None and not hasattr(transport, "send"):
        transport = HttpxTransport(transport=transport)
    app.state.runner = RunService(store, transport)
    templates = Jinja2Templates(directory=str(TEMPLATES))
    templates.env.filters["pretty"] = _pretty
    templates.env.filters["short"] = _short
    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    def render(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
        base = {"request": request, "version": __version__, "path": request.url.path, "stats": store.stats()}
        base.update(context)
        return templates.TemplateResponse(request=request, name=name, context=base, status_code=status_code)

    def get_or_404(kind: str, value: Any) -> dict[str, Any]:
        if value is None:
            raise HTTPException(status_code=404, detail=f"{kind} not found")
        return value

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if request.url.path.startswith("/app") or request.url.path == "/":
            return render(request, "error.html", status_code=exc.status_code,
                          title=f"{exc.status_code}", message=str(exc.detail))
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    def landing(request: Request) -> HTMLResponse:
        connections = store.list_connections()[:4]
        sample_tools = []
        if connections and connections[0].get("latest_revision_id"):
            sample_tools = store.list_contracts(connections[0]["latest_revision_id"])[:4]
        return render(request, "index.html", connections=connections, sample_tools=sample_tools)

    @app.get("/app", response_class=HTMLResponse)
    def workspace(request: Request) -> HTMLResponse:
        connections = store.list_connections()
        latest = connections[0] if connections else None
        tools = store.list_contracts(latest["latest_revision_id"])[:6] if latest and latest.get("latest_revision_id") else []
        return render(request, "workspace.html", connections=connections[:5], latest=latest, tools=tools)

    @app.get("/app/connections", response_class=HTMLResponse)
    def connections(request: Request) -> HTMLResponse:
        return render(request, "connections.html", connections=store.list_connections())

    @app.get("/app/connections/new", response_class=HTMLResponse)
    def new_connection(request: Request) -> HTMLResponse:
        return render(request, "connection_new.html", form={}, error="")

    @app.post("/app/connections/new", response_class=HTMLResponse)
    async def create_connection(
        request: Request,
        name: str = Form(""),
        base_url: str = Form(""),
        source_text: str = Form(""),
        source_file: UploadFile | None = File(None),
    ) -> Response:
        try:
            data, filename = await _read_source(source_text, source_file)
            result = app.state.importer.import_new(name, base_url, data, filename)
        except (ContractError, RequestBuildError) as exc:
            return render(request, "connection_new.html", status_code=422,
                          form={"name": name, "base_url": base_url, "source_text": source_text},
                          error=str(exc))
        return RedirectResponse(f"/app/connections/{result.connection['id']}", status_code=303)

    @app.get("/app/connections/{connection_id}", response_class=HTMLResponse)
    def connection_detail(request: Request, connection_id: str) -> HTMLResponse:
        connection = get_or_404("连接", store.get_connection(connection_id))
        revisions = store.list_revisions(connection_id)
        return render(request, "connection_detail.html", connection=connection, revisions=revisions, error="")

    @app.post("/app/connections/{connection_id}/revisions", response_class=HTMLResponse)
    async def add_revision(
        request: Request,
        connection_id: str,
        source_text: str = Form(""),
        source_file: UploadFile | None = File(None),
    ) -> Response:
        connection = get_or_404("连接", store.get_connection(connection_id))
        try:
            data, filename = await _read_source(source_text, source_file)
            result = app.state.importer.import_revision(connection_id, data, filename)
        except (ContractError, RequestBuildError) as exc:
            revisions = store.list_revisions(connection_id)
            return render(request, "connection_detail.html", status_code=422,
                          connection=connection, revisions=revisions, error=str(exc))
        return RedirectResponse(f"/app/catalogs/{result.revision['id']}", status_code=303)

    @app.get("/app/catalogs/{revision_id}", response_class=HTMLResponse)
    def catalog(request: Request, revision_id: str) -> HTMLResponse:
        revision = get_or_404("目录版本", store.get_revision(revision_id))
        connection = get_or_404("连接", store.get_connection(revision["connection_id"]))
        tools = store.list_contracts(revision_id)
        return render(request, "catalog.html", revision=revision, connection=connection, tools=tools)

    @app.get("/app/contracts/{contract_id}", response_class=HTMLResponse)
    def contract(request: Request, contract_id: str) -> HTMLResponse:
        item = get_or_404("工具契约", store.get_contract(contract_id))
        runs = store.list_runs(contract_id)
        return render(request, "contract.html", contract=item, runs=runs)

    @app.get("/app/contracts/{contract_id}/request", response_class=HTMLResponse)
    def request_builder(request: Request, contract_id: str, draft: str = "") -> HTMLResponse:
        contract = get_or_404("工具契约", store.get_contract(contract_id))
        values: dict[str, Any] = {}
        draft_id = ""
        if draft:
            existing = store.get_draft(draft)
            if existing and existing["contract_id"] == contract_id:
                values = existing.get("values", {})
                draft_id = existing["id"]
        return render(request, "request_builder.html", contract=contract,
                      groups=_groups(contract["input_schema"]), values=values,
                      field_errors={}, draft_id=draft_id, error="")

    @app.post("/app/contracts/{contract_id}/request", response_class=HTMLResponse)
    async def save_request(request: Request, contract_id: str) -> Response:
        contract = get_or_404("工具契约", store.get_contract(contract_id))
        form = dict(await request.form())
        values, errors = parse_form(contract["input_schema"], form)
        errors.extend(validate_values(contract["input_schema"], values))
        if errors:
            return render(request, "request_builder.html", status_code=422,
                          contract=contract, groups=_groups(contract["input_schema"]), values=values,
                          field_errors={item["field"]: item["message"] for item in errors}, draft_id="",
                          error="参数未通过 schema 校验，请修正标记字段。")
        draft = store.create_draft(contract_id, values)
        return RedirectResponse(f"/app/requests/{draft['id']}/preview", status_code=303)

    @app.get("/app/requests/{draft_id}/preview", response_class=HTMLResponse)
    def preview(request: Request, draft_id: str) -> HTMLResponse:
        draft = get_or_404("请求草稿", store.get_draft(draft_id))
        contract = draft["contract"]
        try:
            prepared = prepare_request(contract, contract["connection"]["base_url"], draft["values"])
        except RequestBuildError as exc:
            return render(request, "preview.html", status_code=422, draft=draft, contract=contract,
                          prepared=None, error=str(exc), field_errors={item.get("field", ""): item["message"] for item in exc.errors})
        return render(request, "preview.html", draft=draft, contract=contract, prepared=prepared,
                      error="", field_errors={})

    @app.post("/app/requests/{draft_id}/execute", response_class=HTMLResponse)
    def execute(
        request: Request,
        draft_id: str,
        confirm: str = Form(""),
        credential_header: str = Form(""),
        credential_value: str = Form(""),
    ) -> Response:
        draft = get_or_404("请求草稿", store.get_draft(draft_id))
        contract = draft["contract"]
        if contract["side_effect"] in {"write", "destructive"} and confirm != "yes":
            try:
                prepared = prepare_request(contract, contract["connection"]["base_url"], draft["values"])
            except RequestBuildError:
                prepared = None
            return render(request, "preview.html", status_code=400, draft=draft, contract=contract,
                          prepared=prepared, error="请先勾选确认：该操作可能修改外部数据。", field_errors={})
        try:
            run = app.state.runner.execute(draft, credential_header, credential_value)
        except RequestBuildError as exc:
            return render(request, "preview.html", status_code=422, draft=draft, contract=contract,
                          prepared=None, error=str(exc), field_errors={item.get("field", ""): item["message"] for item in exc.errors})
        return RedirectResponse(f"/app/runs/{run['id']}", status_code=303)

    @app.get("/app/runs/{run_id}", response_class=HTMLResponse)
    def run_detail(request: Request, run_id: str) -> HTMLResponse:
        run = get_or_404("测试记录", store.get_run(run_id))
        return render(request, "run.html", run=run)

    @app.get("/app/revisions/{revision_id}/source")
    def revision_source(revision_id: str) -> Response:
        revision = get_or_404("目录版本", store.get_revision(revision_id))
        filename = f"{revision['id']}.{revision['source_format']}"
        return Response(revision["source_text"], media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/app/me", response_class=HTMLResponse)
    def me(request: Request) -> HTMLResponse:
        return render(request, "me.html")

    @app.get("/app/settings", response_class=HTMLResponse)
    def settings(request: Request) -> HTMLResponse:
        return render(request, "settings.html", db_path=os.environ.get("TOOL_DOCK_DB", "data/tool_dock.db"))

    @app.get("/app/settings/ai", response_class=HTMLResponse)
    def ai_settings(request: Request) -> HTMLResponse:
        return render(request, "ai_settings.html")

    @app.get("/help", response_class=HTMLResponse)
    def help_page(request: Request) -> HTMLResponse:
        return render(request, "help.html")

    return app


async def _read_source(source_text: str, source_file: UploadFile | None) -> tuple[bytes, str]:
    if source_file is not None and source_file.filename:
        data = await source_file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ContractError("Specification exceeds the configured byte limit")
        return data, source_file.filename
    if not source_text.strip():
        raise ContractError("请粘贴 OpenAPI JSON/YAML 或选择文件")
    data = source_text.encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ContractError("Specification exceeds the configured byte limit")
    return data, "pasted-spec.json"


def _groups(schema: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    fields = field_defs(schema)
    for group in ("path", "query", "headers", "cookies", "body"):
        group_fields = [item for item in fields if item.group == group]
        if not group_fields:
            continue
        result.append({"name": group, "label": {"path": "路径参数", "query": "查询参数", "headers": "请求头",
                                                 "cookies": "Cookie", "body": "请求体"}[group],
                       "fields": group_fields})
    return result


app = create_app()
