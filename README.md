# Tool Dock

把接口说明变成有来源、可核对、可交接的模型工具契约。

**当前为 0.3.0.dev0 可运行工作台：版本化目录、schema 详情、schema 驱动请求构建、执行前预览、受控 HTTP 测试与响应校验已接通；MCP Streamable HTTP 的 initialize/tools-list/tools-call 已接入并有独立调用记录。四项模型能力和接入包导出仍在后续阶段。**

## 功能特性

- 读取有界的 OpenAPI 3.1.x JSON 或安全 YAML，保留参数、JSON 请求体、2xx JSON 响应 schema、来源 pointer 和认证声明。
- path/query/header/cookie 参数保留各自分组；operation 参数可以覆盖 path 级同名参数。
- 检查生成参数 schema、路径占位参数、命名冲突、局部引用与不支持的结构；阻断项留在目录中，不悄悄丢弃。
- SQLite 保存连接、版本、工具契约、请求草稿和测试记录；同一来源哈希不重复建版本，旧版本可回访。
- Web 工作台按真实 schema 生成字段编辑器，路径、查询、请求头、Cookie 与 body 分开；复杂对象提供 JSON 编辑。
- 执行前预览最终地址、版本、参数、凭据用途和副作用；写入/删除操作必须显式确认。
- 受控 HTTP 测试保存遮蔽后的请求头、请求体、状态码、耗时、响应头、响应体与响应 schema 校验。
- MCP Streamable HTTP 客户端只执行 initialize、notifications/initialized、tools/list 和明确的 tools/call；支持 JSON 与 SSE 响应、分页、会话头、超时、重定向拒绝和 512 KiB 截断。
- MCP 工具按 inputSchema 校验参数，先预览再确认；结果优先校验 outputSchema 的 structuredContent，调用记录不保存原始凭据。
- 默认拒绝本机/私有网段和云元数据地址；仅在显式开启本地测试时允许回环地址。

## 快速开始

```bash
uv sync --locked --extra dev
uv run tool-dock init-db
uv run tool-dock serve --port 8050
```

打开 <http://127.0.0.1:8050>。导入 `examples/order-api.json` 时填写一个真实可访问的基础地址。

本地 mock 调试：

```bash
uv run python scripts/mock_api.py
# 另开终端
TOOL_DOCK_ALLOW_LOCAL_TEST=1 uv run tool-dock serve --port 8050
```

把示例基础地址设为 `http://127.0.0.1:8765/v1`。只应在自建 mock 上开启 `TOOL_DOCK_ALLOW_LOCAL_TEST`。

同一 mock 也提供 `http://127.0.0.1:8765/mcp` 的 MCP Streamable HTTP 端点。打开「MCP 服务」→「接入 MCP 服务」，填写该地址即可发现 `echo_message` 与 `append_note`；调用必须经过参数校验、预览和勾选确认。

CLI：

```bash
uv run tool-dock inspect examples/order-api.json
uv run tool-dock inspect examples/order-api.json --format mcp --output tools.json
```

`inspect` 仍是静态检查：0 成功；1 输入/契约阻断；2 参数错误。`mcp` 在仍有阻断项时拒绝导出。

## 当前边界

- CLI 导出 MCP tools/list 形状的 JSON；在线 MCP 服务通过 Web 工作台接入，CLI 不负责在线发现。
- HTTP 200 不等于业务正确；响应 schema 与 MCP outputSchema 校验只覆盖已声明结构。
- MCP 工具名、inputSchema、outputSchema 不合法会拒绝整次发现；annotations 只是服务端声明，不能替代确认。
- 当前没有 BYOK 模型设置、判断/解释/生成/规划或接入包导出，页面不会显示假开关。
- 本机单用户、默认 localhost；公网团队模式需要另补认证与隔离。
- 真实模型 Key、真实用户试用为 0；开发与 CI 只使用自建 mock。

## 架构

```mermaid
flowchart LR
  Web[FastAPI / Jinja] --> App[应用服务]
  CLI[Typer CLI] --> App
  App --> Domain[纯转换与请求构建]
  App --> Store[SQLite repository]
  Store --> DB[(SQLite + Alembic)]
  App --> HTTP[httpx transport]
```

- `domain/catalog.py`：纯契约编译与来源检查。
- `domain/requests.py`：schema 驱动表单解析、校验、URL/headers/body 构建与目标地址守卫。
- `domain/mcp.py`：MCP 工具规范化、参数/结果校验与 SSE 事件解析。
- `adapters/mcp_http.py`：有界 Streamable HTTP JSON-RPC 客户端。
- `app/importer.py`：版本化导入与哈希去重。
- `app/mcp.py`：MCP 发现、版本保存与受控调用。
- `app/runs.py`：受控 HTTP 发送、响应截断/遮蔽与 schema 校验。
- `adapters/`：文件、SQLite、httpx。
- `iface/web.py`、`iface/cli.py`：装配与路由。

## 数据与迁移

默认数据库 `data/tool_dock.db`。Alembic 从空库建到当前版本：

```bash
TOOL_DOCK_DB=data/tool_dock.db uv run alembic upgrade head
```

开发首启也会幂等建表；正式升级使用 Alembic。原始凭据不写入草稿、测试记录或导出。

## 作者

罗之之 · 15071889700 · GitHub [wushiyi105-jpg](https://github.com/wushiyi105-jpg)。MIT。历史作者配对保持不变。
