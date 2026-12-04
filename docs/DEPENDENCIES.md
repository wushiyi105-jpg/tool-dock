# 架构与依赖职责

0.4.0 runtime：

- Typer 提供 CLI 与退出码；FastAPI/Uvicorn/Jinja2 提供本机工作台；python-multipart 处理文件上传。
- jsonschema 用 Draft202012Validator 检查生成参数/响应 schema、MCP inputSchema/outputSchema、表单输入和请求草稿；不自己用 if/else 假造验证。
- SQLAlchemy 2 + Alembic 保存连接、来源版本、工具契约、请求草稿、测试记录、MCP 调用记录、BYOK 配置、AI 确认/任务/结果/模型调用；SQLite 为单机首版，Windows 路径由 URL.create 处理。
- httpx 负责受控 HTTP 测试、MCP Streamable HTTP 客户端和 Chat Completions 适配器（超时、关闭环境代理、拒绝跟随重定向）；测试注入 MockTransport，CI 使用确定性模拟模型。
- cryptography/Fernet 加密 BYOK Key；密文落库，密钥文件与数据库同目录，可用 `TOOL_DOCK_SECRET_KEY` 覆盖。
- PyYAML 仅使用 safe_load，并在入库前用 JSON 序列化拒绝别名环和非 JSON 值。
- Playwright 仅为 UI 证据开发依赖，不进 runtime。

分层：`domain` 纯转换/请求构建/MCP 规范化/AI 输出归一化 → `ports` 只声明实际使用的方法 → `adapters` 实现文件、SQLite、HTTP、MCP HTTP、模型 HTTP、密钥加密 → `app` 编排导入、HTTP 测试、MCP 发现/调用、确认任务、四项能力与接入包 → `iface` 装配 Web/CLI。`domain`/`app` 不导入 FastAPI、SQLAlchemy 或模型 SDK。

边界：MCP 客户端是自写的有界 JSON-RPC 子集，不是完整 SDK；只支持 Streamable HTTP，不支持 stdio、OAuth 授权流或服务端推送订阅。模型只支持 Chat Completions 兼容协议；模型只读已确认范围，不自动发送真实 HTTP/MCP 请求，不理解密文或业务凭据。接入包是本地 JSON/Markdown 文件，不是发布服务。
