# 原始资料与借鉴边界

研究日期 2026-12-04。只研究协议和机制，所有本仓业务实现原创；没有 fork、复制上游业务源码或导入其历史。原始核对快照存于 D:/agent-portfolio/reviews/tool-dock-start-20261204。

1. [OpenAPI 3.1.1](https://spec.openapis.org/oas/v3.1.1.html)：本阶段明确选定的输入版本系列，不宣称它是最新版。
2. [OAI/OpenAPI-Specification](https://github.com/OAI/OpenAPI-Specification/blob/4f86429f134f7e48b6351563549b4502fc69de52/versions/3.1.1.md)，提交 `4f86429f134f7e48b6351563549b4502fc69de52`，仓级 Apache-2.0。读取 Operation/Parameter/Reference 机制，确定同位置同名参数覆盖、原始来源 pointer 与不支持项显式报告。没有复制文档大段正文。
3. [MCP Tools 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)：工具 name/inputSchema、tools/list、tools/call、分页与用户确认是本产品接口设计的参考版本；静态清单不等同于运行 MCP 服务。
4. [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk/blob/77001c96f9507be0f4d009b83210a384a5e08bda/src/mcp/client/session.py)，提交 `77001c96f9507be0f4d009b83210a384a5e08bda`，仓级 MIT。研究 `list_tools` 与 `call_tool` 的客户端边界；当前基础未依赖/复制该客户端，在线连接由后续版本按实际协议和测试接续。

许可证为研究时 GitHub 仓级元数据记录，正式引入依赖时另随锁定版本记录。不得把阅读标准与参考实现写成“已验证所有兼容性”。
