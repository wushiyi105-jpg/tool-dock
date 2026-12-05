# Changelog

## 0.5.0.dev0 — focused product iteration

- Add a version-bound HTTP/MCP evidence board, state/search filters, execution links and JSON export.
- Keep latest failure, missing output schema, truncated responses and timestamp conflicts distinct from validated schemas; never label business readiness from HTTP status.
- Add four-width browser and behavioral regressions plus a compact review artifact.


## 0.4.0.dev0

- Added BYOK model settings for Chat Completions-compatible services; keys are Fernet-encrypted at rest and only masked hints are rendered.
- Added configuration fingerprints, confirmation-bound review tasks and config-change pause/reconfirmation.
- Added judge, explain, generate and plan capabilities with bounded read-only tools over the confirmed catalog scope.
- Added per-request model attempt records, call budget, total deadline, owner lease, cancellation, retry attempts and checkpoint recovery.
- Added AI review pages: settings, task list, scope confirmation, task trace, judgments, explanations, generated onboarding notes and uncertainties.
- Added JSON/Markdown integration-pack export with source/schema hashes, real HTTP/MCP evidence and model review; credentials and request headers are excluded.
- Added `tool-dock export-pack` and AI behavior tests; local mock model is used in CI.

## 0.3.0.dev0

- Added a bounded MCP Streamable HTTP client: initialize, notifications/initialized, paginated tools/list and confirmed tools/call.
- Added JSON and SSE response decoding, MCP session headers, redirect rejection, timeout and 512 KiB response limits.
- Added MCP connection discovery, versioned tool catalogs, inputSchema validation, outputSchema validation and separate MCP call records.
- Added MCP service, tool, parameter preview, confirmation and result pages; credentials remain request-scoped and are not stored.
- Added a mock MCP endpoint, behavior tests and four-width MCP UI evidence.
- Live model abilities, BYOK settings and integration-bundle export remain pending.

## 0.2.0.dev0

- Added SQLite/Alembic persistence for connections, source revisions, tool contracts, request drafts and test runs.
- Added a FastAPI/Jinja workbench with landing, workspace, connection library, versioned catalog, schema detail, request builder, pre-flight preview, test result, profile, settings and help pages.
- Added safe YAML reading and declared 2xx JSON response schemas to the compiler.
- Added schema-driven field editors, grouped path/query/header/cookie/body construction, typed coercion and field-level validation.
- Added controlled HTTP testing with local/private target guards, redacted credentials, response truncation and response-schema validation.
- Added four-width Playwright evidence and CI migration/contract/UI jobs.
- Hardened request-builder tests to inject DNS and use loopback targets, so the suite does not depend on public hostname resolution.
- Live MCP discovery, BYOK model abilities and integration-bundle export remain pending.

## 0.1.0.dev0

- Original bounded OpenAPI 3.1 JSON contract compiler and CLI.
- Source-linked catalog, parameter schema and MCP tool definition export with explicit blocking issues.
- Original order API fixture, behavior tests, CI configuration and full product build contracts.
- Web, persistence, HTTP/MCP runtime and model tasks remain in construction.
