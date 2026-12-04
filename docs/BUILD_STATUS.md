# Build status

版本 0.3.0.dev0。状态：在 0.2.0 的版本化目录、schema 详情、请求构建、预览、受控 HTTP 测试与响应校验之上，新增 MCP Streamable HTTP 的 initialize、tools/list、tools/call、版本化发现与独立调用记录；远端 CI 结果待本次提交后核对。不是整款完成或验收通过。

## 当前实现

- OpenAPI 3.1 JSON 或安全 YAML 子集读取，2 MiB 限制，拒绝符号链接。
- 参数位置分组、operation 覆盖、路径必填、JSON 请求体、本地引用展开与循环/远程/引用 siblings 阻断。
- 2xx application/json 响应 schema 编译；副作用按显式扩展或 HTTP 方法推断并标明来源。
- 生成 input schema 检查、来源 pointer、认证声明、命名冲突和逐项错误目录。
- SQLite/Alembic 保存连接、来源版本、工具契约、请求草稿、测试记录与 MCP 调用记录；同来源哈希去重，旧版本可回访。
- FastAPI/Jinja 工作台：入口、工作区、连接库、导入、连接详情、工具目录、契约详情、请求构建、执行前预览、测试结果、个人主页、设置和帮助。
- 字段由真实 schema 驱动：路径/查询/请求头/Cookie/body 分组，标量字段编辑器，复杂对象 JSON 编辑，字段级错误。
- 受控 HTTP 测试：本机/私有/链路本地目标守卫，凭据临时使用且遮蔽落盘，响应 256 KiB 截断，响应 JSON schema 校验。
- MCP Streamable HTTP 客户端：JSON/SSE 解码、会话头、分页 tools/list、重定向拒绝、10 秒默认超时、512 KiB 截断。
- MCP 工具发现：工具名/inputSchema/outputSchema 校验，annotations 推断副作用并保留来源；连接与发现清单版本化，同哈希去重。
- MCP 受控调用：参数按 inputSchema 校验，预览页绑定参数哈希，勾选确认后才发 tools/call；结果校验 outputSchema，凭据不落库。
- FastAPI/Jinja 工作台新增 MCP 服务、工具、参数预览、确认执行与调用结果页面。
- 真实 1280/768/390/360 页面截图脚本与 CI UI job。

## 边界

- 没有真实第三方模型 Key、真实模型质量、真实用户试用或整款验收。
- MCP stdio 服务、OAuth 授权流、工具列表变更订阅、BYOK 判断/解释/生成/规划、接入包导出尚未实现。
- MCP 只支持 Streamable HTTP 的单次 JSON-RPC 交换；SSE 只解析与当前请求匹配的响应，不实现服务端推送订阅。
- CLI 的 MCP tools/list 形状不是在线 MCP 服务；HTTP 200 与 outputSchema 通过都不等于业务正确。
- 本机单用户、默认 localhost；公网团队模式需要另补认证与隔离。

## 验证

- 本地只做了静态检查、迁移空库、导入/目录/请求/执行冒烟和真实 Chromium 四档截图，未运行项目 pytest；正式以 GitHub Actions 为准。
- CI 会跑 Python 3.10/3.12 的 Ruff、空库 Alembic、pytest、CLI 导出，以及独立 UI job 的 mock API + 真实 Uvicorn/Playwright。
- 0.2.0.dev0 的 CI [47293927831](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47293927831)：`contracts (3.10)`、`contracts (3.12)` 各 `39 passed`，`ui-evidence` success；前一版 CI `47293663118` 的 3 个失败已由测试改为注入 DNS、回环地址构造，不再依赖公网域名解析。
- 0.2.0 的 UI job 用真实 mock API、真实 Uvicorn 和 Playwright 跑 7 个页面 × 1280/768/390/360，共 28 张截图。
- 0.3.0.dev0 新增 `tests/test_mcp.py`，覆盖分页发现、版本去重、JSON/SSE、参数校验、工具错误、重定向拒绝、非法 schema 和 Web 预览确认执行；本地只做静态检查、空库迁移、mock Web 冒烟和四档截图，正式以本次远端 CI 为准。
- 0.3.0 的 UI job 预计覆盖 11 个页面 × 四档，共 44 张；只证明页面可达、无横向溢出、无 pageerror，不等同业务正确或验收通过。

## 历史基础

- 0.1.0 基础提交 `30475a1cd6959f588b8b8a7ff68a985a35e9e4fe`，CI [47291129599](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47291129599) 两 job success。
