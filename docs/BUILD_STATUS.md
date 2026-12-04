# Build status

版本 0.2.0.dev0。状态：版本化目录、schema 详情、schema 驱动请求构建、执行前预览、受控 HTTP 测试与响应校验已写入；代码提交 `eeb47883f52f54629c5b615ad2bd3275cc478771`，测试修正提交 `5bbad2affe362c4aaf3dd63b5e4a1ebd330248e3`，CI [47293927831](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47293927831) 三 job 全绿，Python 3.10/3.12 各 `39 passed`、0 失败（核心 12 + 新增 27）。不是整款完成或验收通过。

## 当前实现

- OpenAPI 3.1 JSON 或安全 YAML 子集读取，2 MiB 限制，拒绝符号链接。
- 参数位置分组、operation 覆盖、路径必填、JSON 请求体、本地引用展开与循环/远程/引用 siblings 阻断。
- 2xx application/json 响应 schema 编译；副作用按显式扩展或 HTTP 方法推断并标明来源。
- 生成 input schema 检查、来源 pointer、认证声明、命名冲突和逐项错误目录。
- SQLite/Alembic 保存连接、来源版本、工具契约、请求草稿与测试记录；同来源哈希去重，旧版本可回访。
- FastAPI/Jinja 工作台：入口、工作区、连接库、导入、连接详情、工具目录、契约详情、请求构建、执行前预览、测试结果、个人主页、设置和帮助。
- 字段由真实 schema 驱动：路径/查询/请求头/Cookie/body 分组，标量字段编辑器，复杂对象 JSON 编辑，字段级错误。
- 受控 HTTP 测试：本机/私有/链路本地目标守卫，凭据临时使用且遮蔽落盘，响应 256 KiB 截断，响应 JSON schema 校验。
- 真实 1280/768/390/360 页面截图脚本与 CI UI job。

## 边界

- 没有真实第三方模型 Key、真实模型质量、真实用户试用或整款验收。
- MCP 在线目录发现、stdio 服务、BYOK 判断/解释/生成/规划、接入包导出尚未实现。
- CLI 的 MCP tools/list 形状不是在线 MCP 服务；HTTP 200 不等于业务正确。
- 本机单用户、默认 localhost；公网团队模式需要另补认证与隔离。

## 验证

- 本地只做了静态检查、迁移空库、导入/目录/请求/执行冒烟和真实 Chromium 四档截图，未运行项目 pytest；正式以 GitHub Actions 为准。
- CI 会跑 Python 3.10/3.12 的 Ruff、空库 Alembic、pytest、CLI 导出，以及独立 UI job 的 mock API + 真实 Uvicorn/Playwright。
- 0.2.0.dev0 的 CI [47293927831](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47293927831)：`contracts (3.10)`、`contracts (3.12)` 各 `39 passed`，`ui-evidence` success；前一版 CI `47293663118` 的 3 个失败已由测试改为注入 DNS、回环地址构造，不再依赖公网域名解析。
- UI job 用真实 mock API、真实 Uvicorn 和 Playwright 跑 7 个页面 × 1280/768/390/360，共 28 张截图；只证明页面可达、无横向溢出、无 pageerror，不等同业务正确或验收通过。

## 历史基础

- 0.1.0 基础提交 `30475a1cd6959f588b8b8a7ff68a985a35e9e4fe`，CI [47291129599](https://github.com/wushiyi105-jpg/tool-dock/actions/runs/47291129599) 两 job success。
