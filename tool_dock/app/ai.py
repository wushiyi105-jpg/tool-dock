"""Confirmation-bound model review tasks with budgets, leases and evidence."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import yaml

from tool_dock.adapters.model_http import ModelConfig, chat_endpoint
from tool_dock.adapters.security import SecretBox
from tool_dock.adapters.store import SqlStore
from tool_dock.domain.ai import (
    AiBudgetError,
    AiConfigChanged,
    AiConfigError,
    AiError,
    AiTaskConflict,
    AiToolError,
    ModelFailure,
    build_inventory,
    compact_observation,
    normalize_explain,
    normalize_generate,
    normalize_judge,
    normalize_plan,
)
from tool_dock.domain.requests import RequestBuildError, prepare_request, validate_values

MAX_GOAL = 2000
MAX_SCOPE = 80
MAX_RESULT_BYTES = 500_000


class AiService:
    def __init__(
        self,
        store: SqlStore,
        secrets: SecretBox,
        model: Any,
        *,
        model_mode: str = "live",
        confirmation_ttl: int = 900,
        max_model_calls: int = 8,
        task_deadline_seconds: int = 600,
        lease_seconds: int = 180,
        max_attempts: int = 3,
    ) -> None:
        self.store = store
        self.secrets = secrets
        self.model = model
        self.model_mode = model_mode
        self.confirmation_ttl = confirmation_ttl
        self.max_model_calls = max_model_calls
        self.task_deadline_seconds = task_deadline_seconds
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts

    # -- configuration ---------------------------------------------------
    def config_fingerprint(self, config: dict[str, Any] | None = None) -> str:
        config = config if config is not None else self.store.get_ai_config()
        if not config:
            return self.secrets.fingerprint("", "", "")
        return self.secrets.fingerprint(config.get("base_url", ""), config.get("model", ""),
                                        config.get("encrypted_key", ""))

    def config_summary(self, config: dict[str, Any] | None = None) -> dict[str, Any]:
        config = config if config is not None else self.store.get_ai_config()
        if not config:
            return {"configured": False, "mode": self.model_mode}
        return {
            "configured": bool(config.get("base_url") and config.get("model")),
            "base_url": config.get("base_url", ""),
            "model": config.get("model", ""),
            "key_hint": config.get("key_hint", ""),
            "has_key": bool(config.get("encrypted_key")),
            "verified_at": config.get("verified_at", ""),
            "updated_at": config.get("updated_at", ""),
            "endpoint": chat_endpoint(config.get("base_url", "")) if config.get("base_url") else "",
            "fingerprint": self.config_fingerprint(config),
            "mode": self.model_mode,
        }

    def save_config(self, base_url: str, model: str, api_key: str) -> dict[str, Any]:
        base_url = base_url.strip()
        model = model.strip()
        api_key = api_key.strip()
        if not base_url.startswith(("http://", "https://")):
            raise AiConfigError("模型地址必须以 http:// 或 https:// 开头")
        if len(base_url) > 2000:
            raise AiConfigError("模型地址过长")
        if not model:
            raise AiConfigError("请填写模型名")
        if len(model) > 160:
            raise AiConfigError("模型名过长")
        encrypted = self.secrets.encrypt(api_key) if api_key else ""
        hint = self.secrets.hint(api_key) if api_key else ""
        return self.store.save_ai_config(base_url, model, encrypted, hint)

    def delete_config(self) -> None:
        self.store.delete_ai_config()

    def test_connection(self) -> str:
        config = self.store.get_ai_config()
        if not config or not config.get("base_url") or not config.get("model"):
            raise AiConfigError("先保存模型地址和模型名")
        if self.model_mode.startswith("mock"):
            self.store.mark_ai_verified()
            return "模拟模型返回了可解析的 JSON；CI 未使用真实 Key，也未发出外部网络请求。"
        if not config.get("encrypted_key"):
            raise AiConfigError("先保存 Key")
        key = self.secrets.decrypt(config["encrypted_key"])
        try:
            self.model.respond(
                "plan",
                {"inventory": {"tools": []}, "observations": [], "extra": {"connection_test": True}},
                ModelConfig(config["base_url"], config["model"], key),
            )
        except Exception as exc:
            raise AiConfigError(f"连接测试失败：{exc}") from exc
        self.store.mark_ai_verified()
        return "模型返回了可解析的 JSON。真实质量仍需用你的目录和 Key 自行验证。"

    # -- confirmation ----------------------------------------------------
    def _contracts(self, revision_id: str) -> list[dict[str, Any]]:
        return self.store.list_contracts(revision_id)

    def _validate_scope(self, revision_id: str, scope: list[str]) -> list[str]:
        available = [item["id"] for item in self._contracts(revision_id)]
        selected = [item for item in dict.fromkeys(scope) if item in set(available)]
        if not selected:
            raise AiConfigError("至少选择一个工具契约")
        if len(selected) > MAX_SCOPE:
            raise AiConfigError(f"一次最多选择 {MAX_SCOPE} 个工具契约")
        return selected

    def create_confirmation(self, revision_id: str, goal: str, scope: list[str]) -> dict[str, Any]:
        revision = self.store.get_revision(revision_id)
        if not revision:
            raise AiConfigError("目录版本不存在")
        goal = goal.strip()
        if not goal:
            raise AiConfigError("请写清要接入什么、给谁用")
        if len(goal) > MAX_GOAL:
            raise AiConfigError(f"目标请压缩到 {MAX_GOAL} 字以内")
        config = self.store.get_ai_config()
        if not config or not config.get("base_url") or not config.get("model"):
            raise AiConfigError("先在模型设置中保存地址和模型名")
        if not self.model_mode.startswith("mock") and not config.get("encrypted_key"):
            raise AiConfigError("先在模型设置中保存 Key")
        selected = self._validate_scope(revision_id, scope)
        return self.store.create_ai_confirmation(
            revision_id, goal, selected, self.config_fingerprint(config),
            time.time() + self.confirmation_ttl,
        )

    def needs_reconfirmation(self, task: dict[str, Any]) -> bool:
        return not task.get("config_fingerprint") or task["config_fingerprint"] != self.config_fingerprint()

    def create_reconfirmation(self, task_id: str) -> dict[str, Any]:
        task = self.store.get_ai_task(task_id)
        if not task:
            raise AiConfigError("任务不存在")
        if task["status"] in {"completed", "cancelled"}:
            raise AiTaskConflict("已结束或已取消的任务不需要重新确认")
        if not self.needs_reconfirmation(task):
            raise AiTaskConflict("任务当前配置与已确认版本一致，不需要重新确认")
        return self.store.create_ai_confirmation(
            task["revision_id"], task["goal"], list(task["scope"]),
            self.config_fingerprint(), time.time() + self.confirmation_ttl, task_id=task_id,
        )

    def confirm(self, confirmation_id: str, page_fingerprint: str = "") -> dict[str, Any]:
        confirmation = self.store.get_ai_confirmation(confirmation_id)
        if not confirmation:
            raise AiConfigError("确认凭据不存在")
        if confirmation["used"]:
            raise AiTaskConflict("该确认凭据已经使用")
        if confirmation["expires_at"] < time.time():
            raise AiTaskConflict("确认已过期，请重新预览")
        current = self.config_fingerprint()
        if page_fingerprint and page_fingerprint != current:
            raise AiTaskConflict("页面上的模型配置已经不是当前配置，请刷新后重新确认")
        if confirmation["config_fingerprint"] != current:
            raise AiTaskConflict("模型配置已变化，请重新确认来源、范围和配置")
        if not self.store.consume_ai_confirmation(confirmation_id):
            raise AiTaskConflict("该确认凭据已被其他请求使用")
        deadline = time.time() + self.task_deadline_seconds
        if confirmation.get("task_id"):
            task = self.store.get_ai_task(confirmation["task_id"])
            if not task:
                raise AiConfigError("待重新确认的任务不存在")
            if task["revision_id"] != confirmation["revision_id"] or list(task["scope"]) != list(confirmation["scope"]):
                raise AiTaskConflict("任务范围已变化，请重新预览")
            if not self.store.requeue_ai_task(task["id"], current, deadline):
                raise AiTaskConflict("任务未能重新排队")
            refreshed = self.store.get_ai_task(task["id"])
            assert refreshed is not None
            return refreshed
        return self.store.create_ai_task(
            confirmation["revision_id"], confirmation["goal"], list(confirmation["scope"]),
            current, deadline, self.max_attempts,
        )

    # -- task execution --------------------------------------------------
    def _config_snapshot(self) -> tuple[dict[str, Any] | None, str]:
        config = self.store.get_ai_config()
        return config, self.config_fingerprint(config)

    def _model_config(self, config: dict[str, Any] | None) -> ModelConfig:
        if self.model_mode.startswith("mock"):
            return ModelConfig("mock://local", "mock-decision", "mock")
        if not config or not config.get("encrypted_key") or not config.get("base_url") or not config.get("model"):
            raise AiConfigError("尚未配置完整的模型地址、模型名和 Key")
        return ModelConfig(config["base_url"], config["model"], self.secrets.decrypt(config["encrypted_key"]))

    def _check_cancel(self, task_id: str) -> None:
        if self.store.ai_task_cancelled(task_id):
            raise AiTaskConflict("任务已取消")

    def _call(self, task: dict[str, Any], owner: str, checkpoint: dict[str, Any],
              capability: str, context: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        if task["deadline_at"] and now >= task["deadline_at"]:
            raise AiBudgetError("任务总截止时间已到，未发出新的模型请求")
        config, fingerprint = self._config_snapshot()
        if not task.get("config_fingerprint") or task["config_fingerprint"] != fingerprint:
            raise AiConfigChanged("模型配置已变化；任务已停在待重新确认，未向新配置发送任何内容")
        self._check_cancel(task["id"])
        if not self.store.holds_ai_lease(task["id"], owner, now):
            raise AiTaskConflict("任务租约已失效，停止外部调用")
        lease_until = now + self.lease_seconds
        if task["deadline_at"]:
            lease_until = min(lease_until, task["deadline_at"])
        if not self.store.renew_ai_lease(task["id"], owner, now, lease_until):
            raise AiTaskConflict("任务租约无法续期，停止外部调用")
        if not self.store.reserve_ai_model_attempt(task["id"], owner, now, self.max_model_calls):
            raise AiBudgetError("模型调用预算或总截止时间已到，未发出新的模型请求")
        started = time.monotonic()
        try:
            model_config = self._model_config(config)
            response = self.model.respond(capability, context, model_config)
        except Exception as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            self.store.record_ai_model_call(
                task["id"], capability, context, {}, elapsed,
                error=f"{type(exc).__name__}: {exc}", success=False,
            )
            raise
        elapsed = int((time.monotonic() - started) * 1000)
        self.store.record_ai_model_call(task["id"], capability, context, response, elapsed, success=True)
        self.store.mark_ai_success(task["id"])
        checkpoint["model_calls"] = int(checkpoint.get("model_calls", 0)) + 1
        return response

    def _evidence(self, revision_id: str, contract_ids: list[str]) -> dict[str, Any]:
        runs = []
        calls = []
        for contract_id in contract_ids:
            for run in self.store.list_runs(contract_id, 1):
                runs.append({
                    "id": run["id"], "contract_id": contract_id, "status_code": run.get("status_code"),
                    "duration_ms": run.get("duration_ms"), "validation": run.get("validation", {}),
                    "error": run.get("error", ""), "url": run.get("url", ""),
                    "created_at": run.get("created_at", ""),
                })
            for call in self.store.list_mcp_calls(contract_id, 1):
                calls.append({
                    "id": call["id"], "contract_id": contract_id, "tool_name": call.get("tool_name", ""),
                    "result_state": call.get("result_state", ""), "is_error": bool(call.get("is_error")),
                    "validation": call.get("validation", {}), "error": call.get("error", ""),
                    "endpoint": call.get("endpoint", ""), "created_at": call.get("created_at", ""),
                })
        return {"test_runs": runs, "mcp_calls": calls}

    def _known_ids(self, revision_id: str, contract_ids: list[str]) -> set[str]:
        known = {revision_id, *contract_ids}
        for contract_id in contract_ids:
            known.update(run["id"] for run in self.store.list_runs(contract_id, 100))
            known.update(call["id"] for call in self.store.list_mcp_calls(contract_id, 100))
        return known

    def _inventory(self, task: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        revision = self.store.get_revision(task["revision_id"])
        if not revision:
            raise AiConfigError("目录版本已不存在")
        connection = revision.get("connection") or self.store.get_connection(revision["connection_id"]) or {}
        contracts = [item for item in self._contracts(task["revision_id"]) if item["id"] in set(task["scope"])]
        if not contracts:
            raise AiConfigError("所选工具契约已不在当前版本中")
        return build_inventory(revision, connection, contracts), revision, contracts

    def _resolve_pointer(self, revision: dict[str, Any], pointer: str) -> Any:
        """Resolve a JSON Pointer without granting document-root access."""
        document = self._revision_document(revision)
        tokens = self._pointer_tokens(pointer)
        return self._pointer_value(document, tokens, pointer)

    @staticmethod
    def _revision_document(revision: dict[str, Any]) -> Any:
        try:
            return json.loads(revision["source_text"])
        except ValueError:
            try:
                return yaml.safe_load(revision["source_text"])
            except yaml.YAMLError as exc:
                raise AiToolError(f"源文档无法解析为 JSON/YAML：{exc}") from exc

    @staticmethod
    def _pointer_tokens(pointer: str) -> tuple[str, ...]:
        text = str(pointer or "").strip()
        if text in {"", "#", "/"}:
            raise AiToolError("resolve_pointer 不允许读取文档根节点，请指定已确认契约内的指针")
        if text.startswith("#"):
            text = text[1:]
        if not text.startswith("/"):
            raise AiToolError("JSON Pointer 必须以 / 或 #/ 开头")
        tokens: list[str] = []
        for raw in text.split("/")[1:]:
            index = 0
            while index < len(raw):
                if raw[index] == "~":
                    if index + 1 >= len(raw) or raw[index + 1] not in {"0", "1"}:
                        raise AiToolError(f"JSON Pointer 含非法转义：{pointer}")
                    index += 2
                else:
                    index += 1
            tokens.append(raw.replace("~1", "/").replace("~0", "~"))
        return tuple(tokens)

    @staticmethod
    def _raw_pointer_value(document: Any, tokens: tuple[str, ...], display: str) -> Any:
        """Resolve a pointer for internal traversal without truncating the node."""
        current = document
        for token in tokens:
            if isinstance(current, list):
                try:
                    current = current[int(token)]
                except (ValueError, IndexError) as exc:
                    raise AiToolError(f"JSON Pointer 越界：{display}") from exc
            elif isinstance(current, dict) and token in current:
                current = current[token]
            else:
                raise AiToolError(f"JSON Pointer 不存在：{display}")
        return current

    @classmethod
    def _pointer_value(cls, document: Any, tokens: tuple[str, ...], display: str) -> Any:
        current = cls._raw_pointer_value(document, tokens, display)
        text = json.dumps(current, ensure_ascii=False, default=str)
        return current if len(text) <= 6000 else {"truncated": True, "preview": text[:6000]}

    @staticmethod
    def _escape_pointer_token(token: str) -> str:
        return token.replace("~", "~0").replace("/", "~1")

    def _source_scope_tokens(self, document: Any, contract: dict[str, Any]) -> list[tuple[str, ...]]:
        """Return the contract root plus local refs reachable only from that root."""
        root = self._pointer_tokens(str(contract.get("source_pointer", "")))
        self._raw_pointer_value(document, root, "#/" + "/".join(
            self._escape_pointer_token(token) for token in root))
        roots = [root]
        seen = {root}
        queue = [root]
        while queue and len(roots) < 64:
            node = self._raw_pointer_value(document, queue.pop(0), "#/")
            refs: list[tuple[str, ...]] = []

            def walk(value: Any, depth: int = 0) -> None:
                if depth > 24:
                    return
                if isinstance(value, dict):
                    ref = value.get("$ref")
                    if isinstance(ref, str) and ref.startswith("#/"):
                        try:
                            refs.append(self._pointer_tokens(ref))
                        except AiToolError:
                            pass
                    for child in value.values():
                        walk(child, depth + 1)
                elif isinstance(value, list):
                    for child in value:
                        walk(child, depth + 1)

            walk(node)
            for ref in refs:
                if ref in seen:
                    continue
                self._raw_pointer_value(document, ref, "#/" + "/".join(
                    self._escape_pointer_token(token) for token in ref))
                seen.add(ref)
                roots.append(ref)
                queue.append(ref)
        if queue:
            raise AiToolError("依赖闭包超过 64 个节点，范围不完整；不能声称覆盖完整闭包")
        return roots

    def source_scope(self, revision: dict[str, Any], contract: dict[str, Any]) -> list[str]:
        document = self._revision_document(revision)
        return ["#/" + "/".join(self._escape_pointer_token(token) for token in root)
                for root in self._source_scope_tokens(document, contract)]

    def _resolve_contract_pointer(self, revision: dict[str, Any], contract: dict[str, Any],
                                  pointer: str) -> Any:
        requested = self._pointer_tokens(pointer)
        document = self._revision_document(revision)
        roots = self._source_scope_tokens(document, contract)
        if not any(requested[:len(root)] == root for root in roots):
            raise AiToolError("resolve_pointer 只允许读取已确认契约的来源节点及其依赖闭包")
        return self._pointer_value(document, requested, pointer)

    @staticmethod
    def _redact(value: Any) -> Any:
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if any(word in str(key).lower() for word in ("token", "secret", "password", "authorization", "api_key")):
                    result[str(key)] = "••••"
                else:
                    result[str(key)] = AiService._redact(item)
            return result
        if isinstance(value, list):
            return [AiService._redact(item) for item in value]
        if isinstance(value, str) and value.lower().startswith("bearer "):
            return "Bearer ••••"
        return value

    def _execute_tool(self, task: dict[str, Any], revision: dict[str, Any],
                      contracts: list[dict[str, Any]], action: str, args: dict[str, Any]) -> Any:
        by_id = {item["id"]: item for item in contracts}
        contract_id = str(args.get("contract_id", ""))
        if action == "list_contracts":
            return [{
                "contract_id": item["id"], "name": item["name"], "method": item["method"], "path": item["path"],
                "side_effect": item["side_effect"], "schema_sha256": item["schema_sha256"],
            } for item in contracts]
        if action == "read_schema":
            item = by_id.get(contract_id)
            if not item:
                raise AiToolError("read_schema 只允许本次确认范围内的契约")
            return {
                "contract_id": item["id"], "name": item["name"], "description": item.get("description", ""),
                "source_pointer": item["source_pointer"], "schema_sha256": item["schema_sha256"],
                "side_effect": item["side_effect"], "side_effect_source": item["side_effect_source"],
                "input_schema": item["input_schema"], "response_schema": item.get("response_schema"),
                "security": item.get("security", []),
            }
        if action == "resolve_pointer":
            item = by_id.get(contract_id)
            if not item:
                raise AiToolError("resolve_pointer 只允许本次确认范围内的契约")
            pointer = str(args.get("pointer", ""))
            return {"contract_id": item["id"], "pointer": pointer,
                    "value": self._resolve_contract_pointer(revision, item, pointer)}
        if action == "validate_arguments":
            item = by_id.get(contract_id)
            if not item:
                raise AiToolError("validate_arguments 只允许本次确认范围内的契约")
            values = args.get("values") if isinstance(args.get("values"), dict) else {}
            errors = validate_values(item["input_schema"], values)
            return {"valid": not errors, "errors": errors,
                    "note": "只做本地 schema 校验，没有发送请求。"}
        if action == "read_test_run":
            run_id = str(args.get("run_id", ""))
            run = self.store.get_run(run_id)
            if not run or run["revision_id"] != task["revision_id"] or run["contract_id"] not in by_id:
                raise AiToolError("read_test_run 只允许当前版本和确认范围内的真实测试记录")
            return {
                "run_id": run["id"], "contract_id": run["contract_id"], "method": run["method"],
                "url": run["url"], "status_code": run["status_code"], "duration_ms": run["duration_ms"],
                "validation": run["validation"], "error": run["error"],
                "response_headers": self._redact(run["response_headers"]),
                "response_body": self._redact(run["response_body"][:4000]),
                "created_at": run["created_at"],
            }
        if action == "read_mcp_call":
            call_id = str(args.get("call_id", args.get("run_id", "")))
            call = self.store.get_mcp_call(call_id)
            if not call or call["revision_id"] != task["revision_id"] or call["contract_id"] not in by_id:
                raise AiToolError("read_mcp_call 只允许当前版本和确认范围内的 MCP 调用记录")
            return {
                "call_id": call["id"], "contract_id": call["contract_id"], "tool_name": call["tool_name"],
                "protocol_version": call["protocol_version"], "endpoint": call["endpoint"],
                "arguments": json.loads(call["arguments_json"] or "{}"),
                "result_state": call["result_state"], "is_error": bool(call["is_error"]),
                "validation": call["validation"], "error": call["error"],
                "result": self._redact(call["result_json"]), "created_at": call["created_at"],
            }
        if action == "compare_contract_versions":
            item = by_id.get(contract_id)
            if not item:
                raise AiToolError("compare_contract_versions 需要确认范围内的契约")
            revision = self.store.get_revision(task["revision_id"])
            assert revision is not None
            versions = []
            for old in self.store.list_revisions(revision["connection_id"]):
                match = next((tool for tool in self.store.list_contracts(old["id"]) if tool["name"] == item["name"]), None)
                if match:
                    versions.append({
                        "revision_id": old["id"], "version": old["version"],
                        "schema_sha256": match["schema_sha256"], "method": match["method"],
                        "path": match["path"], "side_effect": match["side_effect"],
                        "same_schema": match["schema_sha256"] == item["schema_sha256"],
                    })
            versions.sort(key=lambda value: value["version"])
            return {"contract_id": item["id"], "name": item["name"], "versions": versions}
        if action == "draft_request":
            item = by_id.get(contract_id)
            if not item:
                raise AiToolError("draft_request 只允许本次确认范围内的契约")
            values = args.get("values") if isinstance(args.get("values"), dict) else {}
            connection = revision.get("connection") or {}
            try:
                prepared = prepare_request(item, connection.get("base_url", ""), values)
            except RequestBuildError as exc:
                raise AiToolError(f"请求草稿未通过校验：{exc}") from exc
            return {
                "contract_id": item["id"], "method": prepared.method, "url": prepared.url,
                "headers": prepared.display_headers, "body": prepared.body_text[:3000],
                "warnings": list(prepared.warnings), "side_effect": prepared.side_effect,
                "note": "只构建请求，没有发送。",
            }
        if action == "finish":
            return {"reason": str(args.get("reason", ""))[:500]}
        raise AiToolError(f"未登记的只读工具：{action}")

    def _save_checkpoint(self, task: dict[str, Any], owner: str,
                         checkpoint: dict[str, Any], step: str) -> None:
        if not self.store.save_ai_checkpoint(task["id"], owner, step, checkpoint, time.time()):
            raise AiTaskConflict("检查点写入失败：任务已取消、租约失效或被其他执行者接管")

    def _plan(self, task: dict[str, Any], owner: str, checkpoint: dict[str, Any],
              inventory: dict[str, Any], evidence: dict[str, Any],
              revision: dict[str, Any], contracts: list[dict[str, Any]]) -> None:
        if checkpoint.get("plan_done"):
            return
        start = int(checkpoint.get("plan_rounds", 0) or 0)
        start = max(0, min(start, 2))
        for round_number in range(start, 2):
            plan = self._call(task, owner, checkpoint, "plan", {
                "inventory": inventory, "observations": checkpoint["observations"],
                "extra": {"evidence": evidence},
            })
            normalized = normalize_plan(json.dumps(plan, ensure_ascii=False))
            checkpoint["plan_trace"].append({
                "round": round_number + 1, "action": normalized["action"],
                "args": normalized["args"], "reason": normalized["reason"],
            })
            checkpoint["plan_rounds"] = round_number + 1
            if normalized["action"] == "finish":
                checkpoint["finish_reason"] = normalized["reason"]
                checkpoint["plan_done"] = True
                self._save_checkpoint(task, owner, checkpoint, "plan")
                break
            try:
                result = self._execute_tool(task, revision, contracts,
                                            normalized["action"], normalized["args"])
            except AiToolError as exc:
                checkpoint["observations"].append(compact_observation(
                    normalized["action"], normalized["args"], {}, error=str(exc)))
            else:
                checkpoint["observations"].append(compact_observation(
                    normalized["action"], normalized["args"], result))
            self._save_checkpoint(task, owner, checkpoint, "plan")
        else:
            checkpoint["plan_done"] = True
            self._save_checkpoint(task, owner, checkpoint, "plan")

    def _execute(self, task: dict[str, Any], owner: str, checkpoint: dict[str, Any]) -> None:
        existing = self.store.get_ai_result_for_task(task["id"])
        if existing:
            if not self.store.complete_ai_task(task["id"], owner, existing["id"], time.time()):
                raise AiTaskConflict("已有成品但任务租约已失效，未改写任务状态")
            return
        inventory, revision, contracts = self._inventory(task)
        checkpoint["inventory"] = inventory
        if checkpoint.get("config_fingerprint") != task["config_fingerprint"]:
            for key in ("judge_result", "explain_result", "generate_result"):
                checkpoint.pop(key, None)
            checkpoint["config_fingerprint"] = task["config_fingerprint"]
        contract_ids = [item["id"] for item in contracts]
        evidence = self._evidence(task["revision_id"], contract_ids)
        known = self._known_ids(task["revision_id"], contract_ids)

        checkpoint["phase"] = "plan"
        checkpoint["stage"] = "规划只读检查"
        if not checkpoint.get("plan_done"):
            self._save_checkpoint(task, owner, checkpoint, "plan")
            self._plan(task, owner, checkpoint, inventory, evidence, revision, contracts)

        if checkpoint.get("judge_result"):
            judged = checkpoint["judge_result"]
        else:
            checkpoint["phase"] = "judge"
            checkpoint["stage"] = "判断接入缺口"
            self._save_checkpoint(task, owner, checkpoint, "judge")
            judge_raw = self._call(task, owner, checkpoint, "judge", {
                "inventory": inventory, "observations": checkpoint["observations"],
                "extra": {"evidence": evidence},
            })
            judged = normalize_judge(json.dumps(judge_raw, ensure_ascii=False), known, set(contract_ids))
            checkpoint["judge_result"] = judged
            self._save_checkpoint(task, owner, checkpoint, "judge")

        if checkpoint.get("explain_result"):
            explained = checkpoint["explain_result"]
        else:
            checkpoint["phase"] = "explain"
            checkpoint["stage"] = "解释字段与响应"
            self._save_checkpoint(task, owner, checkpoint, "explain")
            explain_raw = self._call(task, owner, checkpoint, "explain", {
                "inventory": inventory, "observations": checkpoint["observations"],
                "extra": {"evidence": evidence, "judge": judged},
            })
            explained = normalize_explain(json.dumps(explain_raw, ensure_ascii=False), known, set(contract_ids))
            checkpoint["explain_result"] = explained
            self._save_checkpoint(task, owner, checkpoint, "explain")

        if checkpoint.get("generate_result"):
            generated = checkpoint["generate_result"]
        else:
            checkpoint["phase"] = "generate"
            checkpoint["stage"] = "生成接入说明"
            self._save_checkpoint(task, owner, checkpoint, "generate")
            generate_raw = self._call(task, owner, checkpoint, "generate", {
                "inventory": inventory, "observations": checkpoint["observations"],
                "extra": {"evidence": evidence, "judge": judged, "explain": explained},
            })
            generated = normalize_generate(json.dumps(generate_raw, ensure_ascii=False), known, set(contract_ids))
            checkpoint["generate_result"] = generated
            self._save_checkpoint(task, owner, checkpoint, "generate")

        uncertainties = []
        seen_markers: set[str] = set()
        for item in (judged["uncertainties"] + explained["uncertainties"] + generated["uncertainties"]):
            marker = "real_key" if ("真实" in item and "Key" in item) else (
                "real_service" if "真实第三方服务" in item else "")
            if marker and marker in seen_markers:
                continue
            if item not in uncertainties:
                uncertainties.append(item)
            if marker:
                seen_markers.add(marker)
        if not evidence["test_runs"] and not evidence["mcp_calls"]:
            if "real_service" not in seen_markers:
                uncertainties.append("未执行真实第三方服务")
        if self.model_mode.startswith("mock") and "real_key" not in seen_markers:
            uncertainties.append("未使用真实模型 Key 验证输出质量")
        result_payload = {
            "inventory": inventory,
            "judgments": judged["judgments"],
            "explanations": explained["explanations"],
            "generated": generated,
            "plan_trace": checkpoint["plan_trace"],
            "observations": checkpoint["observations"],
            "uncertainties": uncertainties,
            "config": self.config_summary(),
        }
        if len(json.dumps(result_payload, ensure_ascii=False, default=str)) > MAX_RESULT_BYTES:
            raise ModelFailure("复核结果超过 500 KB，拒绝保存")
        checkpoint["phase"] = "finalizing"
        checkpoint["stage"] = "写入成品"
        self._save_checkpoint(task, owner, checkpoint, "finalizing")
        result = self.store.finalize_ai_result(
            task["id"], task["revision_id"], self.config_summary(), result_payload,
            owner, time.time(), checkpoint=checkpoint,
        )
        if not result:
            raise AiTaskConflict("任务在成品写入窗口被取消、租约失效或被接管，成品未保存")

    def run(self, task_id: str) -> None:
        owner = uuid.uuid4().hex
        now = time.time()
        task = self.store.get_ai_task(task_id)
        if not task:
            return
        if task.get("cancel_requested"):
            self.store.cancel_ai_task(task_id)
            return
        if not self.store.acquire_ai_task(task_id, owner, now, now + self.lease_seconds,
                                          now + self.task_deadline_seconds):
            return
        task = self.store.get_ai_task(task_id)
        if not task:
            return
        checkpoint = dict(task.get("checkpoint") or {})
        checkpoint.setdefault("phase", "inventory")
        checkpoint.setdefault("observations", [])
        checkpoint.setdefault("plan_trace", [])
        checkpoint.setdefault("model_calls", 0)
        try:
            self._execute(task, owner, checkpoint)
        except AiConfigChanged as exc:
            latest = self.store.get_ai_task(task_id)
            paused = dict(latest.get("checkpoint") or {}) if latest else checkpoint
            self.store.pause_ai_for_config(task_id, owner, paused, str(exc), time.time())
        except (AiBudgetError, AiError) as exc:
            if self.store.ai_task_cancelled(task_id):
                self.store.cancel_ai_task(task_id)
            else:
                self.store.fail_ai_task(task_id, owner, str(exc), time.time())
        except Exception as exc:  # pragma: no cover - defensive task boundary
            if self.store.ai_task_cancelled(task_id):
                self.store.cancel_ai_task(task_id)
            else:
                self.store.fail_ai_task(task_id, owner, f"{type(exc).__name__}: {exc}",
                                        time.time())

    def cancel(self, task_id: str) -> None:
        if not self.store.get_ai_task(task_id):
            raise AiConfigError("任务不存在")
        self.store.request_ai_cancel(task_id)

    def resume(self, task_id: str) -> bool:
        task = self.store.get_ai_task(task_id)
        if not task:
            raise AiConfigError("任务不存在")
        if self.needs_reconfirmation(task):
            raise AiConfigChanged("模型配置已变化，先重新确认目的地、模型、来源和范围")
        now = time.time()
        return self.store.prepare_ai_resume(task_id, now, now + self.task_deadline_seconds)
