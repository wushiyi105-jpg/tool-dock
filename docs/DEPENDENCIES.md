# 架构与依赖职责

当前 runtime：Typer 提供标准 CLI/退出码；jsonschema 使用 Draft202012Validator 检查生成参数 schema，并在行为测试中验证样例输入。标准库没有对应 JSON Schema 验证器；不自己用 if/else 假造完整验证。开发依赖 pytest/Ruff；uv.lock 锁定解析结果。

当前分层：domain/catalog 纯转换 → ports/SpecReader → adapters/JsonSpecReader → app/CatalogService → iface/CLI 装配。核心不访问网络、不读任意引用文件、不调用模型。

Web 阶段沿项目标准加入 FastAPI/Uvicorn/Jinja2、SQLAlchemy/Alembic、httpx、cryptography 以及安全 YAML 读取依赖；每项新增时写用途和锁版本。MCP HTTP 客户端优先评估官方 SDK 的协议与分页实现，选择实际适用的版本，不导入上游业务代码。不要在没有实际 Web/模型入口时先宣称依赖齐全即产品完成。

共享范围限于明确的账户/密钥/确认/租约机制，实际实现先核对行为证据；工具契约、参数构建、业务检查、UI 与产物按 Tool Dock 原创。引用事实层不依赖模型；模型通过 ports 与版本化工具执行器接入。源输入、传输、模型、数据库和应用任务分别有端口，具体装配在 iface。
