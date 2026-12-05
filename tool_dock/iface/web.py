"""FastAPI interface for Tool Dock's versioned catalog and request workbench."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from tool_dock import __version__
from tool_dock.adapters.db import create_all, make_engine, make_session_factory
from tool_dock.adapters.mcp_http import McpHttpTransport
from tool_dock.adapters.model_http import build_model
from tool_dock.adapters.security import SecretBox
from tool_dock.adapters.store import SqlStore
from tool_dock.app.ai import AiService
from tool_dock.app.importer import CatalogImporter
from tool_dock.app.mcp import McpService
from tool_dock.app.pack import build_pack, dumps as pack_json, pack_markdown
from tool_dock.app.runs import HttpxTransport, RunService
from tool_dock.app.readiness import build_readiness
from tool_dock.domain.readiness import LABELS as EVIDENCE_LABELS
from tool_dock.domain.ai import AiConfigError, AiTaskConflict
from tool_dock.domain.canonical import canonical_hash
from tool_dock.domain.catalog import ContractError
from tool_dock.domain.mcp import McpArgumentError, McpError, validate_arguments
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
    mcp_transport: Any | None = None,
    model: Any | None = None,
    model_mode: str | None = None,
    data_dir: str | Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Tool Dock", version=__version__, docs_url=None, redoc_url=None)
    path = Path(db_path or os.environ.get("TOOL_DOCK_DB", "data/tool_dock.db"))
    if store is None:
        engine = make_engine(path)
        create_all(engine)
        store = SqlStore(make_session_factory(engine))
    ai_data_dir = Path(data_dir or os.environ.get("TOOL_DOCK_DATA_DIR", str(path.parent)))
    app.state.store = store
    app.state.importer = CatalogImporter(store)
    if transport is not None and not hasattr(transport, "send"):
        transport = HttpxTransport(transport=transport)
    app.state.runner = RunService(store, transport)
    if mcp_transport is not None and not isinstance(mcp_transport, McpHttpTransport):
        mcp_transport = McpHttpTransport(transport=mcp_transport)
    app.state.mcp = McpService(store, mcp_transport)
    mode = model_mode or os.environ.get("TOOL_DOCK_MODEL_MODE", "live")
    secrets = SecretBox(os.environ.get("TOOL_DOCK_SECRET_KEY", ""), ai_data_dir)
    app.state.ai = AiService(
        store, secrets, model or build_model(mode),
        model_mode=mode,
        confirmation_ttl=int(os.environ.get("TOOL_DOCK_CONFIRM_TTL", "900")),
        max_model_calls=int(os.environ.get("TOOL_DOCK_MAX_MODEL_CALLS", "8")),
        task_deadline_seconds=int(os.environ.get("TOOL_DOCK_TASK_DEADLINE", "600")),
        lease_seconds=int(os.environ.get("TOOL_DOCK_LEASE_SECONDS", "180")),
    )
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

    def get_mcp_contract(contract_id: str) -> dict[str, Any]:
        item = get_or_404("MCP 工具", store.get_contract(contract_id))
        if (item.get("connection") or {}).get("kind") != "mcp":
            raise HTTPException(status_code=404, detail="MCP 工具 not found")
        return item

    def parse_arguments(text: str) -> dict[str, Any]:
        try:
            value = json.loads(text or "{}")
        except ValueError as exc:
            raise McpArgumentError(f"参数不是有效 JSON：{exc}") from exc
        if not isinstance(value, dict):
            raise McpArgumentError("参数必须是 JSON 对象")
        return value

    def revision_options() -> list[dict[str, Any]]:
        result = []
        for connection in store.list_connections():
            for revision in store.list_revisions(connection["id"]):
                result.append({"connection": connection, "revision": revision})
        return result

    def render_ai_settings(request: Request, notice: str = "", error: str = "",
                           status_code: int = 200) -> HTMLResponse:
        return render(request, "ai_settings.html", ai_config=app.state.ai.config_summary(),
                      notice=notice, error=error, model_mode=app.state.ai.model_mode,
                      status_code=status_code)

    def ai_confirm_context(request: Request, confirmation: dict[str, Any], notice: str = "",
                           error: str = "", status_code: int = 200) -> HTMLResponse:
        revision = get_or_404("目录版本", store.get_revision(confirmation["revision_id"]))
        connection = revision.get("connection") or store.get_connection(revision["connection_id"])
        contracts = [item for item in store.list_contracts(revision["id"])
                     if item["id"] in set(confirmation["scope"])]
        source_roots = {item["id"]: app.state.ai.source_scope(revision, item)
                        for item in contracts}
        return render(request, "ai_confirm.html", confirmation=confirmation, revision=revision,
                      connection=connection, contracts=contracts, source_roots=source_roots,
                      config=app.state.ai.config_summary(),
                      config_fingerprint=app.state.ai.config_fingerprint(), notice=notice,
                      error=error, status_code=status_code)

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
        if connection.get("kind") == "mcp":
            return RedirectResponse(f"/app/mcp/{connection_id}", status_code=303)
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

    @app.get("/app/mcp/new", response_class=HTMLResponse)
    def mcp_new(request: Request) -> HTMLResponse:
        return render(request, "mcp_new.html", form={}, error="")

    @app.post("/app/mcp/new", response_class=HTMLResponse)
    def mcp_create(
        request: Request,
        name: str = Form(""),
        endpoint: str = Form(""),
        credential_header: str = Form(""),
        credential_value: str = Form(""),
    ) -> Response:
        try:
            result = app.state.mcp.discover(name, endpoint, credential_header, credential_value)
        except (McpError, RequestBuildError) as exc:
            return render(request, "mcp_new.html", status_code=422,
                          form={"name": name, "endpoint": endpoint}, error=str(exc))
        return RedirectResponse(f"/app/mcp/{result.connection['id']}", status_code=303)

    @app.get("/app/mcp/{connection_id}", response_class=HTMLResponse)
    def mcp_detail(request: Request, connection_id: str) -> HTMLResponse:
        connection = get_or_404("MCP 服务", store.get_connection(connection_id))
        if connection.get("kind") != "mcp":
            raise HTTPException(status_code=404, detail="MCP 服务 not found")
        revisions = store.list_revisions(connection_id)
        latest = revisions[0] if revisions else None
        tools = store.list_contracts(latest["id"]) if latest else []
        return render(request, "mcp_detail.html", connection=connection, revisions=revisions,
                      latest=latest, tools=tools, error="")

    @app.post("/app/mcp/{connection_id}/refresh", response_class=HTMLResponse)
    def mcp_refresh(
        request: Request,
        connection_id: str,
        credential_header: str = Form(""),
        credential_value: str = Form(""),
    ) -> Response:
        connection = get_or_404("MCP 服务", store.get_connection(connection_id))
        if connection.get("kind") != "mcp":
            raise HTTPException(status_code=404, detail="MCP 服务 not found")
        try:
            result = app.state.mcp.refresh(connection_id, credential_header, credential_value)
        except (McpError, RequestBuildError) as exc:
            revisions = store.list_revisions(connection_id)
            latest = revisions[0] if revisions else None
            tools = store.list_contracts(latest["id"]) if latest else []
            return render(request, "mcp_detail.html", status_code=422, connection=connection,
                          revisions=revisions, latest=latest, tools=tools, error=str(exc))
        return RedirectResponse(f"/app/mcp/{result.connection['id']}", status_code=303)

    @app.get("/app/mcp/contracts/{contract_id}", response_class=HTMLResponse)
    def mcp_tool(request: Request, contract_id: str) -> HTMLResponse:
        contract = get_mcp_contract(contract_id)
        calls = store.list_mcp_calls(contract_id)
        return render(request, "mcp_tool.html", contract=contract, calls=calls)

    @app.get("/app/mcp/contracts/{contract_id}/call", response_class=HTMLResponse)
    def mcp_call_form(request: Request, contract_id: str) -> HTMLResponse:
        contract = get_mcp_contract(contract_id)
        return render(request, "mcp_call.html", contract=contract, preview=None, arguments_text="{}",
                      arguments_sha256="", error="", field_errors={})

    @app.post("/app/mcp/contracts/{contract_id}/preview", response_class=HTMLResponse)
    async def mcp_call_preview(request: Request, contract_id: str) -> Response:
        contract = get_mcp_contract(contract_id)
        form = dict(await request.form())
        arguments_text = str(form.get("arguments_text", "{}"))
        try:
            arguments = parse_arguments(arguments_text)
            errors = validate_arguments(contract["input_schema"], arguments)
            if errors:
                raise McpArgumentError("MCP 工具参数未通过 schema 校验", errors)
        except McpArgumentError as exc:
            return render(request, "mcp_call.html", status_code=422, contract=contract, preview=None,
                          arguments_text=arguments_text, arguments_sha256="", error=str(exc),
                          field_errors={item.get("field", ""): item["message"] for item in exc.errors})
        arguments_json = json.dumps(arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return render(request, "mcp_call.html", contract=contract,
                      preview={"arguments": arguments, "arguments_json": arguments_json,
                               "arguments_sha256": canonical_hash(arguments),
                               "endpoint": contract["connection"]["base_url"],
                               "protocol_version": (contract["connection"].get("meta") or {}).get("protocol_version", "")},
                      arguments_text=arguments_json,
                      arguments_sha256=canonical_hash(arguments), error="", field_errors={})

    @app.post("/app/mcp/contracts/{contract_id}/execute", response_class=HTMLResponse)
    def mcp_call_execute(
        request: Request,
        contract_id: str,
        arguments_text: str = Form("{}"),
        arguments_sha256: str = Form(""),
        confirm: str = Form(""),
        credential_header: str = Form(""),
        credential_value: str = Form(""),
    ) -> Response:
        contract = get_mcp_contract(contract_id)
        try:
            arguments = parse_arguments(arguments_text)
            errors = validate_arguments(contract["input_schema"], arguments)
            if errors:
                raise McpArgumentError("MCP 工具参数未通过 schema 校验", errors)
        except McpArgumentError as exc:
            return render(request, "mcp_call.html", status_code=422, contract=contract, preview=None,
                          arguments_text=arguments_text, arguments_sha256="", error=str(exc),
                          field_errors={item.get("field", ""): item["message"] for item in exc.errors})
        if canonical_hash(arguments) != arguments_sha256:
            return render(request, "mcp_call.html", status_code=400, contract=contract, preview=None,
                          arguments_text=arguments_text, arguments_sha256="", error="参数在预览后发生变化，请重新预览。",
                          field_errors={})
        if confirm != "yes":
            return render(request, "mcp_call.html", status_code=400, contract=contract, preview=None,
                          arguments_text=arguments_text, arguments_sha256=arguments_sha256,
                          error="请先勾选确认：MCP 调用会向外部服务发送参数。", field_errors={})
        call = app.state.mcp.call(contract, arguments, credential_header, credential_value)
        return RedirectResponse(f"/app/mcp/calls/{call['id']}", status_code=303)

    @app.get("/app/mcp/calls/{call_id}", response_class=HTMLResponse)
    def mcp_call_result(request: Request, call_id: str) -> HTMLResponse:
        call = get_or_404("MCP 调用记录", store.get_mcp_call(call_id))
        return render(request, "mcp_run.html", call=call)

    @app.get("/app/catalogs/{revision_id}", response_class=HTMLResponse)
    def catalog(request: Request, revision_id: str) -> HTMLResponse:
        revision = get_or_404("目录版本", store.get_revision(revision_id))
        connection = get_or_404("连接", store.get_connection(revision["connection_id"]))
        tools = store.list_contracts(revision_id)
        result = store.latest_ai_result_for_revision(revision_id)
        return render(request, "catalog.html", revision=revision, connection=connection, tools=tools,
                      ai_result=result)

    @app.get("/app/catalogs/{revision_id}/readiness", response_class=HTMLResponse)
    def readiness_page(request: Request, revision_id: str, q: str = "", state: str = "") -> HTMLResponse:
        try:
            report = build_readiness(store, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="catalog not found") from exc
        if state and state not in EVIDENCE_LABELS:
            raise HTTPException(status_code=422, detail="unknown evidence state")
        query = q.strip()[:200]
        rows = [row for row in report["tools"] if (not state or row["state"] == state)
                and (not query or query.casefold() in
                     f"{row['name']} {row['method']} {row['path']}".casefold())]
        return render(request, "readiness.html", report=report, rows=rows, labels=EVIDENCE_LABELS,
                      query=query, selected_state=state)

    @app.get("/app/catalogs/{revision_id}/readiness.json")
    def readiness_export(revision_id: str) -> Response:
        try:
            report = build_readiness(store, revision_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="catalog not found") from exc
        return Response(json.dumps(report, ensure_ascii=False, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="tool-dock-evidence-{revision_id}.json"'})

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

    @app.get("/app/ai", response_class=HTMLResponse)
    def ai_tasks(request: Request) -> HTMLResponse:
        return render(request, "ai_tasks.html", tasks=store.list_ai_tasks(), options=revision_options())

    @app.get("/app/ai/new", response_class=HTMLResponse)
    def ai_new(request: Request, revision_id: str = "") -> HTMLResponse:
        options = revision_options()
        selected = next((item for item in options if item["revision"]["id"] == revision_id), None)
        if selected is None and options:
            selected = options[0]
        contracts = store.list_contracts(selected["revision"]["id"]) if selected else []
        return render(request, "ai_new.html", options=options, selected=selected, contracts=contracts,
                      goal="", selected_scope=[item["id"] for item in contracts],
                      config=app.state.ai.config_summary(), error="")

    @app.post("/app/ai/preview", response_class=HTMLResponse)
    async def ai_preview(request: Request) -> Response:
        form = await request.form()
        revision_id = str(form.get("revision_id", ""))
        goal = str(form.get("goal", ""))
        scope = [str(item) for item in form.getlist("scope")]
        try:
            confirmation = app.state.ai.create_confirmation(revision_id, goal, scope)
        except AiConfigError as exc:
            options = revision_options()
            selected = next((item for item in options if item["revision"]["id"] == revision_id), None)
            contracts = store.list_contracts(revision_id) if selected else []
            return render(request, "ai_new.html", status_code=422, options=options, selected=selected,
                          contracts=contracts, goal=goal, selected_scope=scope,
                          config=app.state.ai.config_summary(), error=str(exc))
        return ai_confirm_context(request, confirmation)

    @app.get("/app/ai/confirm/{confirmation_id}", response_class=HTMLResponse)
    def ai_confirm_page(request: Request, confirmation_id: str) -> HTMLResponse:
        confirmation = get_or_404("确认凭据", store.get_ai_confirmation(confirmation_id))
        return ai_confirm_context(request, confirmation)

    @app.post("/app/ai/confirm/{confirmation_id}")
    def ai_confirm(request: Request, confirmation_id: str, background: BackgroundTasks,
                   page_fingerprint: str = Form("")) -> Response:
        try:
            task = app.state.ai.confirm(confirmation_id, page_fingerprint)
        except AiTaskConflict as exc:
            return render(request, "error.html", status_code=409, title="需要重新确认", message=str(exc))
        except AiConfigError as exc:
            return render(request, "error.html", status_code=422, title="无法创建任务", message=str(exc))
        background.add_task(app.state.ai.run, task["id"])
        return RedirectResponse(f"/app/ai/tasks/{task['id']}", status_code=303)

    @app.get("/app/ai/tasks/{task_id}", response_class=HTMLResponse)
    def ai_task(request: Request, task_id: str) -> HTMLResponse:
        task = get_or_404("AI 任务", store.get_ai_task(task_id))
        revision = get_or_404("目录版本", store.get_revision(task["revision_id"]))
        connection = revision.get("connection") or store.get_connection(revision["connection_id"])
        contracts = [item for item in store.list_contracts(revision["id"]) if item["id"] in set(task["scope"])]
        result = store.get_ai_result_for_task(task_id)
        calls = store.list_ai_model_calls(task_id)
        needs_reconfirmation = app.state.ai.needs_reconfirmation(task)
        can_resume = (
            task["status"] in {"queued", "failed", "paused"} and not needs_reconfirmation
            and task["attempts"] < task["max_attempts"]
        ) or (
            task["status"] == "running" and task["lease_until"] < time.time()
            and task["attempts"] < task["max_attempts"]
        )
        return render(request, "ai_task.html", task=task, revision=revision, connection=connection,
                      contracts=contracts, result=result, calls=calls,
                      checkpoint=task.get("checkpoint") or {}, needs_reconfirmation=needs_reconfirmation,
                      can_resume=can_resume, config=app.state.ai.config_summary())

    @app.post("/app/ai/tasks/{task_id}/cancel")
    def ai_cancel(request: Request, task_id: str) -> Response:
        try:
            app.state.ai.cancel(task_id)
        except AiConfigError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return RedirectResponse(f"/app/ai/tasks/{task_id}", status_code=303)

    @app.post("/app/ai/tasks/{task_id}/resume")
    def ai_resume(request: Request, task_id: str, background: BackgroundTasks) -> Response:
        try:
            resumed = app.state.ai.resume(task_id)
        except AiTaskConflict as exc:
            return render(request, "error.html", status_code=409, title="不能继续", message=str(exc))
        except AiConfigError as exc:
            return render(request, "error.html", status_code=422, title="不能继续", message=str(exc))
        if resumed:
            background.add_task(app.state.ai.run, task_id)
        return RedirectResponse(f"/app/ai/tasks/{task_id}", status_code=303)

    @app.post("/app/ai/tasks/{task_id}/reconfirm")
    def ai_reconfirm(request: Request, task_id: str) -> Response:
        try:
            confirmation = app.state.ai.create_reconfirmation(task_id)
        except AiTaskConflict as exc:
            return render(request, "error.html", status_code=409, title="不需要重新确认", message=str(exc))
        except AiConfigError as exc:
            return render(request, "error.html", status_code=422, title="无法重新确认", message=str(exc))
        return RedirectResponse(f"/app/ai/confirm/{confirmation['id']}", status_code=303)

    @app.get("/app/ai/tasks/{task_id}/export")
    def ai_export(task_id: str) -> Response:
        result = get_or_404("AI 结果", store.get_ai_result_for_task(task_id))
        try:
            pack = build_pack(store, result["revision_id"], task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="pack source not found") from exc
        filename = f"tool-dock-pack-{result['revision_id']}.json"
        return Response(pack_json(pack), media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/app/catalogs/{revision_id}/pack", response_class=HTMLResponse)
    def pack_page(request: Request, revision_id: str, task_id: str = "") -> HTMLResponse:
        try:
            pack = build_pack(store, revision_id, task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="pack source not found") from exc
        return render(request, "pack.html", pack=pack, markdown=pack_markdown(pack))

    @app.get("/app/catalogs/{revision_id}/pack.json")
    def pack_download(revision_id: str, task_id: str = "") -> Response:
        try:
            pack = build_pack(store, revision_id, task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="pack source not found") from exc
        return Response(pack_json(pack), media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="tool-dock-pack-{revision_id}.json"'})

    @app.get("/app/catalogs/{revision_id}/pack.md")
    def pack_markdown_download(revision_id: str, task_id: str = "") -> Response:
        try:
            pack = build_pack(store, revision_id, task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="pack source not found") from exc
        return Response(pack_markdown(pack), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="tool-dock-pack-{revision_id}.md"'})

    @app.get("/app/settings", response_class=HTMLResponse)
    def settings(request: Request) -> HTMLResponse:
        return render(request, "settings.html", db_path=os.environ.get("TOOL_DOCK_DB", "data/tool_dock.db"))

    @app.get("/app/settings/ai", response_class=HTMLResponse)
    def ai_settings(request: Request) -> HTMLResponse:
        return render_ai_settings(request, notice="已保存" if request.query_params.get("saved") else "")

    @app.post("/app/settings/ai", response_class=HTMLResponse)
    async def ai_settings_save(request: Request) -> Response:
        form = await request.form()
        try:
            app.state.ai.save_config(str(form.get("base_url", "")), str(form.get("model", "")),
                                     str(form.get("api_key", "")))
        except AiConfigError as exc:
            return render_ai_settings(request, error=str(exc), status_code=422)
        return RedirectResponse("/app/settings/ai?saved=1", status_code=303)

    @app.post("/app/settings/ai/test", response_class=HTMLResponse)
    def ai_settings_test(request: Request) -> Response:
        try:
            notice = app.state.ai.test_connection()
        except AiConfigError as exc:
            return render_ai_settings(request, error=str(exc), status_code=422)
        return render_ai_settings(request, notice=notice)

    @app.post("/app/settings/ai/delete")
    def ai_settings_delete(request: Request) -> Response:
        app.state.ai.delete_config()
        return RedirectResponse("/app/settings/ai", status_code=303)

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
