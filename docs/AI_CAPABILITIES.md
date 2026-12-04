# 四项模型能力及执行合同

> 0.4.0.dev0 状态：已接入 BYOK、判断、解释、生成、规划和接入包导出。仍不声称真实模型质量、真实第三方业务正确或整款验收通过。

统一业务任务：将某份订单 API/MCP 工具目录接成可供智能体使用的工具集合，交带来源与真实测试证据的接入包。提取字段只是辅助，静态编译器输出不能冒充模型判断。

| 能力 | 模型要做什么 | 可核对结果 |
| --- | --- | --- |
| 判断 | 根据实际 schema/认证/测试，判断契约缺口、副作用、输入歧义与接入优先级 | 逐项理由、源版本/pointer、测试证据与不确定性 |
| 解释 | 解释为何某字段必填、转换为什么受阻、某响应为什么未达预期 | 可点击回到 schema/真实响应的位置，不编造已执行结果 |
| 生成 | 生成工具描述、参数提示、请求样例、接入说明与回归场景 | 结构化校验、可编辑/保存/回访/导出，保留待核实项 |
| 规划 | 观察解析/校验/测试返回后决定查字段、补样例、读取响应、修订或停止 | 多步动作/参数/返回/错误轨迹；不同观察导致不同后续动作 |

登记工具：`list_contracts`、`read_schema`、`resolve_pointer`、`validate_arguments`、`read_test_run`、`read_mcp_call`、`compare_contract_versions`、`draft_request`、`finish`。全部只读；真实发送请求仍是独立的预览 + 人工确认入口。

## 已实现的绑定与执行合同

- BYOK：`ai_configs` 只保存地址、模型名、Fernet 密文和掩码 hint；密钥文件与数据库同目录，可用 `TOOL_DOCK_SECRET_KEY` 覆盖；页面不回显明文。
- 确认绑定：确认记录绑定目录版本、所选 contract id、expires_at 与配置指纹（地址 + 模型名 + 密文）；配置变化后旧确认 409，任务停在 `paused`，必须重新确认。
- owner 租约：任务执行前原子占用租约；租约失效、取消请求或配置变化时不发新的模型请求。
- 预算与截止：单任务默认 8 次模型调用、600 秒总截止；`reserve_ai_model_attempt` 在租约内原子检查和计数；超预算/截止记 `failed`。
- 逐请求 attempt：每次模型调用无论成功或失败都写 `ai_model_calls`，含 capability、耗时、错误和成功标记；失败也计费。
- 取消与恢复：`cancel_requested` 在调用前检查；失败/暂停/租约过期的任务可在尝试次数内恢复，检查点保留已完成阶段。
- 幂等结果：`ai_results.task_id` 唯一；重复执行不会重复生成结果。
- 证据边界：模型结果、静态 schema、真实 HTTP 测试、MCP 调用记录分表保存；接入包同时携带四类来源和待核实项。
- 凭据隔离：模型上下文只含 schema、来源指针、测试摘要和 MCP 调用记录；Authorization/Cookie/X-API-Key 不进入上下文或接入包。

## 接入包

`app/pack.py` 生成 `tool-dock-pack/1`：

- 目录版本、源 SHA-256、schema SHA-256、来源 pointer、静态阻断项；
- 该版本下的真实 HTTP 测试（状态码、校验、错误、URL、耗时）和 MCP 调用（result_state、参数哈希、validation）；
- 模型复核（判断、解释、生成、规划轨迹、逐次模型调用）和统一待核实项；
- 边界声明；不包含请求头、API Key 或数据库凭据。

导出入口：`/app/ai/tasks/{id}/export`、`/app/catalogs/{id}/pack.json`、`/app/catalogs/{id}/pack.md`，以及 `tool-dock export-pack`。

## 仍未实现

- 真实供应商 Key、真实模型质量评估、跨供应商自动路由。
- MCP stdio、OAuth 授权流、服务端推送订阅。
- 多人认证、公网团队隔离、tag/Release/第三方验收。

CI 使用确定性模拟模型接真实本地 mock API/MCP，不请求真实供应商；模型适配器仍通过真实 HTTP 客户端组装请求，测试不会绕开提示词与请求结构。
