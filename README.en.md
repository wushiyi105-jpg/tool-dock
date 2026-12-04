# Tool Dock

Traceable API contracts for model tools. Current version: **0.1.0.dev0 development foundation**.

The original compiler reads bounded OpenAPI 3.1 JSON, groups input parameters, checks generated JSON Schema and produces source-linked catalogs or MCP tool definitions. Blocking issues prevent ready-manifest export. It does not call APIs, models or MCP servers.

```bash
uv sync --locked --extra dev
uv run tool-dock inspect examples/order-api.json --format mcp --output tools.json
```

The Web workbench, persistence, live MCP client, request testing and all four model abilities remain to be built. Read docs/BUILD_STATUS.md and docs/PRODUCT_BRIEF.md before continuing. CI uses deterministic local fixtures and no real keys.

Author: Luo Zhizhi / 罗之之 · 15071889700 · [wushiyi105-jpg](https://github.com/wushiyi105-jpg). MIT.
