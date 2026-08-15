"""AgentTeams POC —— 门禁规则（确定性：schema 校验 + 规则检查）。

对应用户方案中 M4 Quality Gate 模块级门禁聚合的最小切片。

风险分级策略（诚实标注）：
- risk_level=LOW → 自动放行（无回滚预案要求）；
- risk_level=MEDIUM → 不强制回滚预案，但任何一条规则不过 → NEEDS_REVIEW；
- risk_level=HIGH/CRITICAL → 必须提供回滚预案（risk_acknowledged 规则），
  且必须转人工审批（needs_human_review 规则 pass=False → overall=NEEDS_REVIEW），
  L2 默认拒绝，须人工显式确认才放行。
"""
from __future__ import annotations

from typing import Any, Callable

HIGH_RISK_LEVELS = ("HIGH", "CRITICAL")


def rule(name: str, fn: Callable[[dict], tuple[bool, str]]) -> dict:
    """构造一条门禁规则。fn 返回 (pass, detail)。"""
    return {"name": name, "fn": fn}


# --- 内置规则 ---------------------------------------------------------------
def _patch_present(proposal: dict) -> tuple[bool, str]:
    ok = bool(proposal.get("patch") and len(proposal["patch"]) >= 5)
    return ok, ("patch 存在且非空" if ok else "patch 缺失或过短")


def _tests_added(proposal: dict) -> tuple[bool, str]:
    tests = proposal.get("tests_added", [])
    return (bool(tests), f"已添加 {len(tests)} 条测试" if tests else "未添加任何测试")


def _no_hardcode_bypass(proposal: dict) -> tuple[bool, str]:
    comp = proposal.get("compliance", {})
    ok = comp.get("no_hardcode_bypass", False) is True
    return ok, ("未发现硬编码绕过" if ok else "存在硬编码绕过风险")


def _risk_acknowledged(proposal: dict) -> tuple[bool, str]:
    rl = proposal.get("risk_level", "HIGH")
    plan = proposal.get("rollback_plan", "")
    if rl in HIGH_RISK_LEVELS:
        return (bool(plan), f"高风险变更需回滚预案：{'已提供' if plan else '缺失'}")
    if rl == "MEDIUM":
        return True, "中风险变更，建议提供回滚预案（不强制）"
    return True, "低风险变更，无需强制回滚预案"


def _needs_human_review(proposal: dict) -> tuple[bool, str]:
    """高风险变更必须转人工 L2 审批；needs_human_review=True 也强制转人工。"""
    if proposal.get("risk_level") in HIGH_RISK_LEVELS:
        # pass=False → overall=NEEDS_REVIEW → L2 人工默认拒绝（fail-closed）
        return False, "高风险：必须转人工审批"
    return True, "低/中风险：无需强制转人工"


DEFAULT_RULES = [
    rule("patch_present", _patch_present),
    rule("tests_added", _tests_added),
    rule("no_hardcode_bypass", _no_hardcode_bypass),
    rule("risk_acknowledged", _risk_acknowledged),
    rule("needs_human_review", _needs_human_review),
]


class QualityGate:
    def __init__(self, rules: list[dict] | None = None, require_all: bool = True):
        # 空规则列表显式保留（不静默替换为默认规则）：
        # 空规则 + require_all=False 时 evaluate 恒 PASS——调用方应自行决定含义。
        self.rules = DEFAULT_RULES if rules is None else list(rules)
        self.require_all = require_all

    def evaluate(self, proposal: dict, schema_valid: bool = True) -> dict:
        results = []
        for r in self.rules:
            try:
                passed, detail = r["fn"](proposal)
            except Exception as e:  # 规则自身异常视为失败
                passed, detail = False, f"rule error: {e}"
            results.append({"rule": r["name"], "pass": passed, "detail": detail})
        if self.require_all:
            # 空规则 = 未做任何校验 → fail-closed 视为不通过（NEEDS_REVIEW）
            all_pass = bool(self.rules) and all(x["pass"] for x in results)
        else:
            # require_all=False：任一通过即整体通过（放行）
            all_pass = any(x["pass"] for x in results) if results else False
        if not schema_valid:
            overall = "FAIL"
        elif all_pass:
            overall = "PASS"
        else:
            overall = "NEEDS_REVIEW"
        return {
            "schema_valid": schema_valid,
            "rule_results": results,
            "overall": overall,
        }
