# 架构与依赖职责

0.2.0 runtime：

- Typer 提供 CLI 与退出码；FastAPI/Uvicorn/Jinja2 提供本机工作台；python-multipart 处理文件上传。
- jsonschema 用 Draft202012Validator 检查生成参数/响应 schema 和表单输入；不自己用 if/else 假造验证。
- SQLAlchemy 2 + Alembic 保存连接、来源版本、工具契约、请求草稿和测试记录；SQLite 为单机首版，Windows 路径由 URL.create 处理。
- httpx 负责受控 HTTP 测试（流式读取、超时、关闭环境代理）；测试注入 MockTransport。
- PyYAML 仅使用 safe_load，并在入库前用 JSON 序列化拒绝别名环和非 JSON 值。
- Playwright 仅为 UI 证据开发依赖，不进 runtime。

分层：`domain` 纯转换/请求构建 → `ports` 只声明实际使用的方法 → `adapters` 实现文件、SQLite、httpx → `app` 编排导入与测试 → `iface` 装配 Web/CLI。`domain`/`app` 不导入 FastAPI、SQLAlchemy 或模型 SDK。

边界：当前没有 cryptography/BYOK、MCP 客户端或模型调用；模型设置页只是边界说明。后续加入密钥加密、MCP 协议和四项能力时，继续用端口隔离，不把业务 UI 接到任意 URL、任意命令或未登记工具。源输入、传输、模型、数据库和应用任务分别有端口，具体装配在 iface。
