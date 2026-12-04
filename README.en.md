# Tool Dock

Traceable API contracts for model tools. Current version: **0.2.0.dev0 runnable workbench**.

The workbench imports bounded OpenAPI 3.1 JSON or safe YAML, stores connection revisions, tool contracts, request drafts and test runs in SQLite, and builds schema-driven requests. A pre-flight page shows the final URL, source version, parameters, credential purpose and side effects. Controlled HTTP tests record redacted request/response evidence and validate declared 2xx JSON schemas. Live MCP discovery, the four model abilities and integration-bundle export remain in progress.

```bash
uv sync --locked --extra dev
uv run tool-dock init-db
uv run tool-dock serve --port 8050
```

Static CLI inspection still works:

```bash
uv run tool-dock inspect examples/order-api.json --format mcp --output tools.json
```

Local mock testing requires an explicit `TOOL_DOCK_ALLOW_LOCAL_TEST=1`; by default loopback, private and cloud-metadata addresses are rejected. CI uses deterministic local fixtures and no real keys. Read docs/BUILD_STATUS.md and docs/PRODUCT_BRIEF.md for the exact boundary.

Author: Luo Zhizhi / 罗之之 · 15071889700 · [wushiyi105-jpg](https://github.com/wushiyi105-jpg). MIT.
