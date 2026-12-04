# Changelog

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
