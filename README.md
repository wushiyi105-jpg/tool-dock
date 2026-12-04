# Tool Dock

把接口说明变成有来源、可核对、可交接的模型工具契约。

**当前为 0.1.0.dev0 原创构建基础：已写入静态契约编译与 CLI；Web、持久化、真实 MCP 客户端、HTTP 调试与四项模型能力待实现。** CI 状态见 [BUILD_STATUS](docs/BUILD_STATUS.md)，尚未最终验收。

## 功能特性

- 读取有界的 OpenAPI 3.1.x JSON，整理参数、JSON 请求体、来源 JSON Pointer 和认证声明。
- path/query/header/cookie 参数保留各自分组；operation 参数可以覆盖 path 级同名参数。
- 检查生成的 JSON Schema、路径占位参数、命名冲突、局部引用与不支持的结构。
- 导出核对目录或 MCP tools/list 形状的工具定义；阻断问题存在时拒绝输出“可接入”清单。

本阶段不发送 HTTP、不调用模型、不启动 MCP 服务，不是完整 OpenAPI 语义验证器。循环引用、带 siblings 的引用、远程引用及非 JSON body 显式报告，不能悄悄裁掉后声称完整支持。

## 快速开始

```bash
uv sync --locked --extra dev
uv run tool-dock inspect examples/order-api.json
uv run tool-dock inspect examples/order-api.json --format mcp --output tools.json
```

CLI：0 成功；1 输入/契约阻断；2 参数错误。`catalog` 输出可保留有效操作和逐项错误；`mcp` 在仍有阻断项时拒绝导出。

## 为什么不用通用大模型直接问

参数的 required、位置、引用与操作版本应从实际文档解析并验证。大模型可解释风险、生成契约说明和测试场景，但不能替代这些事实，也不能把有错误的 schema 直接包装成能接入的工具。

## 适用场景

准备把订单、库存等已有 API 接到智能体的开发者，先核对源文档与工具参数；当前 CLI 可离线核对支持子集，完整工作台按 [产品任务](docs/PRODUCT_BRIEF.md) 接续。

## Roadmap

契约持久化与专属工作台 → 请求预览/受控 mock 调试 → MCP 目录接入与导出 → BYOK 模型判断/解释/生成/反馈规划 → 真实四档页面与端到端证据。不得将路线图当成已实现能力。

## FAQ

**会访问文档里的服务器或引用地址吗？** 当前编译器不会访问网络；远程 `$ref` 是阻断项。

**导出就是 MCP 服务吗？** 当前导出工具定义清单，尚未实现 MCP 连接与运行服务。

**为什么只支持一个子集？** 本阶段优先保证支持范围可追溯。遇到无法忠实转换的结构会保留错误，后续按实际用例扩展。

## 工作原理

```mermaid
flowchart LR
  CLI[CLI] --> Service[CatalogService]
  Service --> Port[SpecReader port]
  Port --> Reader[Bounded JSON reader]
  Service --> Compiler[Pure contract compiler]
  Compiler --> Catalog[Operations and source issues]
  Catalog --> Manifest[MCP tool definitions]
```

## 作者

罗之之 · 15071889700 · GitHub [wushiyi105-jpg](https://github.com/wushiyi105-jpg)。MIT。历史作者配对保持不变。
