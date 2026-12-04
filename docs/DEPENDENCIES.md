# 架构与依赖职责

0.3.0 runtime：

- Typer 提供 CLI 与退出码；FastAPI/Uvicorn/Jinja2 提供本机工作台；python-multipart 处理文件上传。
- jsonschema 用 Draft202012Validator 检查生成参数/响应 schema、MCP inputSchema/outputSchema 和表单输入；不自己用 if/else 假造验证。
- SQLAlchemy 2 + Alembic 保存连接、来源版本、工具契约、请求草稿、测试记录和 MCP 调用记录；SQLite 为单机首版，Windows 路径由 URL.create 处理。
- httpx 负责受控 HTTP 测试与 MCP Streamable HTTP 客户端（流式读取、超时、关闭环境代理、拒绝跟随重定向）；测试注入 MockTransport。
- PyYAML 仅使用 safe_load，并在入库前用 JSON 序列化拒绝别名环和非 JSON 值。
- Playwright 仅为 UI 证据开发依赖，不进 runtime。

分层：`domain` 纯转换/请求构建/MCP 规范化 → `ports` 只声明实际使用的方法 → `adapters` 实现文件、SQLite、HTTP、MCP HTTP → `app` 编排导入、HTTP 测试与 MCP 发现/调用 → `iface` 装配 Web/CLI。`domain`/`app` 不导入 FastAPI、SQLAlchemy 或模型 SDK。

边界：MCP 客户端是自写的有界 JSON-RPC 子集，不是完整 SDK；只支持 Streamable HTTP，不支持 stdio、OAuth 授权流或服务端推送订阅。当前没有 cryptography/BYOK 或模型调用；模型设置页只是边界说明。后续加入密钥加密与四项能力时，继续用端口隔离，不把业务 UI 接到任意 URL、任意命令或未登记工具。
