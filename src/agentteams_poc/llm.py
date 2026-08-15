"""AgentTeams POC —— LLM 适配层（OpenAI 兼容；可 mock；确定性降级）。

设计决策（对齐用户"LLM Key 走 .claude 配置里的 OpenAI 兼容网关"的约束）：
- 只要求 OpenAI 兼容的 `/v1/chat/completions` 接口 + Base URL + Key；
- MOCK 模式保留：无网/无 Key 时确定性输出，保证测试与演示可复现；
- 真实调用：LLM_MOCK=0 时走网关。任何网络/鉴权/解析失败都会自动降级为
  确定性结果（docstring 承诺真实生效），并把降级事件交给流水线写入证据链
  （kind='llm-degraded'），保证流水线不因网络中断而崩溃；
- 真实 Key 不入库：未配置 LLM_API_KEY 时 _chat 会 401，complete() 捕获后
  降级为确定性结果（fail-safe）；不提供任何示例/默认密钥；
- 真实输出可能不完全符合本地枚举（如根因类型出现 ENUM_MAPPING_ERROR 而非本地
  OTHERS），因此本层对 LLM 输出做"归一化 + 兜底"：不修改原始输出，但确保
  schema 校验不因新枚举值而失败。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Optional

DEFAULT_TIMEOUT = 60
# 真实 LLM 可能产出本地枚举之外的根因类型，一律归一化为 OTHERS（保留原文在 root_cause）
KNOWN_ROOT_CAUSE_TYPES = {
    "NPE", "TYPE_CONTRACT_DRIFT", "CONNECTION_LEAK", "RACE_CONDITION",
    "CONFIG_CHANGE", "MEMORY_LEAK", "OTHERS",
}


def _load_config() -> dict:
    """从环境变量读取 OpenAI 兼容配置。

    关键：api_key 无默认值。未配置 LLM_API_KEY 且非 mock 时，_chat 会 401，
    complete() 捕获后降级为确定性结果（fail-safe）。若希望真实路径 fail-fast，
    可在调用前自行校验 os.environ.get('LLM_API_KEY')。
    """
    return {
        "base_url": os.environ.get(
            "LLM_BASE_URL", "https://llm-gateway.speediance.com/v1"),
        "api_key": os.environ.get("LLM_API_KEY", ""),
        "model": os.environ.get("LLM_MODEL", "deepseek-v4-flash-max"),
        "mock": os.environ.get("LLM_MOCK", "1").lower() in ("1", "true", "yes"),
    }


def _chat(base_url: str, api_key: str, model: str, messages: list[dict],
          max_tokens: int = 8000) -> str:
    """OpenAI 兼容 chat completions 调用。

    注意：本网关为"推理型"模型，reasoning 与 content 共享 max_tokens 预算；
    max_tokens 需给足（默认 8000），否则 content 会被截断（finish=length，content 为空）。
    """
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    })
    with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def normalize_llm_json(text: str) -> dict:
    """解析 LLM 返回的 JSON；兼容 markdown 代码块包裹；失败返回 None。"""
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        # 去掉 ```json ... ```
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        t = "\n".join(lines).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        # 尝试截取第一个 { 到最后一个 }
        a, b = t.find("{"), t.rfind("}")
        if 0 <= a < b:
            try:
                return json.loads(t[a:b + 1])
            except json.JSONDecodeError:
                return None
        return None


def sanitize_conclusion(d: dict) -> dict:
    """把 LLM 产出的结论包归一化到本地 schema 枚举，保证交接准入不因新枚举失败。"""
    if not isinstance(d, dict) or not d:
        # 调用失败/空输出兜底：产出合规的"待人工复核"结论，保证流水线不中断
        return {
            "root_cause": "根因未能由 LLM 自动判定（模型调用失败或输出为空），需人工复核",
            "root_cause_type": "OTHERS",
            "confidence": 0.1,
            "evidence_refs": ["log:llm-call-failed"],
            "impact_analysis": {"severity": "P1", "scope": "待人工评估"},
            "needs_human_review": True,
        }
    out = dict(d)
    rt = out.get("root_cause_type")
    if rt not in KNOWN_ROOT_CAUSE_TYPES:
        # 不丢信息：原文并入 root_cause，类型归 OTHERS
        out["root_cause_type"] = "OTHERS"
        rc = str(out.get("root_cause", "")).strip()
        out["root_cause"] = (f"[raw_type={rt}] {rc}" if rc else f"[raw_type={rt}]")
    # 兜底必填字段（除 defect_id/trace_id/from/to 由 pipeline 注入，其余若缺给默认）
    out.setdefault("confidence", 0.5)
    # confidence：schema 要求 number[0,1]，LLM 常给字符串/越界——规整
    conf = out.get("confidence")
    try:
        conf_f = float(conf)
        out["confidence"] = min(max(conf_f, 0.0), 1.0)
    except (TypeError, ValueError):
        out["confidence"] = 0.5
    out.setdefault("evidence_refs", ["log:llm-raw"])
    out.setdefault("needs_human_review", False)
    # evidence_refs：schema 要求数组且每项以 stack-trace/repo/log/test: 开头——
    # LLM 常给"原始引用串"（如 'DEF-8843'），无法通过则统一包装为可追溯的日志引用
    refs = out.get("evidence_refs")
    fixed_refs = []
    if isinstance(refs, list):
        for r in refs:
            if isinstance(r, str) and r.startswith(("stack-trace:", "repo:", "log:", "test:")):
                fixed_refs.append(r)
            elif isinstance(r, str) and r.strip():
                fixed_refs.append("log:" + r.strip())
            else:
                fixed_refs.append("log:llm-raw")
    out["evidence_refs"] = fixed_refs or ["log:llm-raw"]
    # impact_analysis：schema 要求 object{severity,scope}，LLM 常给字符串/缺字段——规整
    ia = out.get("impact_analysis")
    if not isinstance(ia, dict):
        ia = {"severity": "P1", "scope": str(ia) if ia else "待评估"}
    ia.setdefault("severity", "P1")
    ia.setdefault("scope", "待评估")
    if ia["severity"] not in ("P0", "P1", "P2", "P3"):
        ia["severity"] = "P1"
    out["impact_analysis"] = ia
    return out


class LLMClient:
    """统一 LLM 客户端。mock=True 时返回内置确定性响应（不联网）。

    真实路径（mock=False）任何异常（网络/超时/鉴权/解析/缺字段）都会：
    1. 重试 1 次；
    2. 仍失败则返回空串（由调用方归一化/兜底），并记录降级事件；
    3. 降级事件可通过 degraded_events 由流水线写入证据链（kind='llm-degraded'）。
    """

    def __init__(self, cfg: Optional[dict] = None):
        self.cfg = cfg or _load_config()
        self.mock = self.cfg.get("mock", True)
        self._degraded_events: list[dict] = []

    @property
    def degraded_events(self) -> list[dict]:
        """本次调用过程中发生的降级事件（供流水线写入证据链）。"""
        return list(self._degraded_events)

    def record_degraded(self, reason: str, exc: Optional[BaseException] = None,
                        step: str = "") -> None:
        """记录一次降级/解析失败事件（供流水线写入证据链 kind='llm-degraded'）。"""
        self._degraded_events.append({
            "reason": reason,
            "step": step,
            "exc": f"{type(exc).__name__}: {exc}" if exc else "",
        })

    def _record_degraded(self, reason: str, exc: Optional[BaseException] = None,
                         step: str = "") -> None:
        self.record_degraded(reason, exc=exc, step=step)

    def complete(self, system: str, user: str,
                 max_tokens: int = 8000, intent: str = "") -> str:
        if self.mock:
            return self._mock_complete(intent, system, user)
        for attempt in range(2):
            try:
                return _chat(self.cfg["base_url"], self.cfg.get("api_key", ""),
                             self.cfg["model"], [
                                 {"role": "system", "content": system},
                                 {"role": "user", "content": user},
                             ], max_tokens=max_tokens)
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, KeyError, json.JSONDecodeError) as e:
                # 网络/超时/鉴权(401)/响应缺 choices/JSON 解析失败 → 记降级，重试
                self._record_degraded(f"llm call failed (attempt {attempt + 1}/2)",
                                      exc=e, step=intent)
                continue
            except Exception as e:  # 其它意外异常同样降级，不崩溃
                self._record_degraded(f"llm unexpected error (attempt {attempt + 1}/2)",
                                      exc=e, step=intent)
                continue
        self._record_degraded("llm call exhausted retries; falling back to "
                              "deterministic result", step=intent)
        return ""   # 调用失败返回空串，由调用方归一化/兜底（确定性降级）

    # --- mock：确定性、schema 合规的输出 ------------------------------
    def _mock_complete(self, intent: str, system: str, user: str) -> str:
        if intent == "conclusion" or "defect-localization" in (
                system + " " + user).lower():
            return json.dumps({
                "root_cause": "订单状态字段从 String 改为枚举，4 处调用方未同步契约",
                "root_cause_type": "TYPE_CONTRACT_DRIFT",
                "confidence": 0.87,
                "evidence_refs": [
                    "stack-trace:scenarios/order-pay-fail/input/repo-bundle/logs/PaymentStatusNPE.txt",
                    "repo:scenarios/order-pay-fail/input/repo-bundle/src/main/java/com/example/order/PaymentService.java",
                    "repo:scenarios/order-pay-fail/input/repo-bundle/src/main/java/com/example/order/PaymentStatus.java",
                ],
                "affected_modules": ["order-service", "payment-service", "billing-service"],
                "impact_analysis": {"severity": "P1", "scope": "订单支付链路",
                                    "blast_radius": 17},
                "fix_suggestion": "同步枚举契约到全部调用方，并补编译期契约检查",
                "needs_human_review": False,
            }, ensure_ascii=False)
        if intent == "proposal" or "fix-generation" in (system + " " + user).lower():
            return json.dumps({
                "patch": "--- a/order-service/src/PaymentService.java\n+++ b/order-service/src/PaymentService.java\n@@ -42,7 +42,7 @@\n-    String status = order.getStatus().toString();\n+    PaymentStatus status = PaymentStatus.from(order.getStatus());",
                "summary": "将订单状态从 String 直转改为枚举契约解析",
                "tests_added": [{"name": "test_payment_status_contract", "type": "unit"},
                                {"name": "test_order_status_enum_roundtrip", "type": "regression"}],
                "risk_level": "MEDIUM",
                "rollback_plan": "回滚该 commit，保留枚举契约兼容层",
                "compliance": {"schema_checked": True,
                               "no_hardcode_bypass": True,
                               "note": "全量调用方已同步"},
            }, ensure_ascii=False)
        return json.dumps({"status": "ok", "message": "mock response"},
                          ensure_ascii=False)
