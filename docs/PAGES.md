# Tool Dock 页面合同

下列为完整 Web 页面合同。0.4.0 已实现 OpenAPI、MCP、AI 复核与接入包路径；四档真实截图由同一提交的 CI 生成。

| 页面 | 路径 | 本页主体/主动作 | 0.4.0 状态 |
| --- | --- | --- | --- |
| 产品入口 | / | 展示真实工具契约与调试产物，开始导入 | 已实现 |
| 工作区 | /app | 最近目录版本、未解决阻断、待续请求，继续具体对象 | 已实现 |
| 连接库 | /app/connections | 区分 OpenAPI 文档与 MCP 连接，筛选/新增 | 已实现 |
| 导入/连接 | /app/connections/new | 上传/粘贴有界文档或明确 MCP HTTP 地址，预览范围 | 已实现（文档） |
| MCP 接入 | /app/mcp/new | 填写 Streamable HTTP 端点，发现 initialize/tools-list | 已实现 |
| MCP 服务详情 | /app/mcp/{id} | 服务信息、工具目录、发现版本、刷新 | 已实现 |
| MCP 工具详情 | /app/mcp/contracts/{id} | input/outputSchema、副作用、调用历史 | 已实现 |
| MCP 调用 | /app/mcp/contracts/{id}/call | 参数 JSON、schema 校验、预览、确认后 tools/call | 已实现 |
| MCP 结果 | /app/mcp/calls/{id} | 参数哈希、结果、outputSchema 校验、错误 | 已实现 |
| 连接详情 | /app/connections/{id} | 版本时间线、来源、发现记录、更新 | 已实现 |
| 工具目录 | /app/catalogs/{revision} | 名称/方法/认证/副作用/校验状态与 AI 复核入口 | 已实现 |
| 契约详情 | /app/contracts/{id} | schema 树、参数位置、来源 pointer、阻断解释 | 已实现 |
| 请求构建 | /app/contracts/{id}/request | 按 schema 填写字段，分开路径/查询/headers/body | 已实现 |
| 执行前预览 | /app/requests/{id}/preview | 核对最终地址、方法、版本、参数、凭据用途和副作用 | 已实现 |
| 测试结果 | /app/runs/{id} | 请求/响应、状态/耗时、schema 校验、业务待核实项 | 已实现 |
| AI 复核列表 | /app/ai | 任务状态、模型调用/尝试计数，新建或回访 | 已实现 |
| 新建 AI 复核 | /app/ai/new | 选择版本、目标与工具范围，进入确认 | 已实现 |
| 范围确认 | /app/ai/confirm/{id} | 绑定版本/schema/工具/配置指纹后创建任务 | 已实现 |
| 任务详情 | /app/ai/tasks/{id} | 规划轨迹、只读观察、判断/解释/生成、取消/恢复/重新确认 | 已实现 |
| 接入包 | /app/catalogs/{revision}/pack | 源哈希、真实测试/MCP 证据、模型复核、待核实项；JSON/Markdown 下载 | 已实现 |
| 个人主页 | /app/me | 本机显示名、待续工作、本人设置 | 已实现 |
| 偏好 | /app/settings | 默认目录/编辑视图/导出偏好与本机数据位置 | 已实现（本机数据） |
| 模型设置 | /app/settings/ai | BYOK 加密/替换/删除/主动测试，已保存与已验证分开 | 已实现 |
| 帮助 | /help | 导入支持范围、连接错误、恢复与作者联系 | 已实现 |

目录使用结构化表格与工具行；参数使用字段编辑器和 schema 树；响应使用代码阅读器与逐字段错误。不能将所有页做成同一张万能表单。

每条路由需可直接访问、刷新、回到上级；不存在对象 404、旧版本/冲突保留输入。手机分步围绕当前工具保持上下文，桌面和手机均显示版本/状态/下一步。四档真实 UI 证据在同提交 CI 生成，概念图不算运行截图。

## 0.5 focus addition

`/app/catalogs/{revision}/readiness`: current-version per-tool HTTP/MCP evidence board with server-side search and state filters. `/readiness.json` exports the exact same summary; linked from workspace, catalog and MCP service. No request or model call is made by viewing/exporting.
