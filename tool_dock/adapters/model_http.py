"""OpenAI-compatible chat adapter and deterministic CI decision maker."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

import httpx

from tool_dock.domain.ai import (
    CAPABILITIES,
    PROMPTS,
    SYSTEM_PROMPT,
    ModelFailure,
    json_object,
)

MAX_RESPONSE = 2_000_000


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    model: str
    key: str


def chat_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


class OpenAICompatibleModel:
    """Minimal chat-completions client. The key stays in memory for one call."""

    def __init__(self, transport: httpx.BaseTransport | None = None, timeout: float = 45.0) -> None:
        self.transport = transport
        self.timeout = timeout

    def respond(self, capability: str, context: dict, config: ModelConfig) -> dict:
        if capability not in CAPABILITIES:
            raise ModelFailure(f"未登记的模型能力：{capability}")
        if not config.base_url or not config.model or not config.key:
            raise ModelFailure("尚未配置完整的模型地址、模型名和 Key")
        payload = {
            "model": config.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + PROMPTS[capability]},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False, default=str)},
            ],
        }
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout,
                              follow_redirects=False, trust_env=False) as client:
                response = client.post(
                    chat_endpoint(config.base_url),
                    headers={"Authorization": f"Bearer {config.key}",
                             "Content-Type": "application/json",
                             "Accept": "application/json"},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise ModelFailure(f"模型连接失败：{type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise ModelFailure(f"模型服务返回 HTTP {response.status_code}")
        raw = response.content
        if len(raw) > MAX_RESPONSE:
            raise ModelFailure("模型响应超过 2 MB，已拒绝")
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ModelFailure("模型响应不是 OpenAI-compatible chat/completions 结构") from exc
        if not isinstance(content, str) or not content.strip():
            raise ModelFailure("模型返回了空内容")
        return json_object(content)


class MockModel:
    """Deterministic model used by demo and CI; it reacts to real observations."""

    def __init__(self, fail_capability: str = "", delay_seconds: float = 0.0) -> None:
        self.fail_capability = fail_capability
        self.delay_seconds = delay_seconds
        self.failed = False

    def respond(self, capability: str, context: dict, config: ModelConfig) -> dict:
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        if self.fail_capability == capability and not self.failed:
            self.failed = True
            raise ModelFailure(f"模拟 {capability} 供应商超时")
        if capability == "plan":
            return self._plan(context)
        if capability == "judge":
            return self._judge(context)
        if capability == "explain":
            return self._explain(context)
        if capability == "generate":
            return self._generate(context)
        raise ModelFailure(f"未知能力：{capability}")

    @staticmethod
    def _inventory(context: dict) -> dict:
        return context.get("inventory") or {}

    @staticmethod
    def _tools(context: dict) -> list[dict]:
        return [item for item in MockModel._inventory(context).get("tools", []) if isinstance(item, dict)]

    @staticmethod
    def _observations(context: dict) -> list[dict]:
        return [item for item in context.get("observations", []) if isinstance(item, dict)]

    def _plan(self, context: dict) -> dict:
        tools = self._tools(context)
        observations = self._observations(context)
        if not tools:
            return {"action": "finish", "args": {"reason": "目录没有可用工具"}, "reason": "没有可检查的契约"}
        seen = {item.get("tool") for item in observations}
        failed = [item for item in observations if not item.get("ok")]
        if failed:
            tool = failed[-1]
            return {
                "action": "list_contracts",
                "args": {},
                "reason": f"上一步 {tool.get('tool')} 返回错误，改用目录清单确认可读范围",
            }
        if "list_contracts" not in seen:
            return {"action": "list_contracts", "args": {}, "reason": "先确认本次版本的真实工具清单"}
        risky = next((item for item in tools if item.get("side_effect") in {"write", "destructive"}), tools[0])
        if "read_schema" not in seen:
            return {"action": "read_schema", "args": {"contract_id": risky["contract_id"]},
                    "reason": "读取副作用最高工具的完整 schema 与来源指针"}
        return {"action": "finish", "args": {"reason": "已取得目录与 schema 证据，可以进入判断"},
                "reason": "证据足够，结束规划"}

    def _judge(self, context: dict) -> dict:
        tools = self._tools(context)
        evidence = context.get("extra", {}).get("evidence", {})
        runs = {item["contract_id"]: item for item in evidence.get("test_runs", [])}
        calls = {item["contract_id"]: item for item in evidence.get("mcp_calls", [])}
        judgments = []
        for tool in tools[:6]:
            contract_id = tool["contract_id"]
            refs = [{"kind": "schema", "id": contract_id, "pointer": tool.get("source_pointer", "")}]
            gap = "需要真实测试证据确认响应结构"
            verdict = "needs_review"
            if contract_id in runs:
                run = runs[contract_id]
                refs.append({"kind": "test_run", "id": run["id"], "pointer": run.get("url", "")})
                gap = "已有真实 HTTP 测试，仍需确认成功响应是否覆盖业务错误分支"
                verdict = "ready"
            if contract_id in calls:
                call = calls[contract_id]
                refs.append({"kind": "mcp_call", "id": call["id"], "pointer": call.get("endpoint", "")})
                gap = "已有 MCP 调用记录，仍需确认输出 schema 与智能体期望一致"
                verdict = "ready" if call.get("result_state") == "pass" else "needs_review"
            if tool.get("side_effect") in {"write", "destructive"}:
                verdict = "needs_review"
                gap = f"{gap}；该工具可能有副作用，调用必须保留人工确认"
            judgments.append({
                "contract_id": contract_id,
                "priority": "high" if tool.get("side_effect") in {"write", "destructive"} else "medium",
                "verdict": verdict,
                "gap": gap,
                "reason": "依据当前版本 schema、副作用声明和已有测试记录；没有记录的部分保持待核实。",
                "confidence": "medium",
                "evidence": refs,
            })
        return {"judgments": judgments, "uncertainties": ["未执行真实第三方服务", "模型质量未经真实 Key 验证"]}

    def _explain(self, context: dict) -> dict:
        tools = self._tools(context)
        evidence = context.get("extra", {}).get("evidence", {})
        runs = {item["contract_id"]: item for item in evidence.get("test_runs", [])}
        explanations = []
        for tool in tools[:4]:
            required = tool.get("required") or []
            contract_id = tool["contract_id"]
            refs = [{"kind": "schema", "id": contract_id, "pointer": tool.get("source_pointer", "")}]
            if contract_id in runs:
                refs.append({"kind": "test_run", "id": runs[contract_id]["id"],
                             "pointer": runs[contract_id].get("url", "")})
            explanations.append({
                "contract_id": contract_id,
                "question": f"{tool.get('name')} 的必填字段为什么不能省略？",
                "answer": (
                    f"当前 inputSchema 标记 {', '.join(required) or '无'} 为必填；"
                    "省略会被本地 schema 校验拒绝，尚未发送到外部服务。"
                    + (" 该判断同时有真实测试记录可回看。" if contract_id in runs else " 尚无真实测试记录。")
                ),
                "confidence": "high" if required else "medium",
                "evidence": refs,
            })
        return {"explanations": explanations,
                "uncertainties": ["字段的业务含义只能从描述推断，未向服务方确认"]}

    def _generate(self, context: dict) -> dict:
        tools = self._tools(context)
        evidence = context.get("extra", {}).get("evidence", {})
        runs = {item["contract_id"]: item for item in evidence.get("test_runs", [])}
        generated_tools = []
        for tool in tools[:8]:
            refs = [{"kind": "schema", "id": tool["contract_id"], "pointer": tool.get("source_pointer", "")}]
            if tool["contract_id"] in runs:
                refs.append({"kind": "test_run", "id": runs[tool["contract_id"]]["id"],
                             "pointer": runs[tool["contract_id"]].get("url", "")})
            generated_tools.append({
                "contract_id": tool["contract_id"],
                "agent_description": f"{tool.get('name')}：{tool.get('description') or '按 schema 调用'}",
                "argument_hint": "先填必填字段；写入或破坏性动作必须人工确认。",
                "example": {},
            })
        title = f"{self._inventory(context).get('title', '工具目录')} 接入包"
        return {
            "title": title,
            "summary": "按当前版本 schema、真实 HTTP 测试与 MCP 调用记录整理；未验证项保留在待核实中。",
            "tools": generated_tools,
            "sections": [
                {"heading": "来源版本", "body": (
                    f"版本 {self._inventory(context).get('revision_version')}，"
                    f"源哈希 {self._inventory(context).get('source_sha256', '')[:16]}…。"
                ), "refs": [{"kind": "source", "id": self._inventory(context).get("revision_id", ""), "pointer": ""}]},
                {"heading": "测试证据", "body": (
                    f"本版本有 {len(runs)} 个真实 HTTP 测试记录；未覆盖的工具不得写成已验证。"
                ), "refs": []},
                {"heading": "副作用边界", "body": "写入或破坏性工具仍需预览、人工确认和参数哈希绑定。", "refs": []},
            ],
            "regression_cases": [
                "必填字段缺失时必须被本地 schema 校验拦截，且不发出外部请求。",
                "写入工具未确认时不得执行。",
                "响应不符合声明 schema 时必须记录校验失败而不是标记通过。",
            ],
            "uncertainties": ["未执行真实第三方服务", "未使用真实模型 Key 验证输出质量"],
        }


def build_model(mode: str, transport: httpx.BaseTransport | None = None) -> OpenAICompatibleModel | MockModel:
    if mode.startswith("mock"):
        fail = os.environ.get("TOOL_DOCK_FAIL_CAPABILITY", "")
        if mode == "mock_fail_once" and not fail:
            fail = "judge"
        delay = float(os.environ.get("TOOL_DOCK_MOCK_DELAY", "0"))
        return MockModel(fail_capability=fail, delay_seconds=delay)
    return OpenAICompatibleModel(transport=transport)
