"""Capture real desktop/tablet/mobile pages from the running workbench."""

from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
OUT = ARTIFACTS / "ui"
WIDTHS = [1280, 768, 390, 360]


def main() -> None:
    data = json.loads((ARTIFACTS / "demo.json").read_text("utf-8"))
    base = os.environ.get("TOOL_DOCK_BASE", "http://127.0.0.1:8050")
    OUT.mkdir(parents=True, exist_ok=True)
    pages = [
        ("landing", "/"),
        ("workspace", "/app"),
        ("connections", "/app/connections"),
        ("catalog", f"/app/catalogs/{data['revision_id']}"),
        ("contract", f"/app/contracts/{data['contract_id']}"),
        ("request", f"/app/contracts/{data['contract_id']}/request"),
        ("run", f"/app/runs/{data['run_id']}"),
        ("mcp", f"/app/mcp/{data['mcp_connection_id']}"),
        ("mcp-tool", f"/app/mcp/contracts/{data['mcp_contract_id']}"),
        ("mcp-call", f"/app/mcp/contracts/{data['mcp_contract_id']}/call"),
        ("mcp-run", f"/app/mcp/calls/{data['mcp_call_id']}"),
        ("ai-settings", "/app/settings/ai"),
        ("ai", "/app/ai"),
        ("ai-new", "/app/ai/new"),
        ("ai-task", f"/app/ai/tasks/{data['ai_task_id']}"),
        ("pack", f"/app/catalogs/{data['revision_id']}/pack?task_id={data['ai_task_id']}"),
    ]
    report = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        for width in WIDTHS:
            context = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=1)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for name, path in pages:
                errors.clear()
                response = page.goto(base + path, wait_until="networkidle")
                page.wait_for_timeout(150)
                overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
                shot = OUT / f"{name}-{width}.png"
                page.screenshot(path=str(shot), full_page=True)
                report.append({
                    "name": name,
                    "width": width,
                    "path": path,
                    "status": response.status if response else None,
                    "title": page.title(),
                    "overflow": overflow,
                    "errors": list(errors),
                })
            context.close()
        browser.close()
    (ARTIFACTS / "ui-flow.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = [item for item in report if item["status"] != 200 or item["overflow"] or item["errors"]]
    if failed:
        raise SystemExit(f"UI evidence failed: {failed[:3]}")
    print(f"captured {len(report)} pages in {OUT}")


if __name__ == "__main__":
    main()
