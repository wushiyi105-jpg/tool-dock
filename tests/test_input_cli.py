from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tool_dock.adapters.filesystem import JsonSpecReader
from tool_dock.domain.catalog import ContractError
from tool_dock.iface.cli import app

SAMPLE = Path(__file__).resolve().parents[1] / "examples/order-api.json"


@pytest.mark.parametrize("content", [b"[]", b"not json", b"\xff\xfe"])
def test_invalid_input_never_becomes_a_catalog(tmp_path, content):
    path = tmp_path / "input.json"
    path.write_bytes(content)
    with pytest.raises(ContractError):
        JsonSpecReader().read(str(path))


def test_reader_stops_at_byte_limit(tmp_path):
    path = tmp_path / "large.json"
    path.write_bytes(b'{"value":"' + b"A" * 80 + b'"}')
    with pytest.raises(ContractError, match="byte limit"):
        JsonSpecReader(max_bytes=32).read(str(path))


def test_reader_accepts_utf8_bom(tmp_path):
    path = tmp_path / "bom.json"
    path.write_bytes(b"\xef\xbb\xbf" + SAMPLE.read_bytes())
    assert JsonSpecReader().read(str(path))["info"]["title"] == "Order Workshop"


def test_cli_exports_a_real_mcp_tools_payload(tmp_path):
    dest = tmp_path / "tools.json"
    result = CliRunner().invoke(app, ["inspect", str(SAMPLE), "--format", "mcp", "--output", str(dest)])
    assert result.exit_code == 0, result.output
    value = json.loads(dest.read_text("utf8"))
    assert {tool["name"] for tool in value["tools"]} == {"list_orders", "create_order", "cancel_order"}
    assert all(tool["_meta"]["toolDock"]["sourcePointer"].startswith("#/paths/") for tool in value["tools"])


def test_cli_keeps_issues_in_catalog_and_refuses_ready_manifest(tmp_path):
    value = json.loads(SAMPLE.read_text("utf8"))
    value["paths"]["/orders"]["post"]["operationId"] = "list_orders"
    source = tmp_path / "collision.json"
    source.write_text(json.dumps(value), encoding="utf8")
    result = CliRunner().invoke(app, ["inspect", str(source)])
    assert result.exit_code == 1
    assert json.loads(result.output)["exportable"] is False
    dest = tmp_path / "must-not-exist.json"
    result = CliRunner().invoke(app, ["inspect", str(source), "--format", "mcp", "--output", str(dest)])
    assert result.exit_code == 1
    assert not dest.exists()


def test_cli_missing_file_reports_error_without_traceback(tmp_path):
    result = CliRunner().invoke(app, ["inspect", str(tmp_path / "missing.json")])
    assert result.exit_code == 1
    assert "Traceback" not in result.output
