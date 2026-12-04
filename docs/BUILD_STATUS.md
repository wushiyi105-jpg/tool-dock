# Build status

版本 0.1.0.dev0。状态：原创 CLI/契约编译基础已写入，远端 CI 待核；不是整款完成或验收通过。

## 当前实现

- OpenAPI 3.1 JSON 子集读取，2 MiB 限制，跳过符号链接。
- 参数位置分组、operation 覆盖、路径必填、JSON 请求体、本地引用展开与循环/远程/引用 siblings 阻断。
- 生成 input schema 检查、来源 pointer、认证声明、命名冲突和逐项错误目录。
- catalog 与 MCP tools/list 形状定义清单导出；阻断项存在时拒绝输出可接入 manifest。
- 订单种子和契约/CLI 行为测试；远端 Python 3.10/3.12 CI 配置已写，尚未核对运行结果。

## 待豆包接续

按 PRODUCT_BRIEF/PAGES/AI_CAPABILITIES 实现持久化、多页专属工作台、请求构建与受控 HTTP 测试、MCP HTTP 连接、BYOK 四项模型能力和可恢复任务，以及真实四档页面、编辑回访与导出成品。

先保存版本化目录和 schema 详情页，把现有编译器接到业务层；不要把工作台变成粘贴 JSON 的单页。CLI 输出不当作真实远端测试，MCP 定义清单不当作在线服务。组交付时统一发布完整版本与证据，保留用户仓和固定署名。

当前没有 Web、模型、运行服务、真实页面截图、真实 Key 或用户试用。没有运行本地项目测试；CI 运行结果核实后更新本文件。
