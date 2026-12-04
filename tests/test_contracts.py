from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tool_dock.domain.catalog import ContractError, compile_contract


@pytest.fixture()
def source():
    return json.loads((Path(__file__).resolve().parents[1] / "examples/order-api.json").read_text("utf-8"))


def test_original_sample_compiles_to_three_named_tools(source):
    catalog = compile_contract(source)
    assert catalog.exportable
    assert {tool.name for tool in catalog.tools} == {"list_orders", "create_order", "cancel_order"}
    assert {tool.method for tool in catalog.tools} == {"GET", "POST", "DELETE"}
    assert catalog.tools[0].source_pointer.startswith("#/paths/")
    assert catalog.tools[0].security == [{"bearerAuth": []}]


def test_body_schema_is_resolved_and_validates_real_arguments(source):
    tool = next(tool for tool in compile_contract(source).tools if tool.name == "create_order")
    validate = Draft202012Validator(tool.input_schema)
    assert not list(validate.iter_errors({"body": {"sku": "PINE", "quantity": 2}}))
    assert list(validate.iter_errors({"body": {"sku": "PINE", "quantity": 0}}))
    assert list(validate.iter_errors({"body": {"sku": "PINE"}}))
    assert list(validate.iter_errors({}))
    assert list(validate.iter_errors({"body": {"sku": "PINE", "quantity": 2}, "unexpected": 1}))


def test_path_parameters_remain_required_in_their_own_group(source):
    tool = next(tool for tool in compile_contract(source).tools if tool.name == "cancel_order")
    validator = Draft202012Validator(tool.input_schema)
    assert not list(validator.iter_errors({"path": {"order_id": "ORD-1"}}))
    assert list(validator.iter_errors({"query": {"order_id": "ORD-1"}}))
    assert list(validator.iter_errors({"path": {}}))


def test_operation_parameter_overrides_path_parameter_and_keeps_query_independent(source):
    item = source["paths"]["/orders/{order_id}"]
    item["delete"]["parameters"] = [
        {"in": "path", "name": "order_id", "required": True, "schema": {"type": "integer"}},
        {"in": "query", "name": "order_id", "schema": {"type": "string"}},
    ]
    tool = next(tool for tool in compile_contract(source).tools if tool.name == "cancel_order")
    validate = Draft202012Validator(tool.input_schema)
    assert not list(validate.iter_errors({"path": {"order_id": 1}, "query": {"order_id": "ONE"}}))
    assert list(validate.iter_errors({"path": {"order_id": "ONE"}}))


@pytest.mark.parametrize("version", ["3.0.3", "3.2.0", "2.0", "", None])
def test_other_spec_versions_are_explicitly_rejected(source, version):
    source["openapi"] = version
    with pytest.raises(ContractError, match="OpenAPI 3.1"):
        compile_contract(source)


@pytest.mark.parametrize("ref", ["https://example.invalid/schema.json", "file:///secret.json", "#/missing"])
def test_unresolved_references_block_export_without_network(source, ref):
    source["paths"]["/orders"]["post"]["requestBody"]["content"]["application/json"]["schema"] = {"$ref": ref}
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert len(catalog.tools) == 2
    assert catalog.issues[0].pointer == "#/paths/~1orders/post"
    with pytest.raises(ContractError):
        catalog.mcp_manifest()


def test_recursive_schema_is_not_silently_exported_as_complete(source):
    source["components"]["schemas"]["OrderDraft"]["properties"]["child"] = {"$ref": "#/components/schemas/OrderDraft"}
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "Recursive reference" in catalog.issues[0].message


def test_reference_siblings_are_reported_instead_of_losing_constraints(source):
    schema = source["paths"]["/orders"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    schema["maxProperties"] = 1
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "siblings" in catalog.issues[0].message


def test_normalized_tool_name_collision_is_blocking(source):
    source["paths"]["/orders"]["post"]["operationId"] = "list_orders"
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "collision" in catalog.issues[0].message


def test_malformed_schema_is_reported_on_its_source_operation(source):
    source["paths"]["/orders"]["get"]["parameters"][0]["schema"] = {"type": "not_a_type"}
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "Invalid generated input schema" in catalog.issues[0].message


def test_missing_path_parameter_is_a_blocking_issue(source):
    source["paths"]["/orders/{order_id}"]["parameters"] = []
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "placeholders" in catalog.issues[0].message


def test_duplicate_parameter_in_one_scope_is_not_overwritten(source):
    params = source["paths"]["/orders"]["get"]["parameters"]
    params.append(copy.deepcopy(params[0]))
    catalog = compile_contract(source)
    assert not catalog.exportable
    assert "Duplicate parameter" in catalog.issues[0].message


def test_operation_can_explicitly_remove_inherited_security(source):
    source["paths"]["/orders"]["get"]["security"] = []
    tool = next(tool for tool in compile_contract(source).tools if tool.name == "list_orders")
    assert tool.security == []


def test_compilation_is_deterministic_and_does_not_mutate_input(source):
    before = copy.deepcopy(source)
    first = compile_contract(source)
    assert source == before
    assert first.as_dict() == compile_contract(source).as_dict()
    manifest = first.mcp_manifest()
    assert len(manifest["tools"]) == 3
    assert all(item["inputSchema"]["type"] == "object" for item in manifest["tools"])
    manifest["tools"][0]["inputSchema"]["properties"]["changed"] = {}
    assert "changed" not in first.tools[0].input_schema["properties"]


def test_json_pointer_escapes_component_names(source):
    source["components"]["schemas"]["Order/Draft~v1"] = source["components"]["schemas"].pop("OrderDraft")
    source["paths"]["/orders"]["post"]["requestBody"]["content"]["application/json"]["schema"] = {
        "$ref": "#/components/schemas/Order~1Draft~0v1"
    }
    assert compile_contract(source).exportable
