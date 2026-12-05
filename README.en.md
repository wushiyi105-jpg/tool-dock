# Tool Dock

Traceable API contracts for model tools. Current version: **0.5.0.dev0 runnable workbench**.

The workbench imports bounded OpenAPI 3.1 JSON or safe YAML, stores connection revisions, tool contracts, request drafts and test runs in SQLite, and builds schema-driven requests. A pre-flight page shows the final URL, source version, parameters, credential purpose and side effects. Controlled HTTP tests record redacted request/response evidence and validate declared 2xx JSON schemas. A bounded MCP Streamable HTTP client supports initialize, tools/list and confirmed tools/call over JSON or SSE, with versioned discovery and separate call evidence. BYOK model settings encrypt the key at rest; confirmed model tasks provide judge, explain, generate and plan capabilities with leases, attempt budgets, cancellation and checkpoint recovery. Integration packs export source hashes, schema hashes, real HTTP/MCP evidence and model review as JSON or Markdown without credentials.

```bash
uv sync --locked --extra dev
uv run tool-dock init-db
uv run tool-dock serve --port 8050
```

Static CLI inspection still works:

```bash
uv run tool-dock inspect examples/order-api.json --format mcp --output tools.json
uv run tool-dock export-pack rev_xxx --db data/tool_dock.db --task ait_xxx --output pack.json
```

Local mock testing requires an explicit `TOOL_DOCK_ALLOW_LOCAL_TEST=1`; by default loopback, private and cloud-metadata addresses are rejected. CI uses deterministic local fixtures and no real keys. Read docs/BUILD_STATUS.md and docs/PRODUCT_BRIEF.md for the exact boundary.

Author: Luo Zhizhi / 罗之之 · 15071889700 · [wushiyi105-jpg](https://github.com/wushiyi105-jpg). MIT.

## Integration evidence board

Open the evidence board from a catalog or MCP service. Filter tools by their current revision’s observed results, inspect real execution records, and export a credential-free JSON checklist. Untested, failed, unvalidated, schema-checked, and conflicting observations remain distinct. HTTP success and schema validation are not business approval.
