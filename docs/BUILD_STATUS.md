# Build status

## Focus candidate 0.5.0.dev0

Codex-owned follow-up on accepted 4257e19; existing acceptance is retained as baseline. The evidence board, export and regression evidence are implemented on codex/product-focus-20261205; final CI identity is recorded in the portfolio focus review. No real provider key or local project test is used.


版本 0.4.0.dev0。状态：在 0.3.0 的版本化目录、受控 HTTP 测试与 MCP 在线发现/调用之上，新增 BYOK 模型设置、判断/解释/生成/规划四项模型能力、确认/租约/预算/恢复与带来源的接入包导出；证据提交 `5601cc0` 的远端 CI `47315145293` 三 job 成功。不是整款完成或验收通过。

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
- BYOK 模型设置：Chat Completions 兼容地址、模型名和 Key；Key 以 Fernet 加密落库，只显示掩码；配置指纹绑定确认页与任务，配置变化后暂停并重新确认。
- 四项模型能力：判断接入缺口、解释字段/响应、生成智能体工具描述/接入说明/回归场景、规划只读工具调用；只读工具限定确认范围，工具错误作为 observation 反馈规划器。
- R1/R1a 范围闭包：`resolve_pointer` 必须绑定已确认契约；闭包遍历使用未经展示截断的原始节点，较大 operation/组件仍能发现 `$ref` 传递依赖；仅在工具输出边界裁剪。超过 64 个节点明确报“范围不完整”，不声称完整闭包。
- 模型任务：确认记录、owner 租约、逐请求 attempt（失败也记账）、8 次调用预算、600 秒总截止、取消、失败/暂停恢复和唯一结果记录。
- 接入包：JSON/Markdown 导出源版本哈希、schema 哈希、真实 HTTP/MCP 证据、模型复核和待核实项；不导出凭据或请求头。
- 真实 1280/768/390/360 页面截图脚本与 CI UI job。

## 边界

- 没有真实第三方模型 Key、真实模型质量、真实用户试用或整款验收。
- MCP stdio 服务、OAuth 授权流、工具列表变更订阅、服务端推送订阅尚未实现。
- 模型只支持 Chat Completions 兼容协议；没有跨供应商自动路由、真实模型质量评估或成本预测。
- 模型只读已确认范围，不自动发送真实 HTTP/MCP 请求；接入包是本地导出，不含凭据，也没有 tag/Release。
- MCP 只支持 Streamable HTTP 的单次 JSON-RPC 交换；SSE 只解析与当前请求匹配的响应，不实现服务端推送订阅。
- CLI 的 MCP tools/list 形状不是在线 MCP 服务；HTTP 200 与 outputSchema 通过都不等于业务正确。
- 本机单用户、默认 localhost；公网团队模式需要另补认证与隔离。

## 验证

- 本地只做了静态检查、迁移空库、导入/目录/请求/执行冒烟和真实 Chromium 四档截图，未运行项目 pytest；正式以 GitHub Actions 为准。
- CI 会跑 Python 3.10/3.12 的 Ruff、空库 Alembic、pytest、CLI 导出，以及独立 UI job 的 mock API + 真实 Uvicorn/Playwright。
- 0.2.0.dev0 的 CI [47293927831](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47293927831)：`contracts (3.10)`、`contracts (3.12)` 各 `39 passed`，`ui-evidence` success；前一版 CI `47293663118` 的 3 个失败已由测试改为注入 DNS、回环地址构造，不再依赖公网域名解析。
- 0.2.0 的 UI job 用真实 mock API、真实 Uvicorn 和 Playwright 跑 7 个页面 × 1280/768/390/360，共 28 张截图。
- 0.3.0.dev0 新增 `tests/test_mcp.py`，覆盖分页发现、版本去重、JSON/SSE、参数校验、工具错误、重定向拒绝、非法 schema 和 Web 预览确认执行；本地只做静态检查、空库迁移、mock Web 冒烟和四档截图。
- 0.3.0.dev0 的 CI [47298893258](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47298893258)：`contracts (3.10)`、`contracts (3.12)` 各 `45 passed`，`ui-evidence` success。前一版 CI `47298573933` 唯一失败是测试断言未考虑 Jinja 自动转义，页面本身 200；已改为断言渲染后的参数值，产品代码未动。
- 0.3.0 的 UI job 覆盖 11 个页面 × 四档，共 44 张；只证明页面可达、无横向溢出、无 pageerror，不等同业务正确或验收通过。
- 0.4.0.dev0 新增 `tests/test_ai.py`，覆盖 BYOK 加密/掩码、配置变化拒绝旧确认、四项能力与证据、工具错误改选动作、预算耗尽、配置变化暂停与重新确认、取消和 Web 导出流程；本地只做静态检查、空库迁移、mock Web/服务冒烟和四档截图。
- 0.4.0.dev0 的 CI [47302355888](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47302355888)：`contracts (3.10)`、`contracts (3.12)` 各 `53 passed`，`ui-evidence` success。
- 0.4.0 的 UI job 覆盖 16 个页面 × 四档，共 64 张；只证明页面可达、无横向溢出、无 pageerror，不等同业务正确或验收通过。

## 历史基础

- 0.1.0 基础提交 `30475a1cd6959f588b8b8a7ff68a985a35e9e4fe`，CI [47291129599](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47291129599) 两 job success。

