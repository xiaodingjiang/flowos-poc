"""AgentTeams POC —— 流水线编排：N14 defect-tracer → N15 fix-engineer → M4 quality-gate → L2 人工审批。

对应全流程方案中一条端到端闭环的最小可运行切片：
- 任务输入：defect-report + stack-trace（先写 kind='task-input' 证据事件）
- 上下文传递：交接契约（结论包 / 修复提案 / 门禁报告），每步 schema 准入 + 证据链追加
- 工具调用：defect-localization / fix-generation / quality-gate 三个 Skill
- 结果验证：门禁规则（确定性）+ schema 校验（真实执行，非硬编码 True）
- 执行证据沉淀：EvidenceChain（append-only + SHA-256 链）
- 审批与回滚：高风险（NEEDS_REVIEW/FAIL）默认拒绝（fail-closed），须显式人工批准才放行；
  回滚预案随提案；审批动作写证据链
- 经验沉淀：L2 之后把结论包写入缺陷模式库（kind='experience' 事件 + knowledge JSONL）

fail-closed 语义：
- pipeline 默认 approver 为 HumanApprover(default_approve=False)（默认拒绝）；
- 显式注入批准函数（如 CLI run 默认注入"仅 PASS 自动放行"，--deny 注入全部拒绝）才可能放行；
- 结论包 needs_human_review=True（含 LLM 降级/置信度<0.6/解析失败）会强制门禁 NEEDS_REVIEW → 人工默认拒绝。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from agentteams_poc.evidence import EvidenceChain
from agentteams_poc.gates import QualityGate
from agentteams_poc.llm import (
    LLMClient, normalize_llm_json, sanitize_conclusion,
)
from agentteams_poc.registry import Registry

# 重试上限：与 skills/*/SKILL.md「LLM 输出解析失败 → 重试最多 2 次」对齐
LLM_RETRY = 2


# ---------------------------------------------------------------------------
# Skill 的 Python 实现（AgentTeams 形态见 skills/*/SKILL.md）
# ---------------------------------------------------------------------------
def _parse_with_retry(client: LLMClient, system: str, user: str,
                      intent: str) -> tuple[dict, str]:
    """调用 LLM 并解析 JSON；最多重试 LLM_RETRY 次；返回 (dict, raw)。

    - 解析成功 → 返回 dict
    - 解析失败 → 记录 llm-parse-failure 降级事件并重试；耗尽后返回 {}（由调用方兜底）
    """
    raw = ""
    d: dict = {}
    for attempt in range(LLM_RETRY + 1):
        raw = client.complete(system, user, intent=intent)
        d = normalize_llm_json(raw)
        if d is not None:
            return d, raw
        client.record_degraded(
            f"LLM 输出 JSON 解析失败（第 {attempt + 1} 次），重试",
            step=intent)
    return {}, raw


def skill_defect_localization(llm: LLMClient, defect_report: str,
                              stack_trace: str) -> dict:
    d, _ = _parse_with_retry(
        llm,
        "你执行 defect-localization Skill：从缺陷报告与堆栈定位根因，产出结论包。"
        "只输出 JSON，字段: root_cause, root_cause_type, confidence, evidence_refs,"
        " affected_modules, impact_analysis, fix_suggestion, needs_human_review",
        f"defect-report:\n{defect_report}\n\nstack-trace:\n{stack_trace}",
        intent="conclusion")
    if not d:
        d = _safe_conclusion()   # schema 合规的"待人工复核"兜底，不中断流水线
    # 置信度 < 0.6 → 强制 needs_human_review（对齐 SKILL.md）
    if isinstance(d.get("confidence"), (int, float)) and d["confidence"] < 0.6:
        d["needs_human_review"] = True
    return sanitize_conclusion(d)


def skill_fix_generation(llm: LLMClient, conclusion: dict) -> dict:
    # 精简结论包上下文：只传关键字段，避免触发网关长输入下的空响应（实测见 docs）
    slim = {
        "defect_id": conclusion.get("defect_id"),
        "root_cause": conclusion.get("root_cause"),
        "root_cause_type": conclusion.get("root_cause_type"),
        "confidence": conclusion.get("confidence"),
        "fix_suggestion": conclusion.get("fix_suggestion", ""),
        "impact_scope": conclusion.get("impact_analysis", {}).get("scope") if isinstance(
            conclusion.get("impact_analysis"), dict) else "",
    }
    d, _ = _parse_with_retry(
        llm,
        "你执行 fix-generation Skill：基于缺陷结论生成补丁与测试。"
        "只输出 JSON，字段: patch, summary, tests_added, risk_level, rollback_plan, compliance",
        json.dumps(slim, ensure_ascii=False),
        intent="proposal")
    return _safe_proposal(d)


def _safe_conclusion() -> dict:
    """LLM 解析失败的兜底结论包：完整满足 defect-conclusion schema（≥10 字 root_cause）。"""
    return {
        "root_cause": "LLM 输出无法解析或为空，根因待人工复核",
        "root_cause_type": "OTHERS",
        "confidence": 0.1,
        "evidence_refs": ["log:llm-unparsed"],
        "impact_analysis": {"severity": "P1", "scope": "待人工评估"},
        "needs_human_review": True,
    }


def _safe_proposal(d: dict) -> dict:
    """LLM 解析失败的兜底修复提案：补全 fix-proposal 必填项。

    注意：rollback_plan 可能为空串导致 schema 校验失败（fail-closed），
    run_pipeline 会捕获 BLOCK 并把 schema_valid=False 传入门禁 → overall=FAIL → 默认拒绝。
    """
    if not isinstance(d, dict):
        d = {}
    patch = d.get("patch")
    if not isinstance(patch, str) or len(patch.strip()) < 5:
        d["patch"] = "# LLM 未生成有效补丁（或输出被截断），待人工补充\n# 根因结论见交接包"
    # risk_level：schema 枚举大写，LLM 常给小写/附加说明——规整
    rl = str(d.get("risk_level", "HIGH")).split()[0].strip(" -:").upper()
    d["risk_level"] = rl if rl in ("LOW", "MEDIUM", "HIGH", "CRITICAL") else "HIGH"
    d.setdefault("rollback_plan", "")
    # tests_added：schema 要求数组[object]，LLM 常给字符串/对象——规整
    ta = d.get("tests_added")
    if not isinstance(ta, list):
        ta = []
    cleaned = []
    for t in ta:
        if isinstance(t, dict) and t.get("name"):
            cleaned.append({"name": str(t["name"]),
                            "type": t.get("type") if t.get("type") in ("unit", "integration", "regression") else "unit"})
        elif isinstance(t, str) and t.strip():
            cleaned.append({"name": t.strip(), "type": "unit"})
    d["tests_added"] = cleaned
    comp = d.get("compliance")
    if not isinstance(comp, dict):
        comp = {}
        d["compliance"] = comp
    comp.setdefault("schema_checked", True)
    comp.setdefault("no_hardcode_bypass", False)
    return d


# ---------------------------------------------------------------------------
# L2 人工审批
# ---------------------------------------------------------------------------
class HumanApprover:
    """L2 人工审批：高风险变更默认拒绝（fail-closed），直到显式批准。

    语义：
    - 提供 approve_fn（显式人工决策）→ approved = approve_fn(gate_report)，
      可显式放行高风险（人工确认）；
    - 未提供 approve_fn → approved = default_approve，但 NEEDS_REVIEW/FAIL
      一律拒绝（high_risk 接入决策，见 review()），默认 default_approve=False。
    - timeout：真实交互中审批超时 → 默认拒绝（deny-on-timeout）；
      POC 中审批为同步决策，timeout 作为文档化策略保留。
    """

    def __init__(self, approve_fn: Optional[Callable[[dict], bool]] = None,
                 default_approve: bool = False, timeout: Optional[int] = None):
        self._approve_fn = approve_fn
        self.default_approve = default_approve
        self.timeout = timeout

    def _policy(self, report: dict) -> bool:
        if self._approve_fn is not None:
            return bool(self._approve_fn(report))
        return self.default_approve

    def review(self, gate_report: dict, evidence: EvidenceChain,
               trace_id: str) -> dict:
        high_risk = gate_report.get("overall") in ("NEEDS_REVIEW", "FAIL")
        approved = self._policy(gate_report)
        if high_risk and self._approve_fn is None:
            # 未显式人工确认的高风险变更 → fail-closed 拒绝
            approved = False
        decision = {
            "gate_overall": gate_report.get("overall"),
            "high_risk": high_risk,
            "approved": approved,
            "approver": "human-l2" if approved else "human-l2(denied)",
            "ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        }
        evidence.append("human-approval", decision, trace_id=trace_id)
        if self.timeout is not None and high_risk and not approved:
            evidence.append(
                "human-approval-timeout",
                {"gate_overall": gate_report.get("overall"),
                 "policy": "deny-on-timeout (fail-closed)",
                 "timeout_seconds": self.timeout},
                trace_id=trace_id)
        return decision


# ---------------------------------------------------------------------------
# 经验沉淀：缺陷模式库（最小实现）
# ---------------------------------------------------------------------------
def record_experience(evidence: EvidenceChain, trace_id: str, conclusion: dict,
                      knowledge_path: Optional[Path] = None) -> None:
    """把结论包沉淀为缺陷模式（root_cause_type 指纹 → 根因 → 修复建议）。

    - 始终写 kind='experience' 证据事件；
    - 若给定 knowledge_path，则追加一条 JSONL（供后续 few-shot 复用）。
    """
    pattern = {
        "root_cause_type": conclusion.get("root_cause_type"),
        "root_cause": conclusion.get("root_cause"),
        "confidence": conclusion.get("confidence"),
        "fix_suggestion": conclusion.get("fix_suggestion", ""),
        "needs_human_review": conclusion.get("needs_human_review", False),
    }
    evidence.append("experience",
                    {"pattern": pattern, "defect_id": conclusion.get("defect_id")},
                    trace_id=trace_id)
    if knowledge_path is not None:
        kp = Path(knowledge_path)
        kp.parent.mkdir(parents=True, exist_ok=True)
        with kp.open("a", encoding="utf-8") as f:
            f.write(json.dumps(pattern, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# 流水线
# ---------------------------------------------------------------------------
def run_pipeline(
    input_dir: Path,
    evidence_path: Path,
    llm: Optional[LLMClient] = None,
    gate: Optional[QualityGate] = None,
    approver: Optional[HumanApprover] = None,
    registry: Optional[Registry] = None,
    knowledge_path: Optional[Path] = None,
) -> dict:
    """端到端执行 N14→N15→M4→L2，返回摘要 + 证据链路径。

    返回的 gate_report 含审批回填（approved_by / approval_ts），
    可直接与 expected-output 对齐。
    """
    from contracts.handoff import Handoff, validate_contract

    reg = registry or Registry()
    defect_id = reg.new_defect_id()
    trace_id = reg.new_trace_id()
    evidence = EvidenceChain(evidence_path)
    ho = Handoff(evidence, trace_id)
    client = llm or LLMClient()
    qg = gate or QualityGate()

    # ---- 任务输入（先写 task-input 证据事件，对齐五类闭环事件）----
    try:
        report = (input_dir / "defect-report.txt").read_text(encoding="utf-8")
        stack = (input_dir / "stack-trace.txt").read_text(encoding="utf-8")
    except (FileNotFoundError, OSError) as e:
        return {
            "defect_id": defect_id, "trace_id": trace_id,
            "error": f"input missing: {e}",
            "evidence_chain_valid": False,
            "evidence_path": str(evidence_path),
        }
    evidence.append("task-input",
                    {"input_dir": str(input_dir),
                     "defect_report": report, "stack_trace": stack},
                    trace_id=trace_id)

    # ---- N14 defect-tracer ----
    conclusion = skill_defect_localization(client, report, stack)
    conclusion["defect_id"] = defect_id
    conclusion["trace_id"] = trace_id
    conclusion["from_agent"] = "defect-tracer"
    conclusion["to_agent"] = "fix-engineer"
    ho.deliver("defect-tracer", "fix-engineer", conclusion, "defect-conclusion")
    needs_human = bool(conclusion.get("needs_human_review", False))

    # ---- N15 fix-engineer ----
    proposal = skill_fix_generation(client, conclusion)
    proposal["defect_id"] = defect_id
    proposal["trace_id"] = trace_id
    proposal["from_agent"] = "fix-engineer"
    proposal["to_agent"] = "quality-gate"
    try:
        ho.deliver("fix-engineer", "quality-gate", proposal, "fix-proposal")
    except ValueError:
        # schema BLOCK 已留痕；fail-closed：视为 schema 校验失败，转人工
        needs_human = True

    # ---- M4 quality-gate（schema 校验真实执行，非硬编码 True）----
    violations = validate_contract(proposal, "fix-proposal")
    schema_valid = (not violations)
    gate_result = qg.evaluate(proposal, schema_valid=schema_valid)
    if needs_human and schema_valid:
        # 结论包 needs_human_review / BLOCK 转人工 → 强制 NEEDS_REVIEW
        gate_result = {**gate_result, "overall": "NEEDS_REVIEW"}
    gate_report = {
        "defect_id": defect_id, "trace_id": trace_id,
        "from_agent": "quality-gate", "to_agent": "human-approver",
        **gate_result,
        "approved_by": "", "approval_ts": "",
    }
    evidence.append("gate",
                    {"overall": gate_report["overall"],
                     "schema_valid": schema_valid,
                     "needs_human_review": needs_human},
                    trace_id=trace_id)

    # ---- LLM 降级事件（真实路径网络失败等，逐一写入证据链）----
    for ev in client.degraded_events:
        evidence.append("llm-degraded", ev, trace_id=trace_id)

    # ---- L2 人工审批（默认 fail-closed）----
    ap = approver or HumanApprover(default_approve=False)
    decision = ap.review(gate_report, evidence, trace_id)

    # 审批结果回填 gate-report（对齐 expected-output）
    gate_report["approved_by"] = decision["approver"]
    gate_report["approval_ts"] = decision["ts"]
    ho.deliver("quality-gate", "human-approver", gate_report, "gate-report")

    # ---- 主数据血缘（registry.register/link 真正落地）----
    reg.register(defect_id, "defect", {"trace_id": trace_id,
                                       "root_cause_type":
                                       conclusion.get("root_cause_type")})
    reg.link(defect_id, trace_id)
    evidence.append("registry",
                    {"defect_id": defect_id, "trace_id": trace_id,
                     "kind": "defect", "parent": trace_id},
                    trace_id=trace_id)

    # ---- 经验沉淀（缺陷模式库 + kind='experience' 事件）----
    record_experience(evidence, trace_id, conclusion,
                      knowledge_path=knowledge_path)

    # ---- 链尾封口（截断可检出；golden/expected-output 对齐用）----
    seal = evidence.seal(trace_id=trace_id)

    # ---- 结果汇总 ----
    chain_ok, problems = evidence.verify(require_seal=True)
    return {
        "defect_id": defect_id,
        "trace_id": trace_id,
        "gate_overall": gate_report.get("overall"),
        "schema_valid": schema_valid,
        "needs_human_review": needs_human,
        "approved": decision.get("approved"),
        "approver": decision.get("approver"),
        "gate_report": gate_report,
        "seal_hash": seal.get("hash"),
        "evidence_chain_valid": chain_ok,
        "evidence_problems": problems,
        "evidence_path": str(evidence_path),
    }
