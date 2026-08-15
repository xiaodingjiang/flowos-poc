import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agentteams_poc.gates import DEFAULT_RULES, QualityGate  # noqa: E402


def _proposal(**over):
    base = {
        "patch": "--- a/src/X.java\n+++ b/src/X.java\n@@\n+ fix",
        "tests_added": [{"name": "t1", "type": "unit"}],
        "risk_level": "LOW",
        "rollback_plan": "revert",
        "compliance": {"schema_checked": True, "no_hardcode_bypass": True},
    }
    base.update(over)
    return base


def test_gate_pass():
    g = QualityGate()
    r = g.evaluate(_proposal(), schema_valid=True)
    assert r["overall"] == "PASS"


def test_gate_blocks_missing_patch():
    g = QualityGate()
    r = g.evaluate(_proposal(patch=""), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"


def test_gate_blocks_no_tests():
    g = QualityGate()
    r = g.evaluate(_proposal(tests_added=[]), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"


def test_gate_fails_schema():
    g = QualityGate()
    r = g.evaluate(_proposal(), schema_valid=False)
    assert r["overall"] == "FAIL"


def test_gate_high_risk_requires_rollback():
    g = QualityGate()
    r = g.evaluate(_proposal(risk_level="HIGH", rollback_plan=""), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"


def test_gate_high_risk_with_rollback_still_needs_human():
    """HIGH + 有回滚预案 → risk_acknowledged 通过，但 needs_human_review 规则 pass=False → NEEDS_REVIEW。"""
    g = QualityGate()
    r = g.evaluate(_proposal(risk_level="HIGH", rollback_plan="revert"), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"
    hr = next(x for x in r["rule_results"] if x["rule"] == "needs_human_review")
    assert hr["pass"] is False


def test_gate_medium_not_human():
    g = QualityGate()
    r = g.evaluate(_proposal(risk_level="MEDIUM"), schema_valid=True)
    hr = next(x for x in r["rule_results"] if x["rule"] == "needs_human_review")
    assert hr["pass"] is True
    assert r["overall"] == "PASS"


def test_gate_empty_rules_preserved():
    """rules=[] 不再被静默替换为默认规则；require_all=True 空规则 → NEEDS_REVIEW。"""
    g = QualityGate(rules=[])
    assert g.rules == []
    r = g.evaluate(_proposal(), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"


def test_gate_require_all_false_any_semantics():
    """require_all=False：任一规则通过即放行（any 语义）。"""
    g = QualityGate(rules=[DEFAULT_RULES[0]], require_all=False)
    r = g.evaluate(_proposal(), schema_valid=True)
    assert r["overall"] == "PASS"
    # 全部失败 → 不通过
    g2 = QualityGate(rules=[DEFAULT_RULES[0]], require_all=False)
    r2 = g2.evaluate(_proposal(patch=""), schema_valid=True)
    assert r2["overall"] == "NEEDS_REVIEW"


def test_gate_rule_exception_marks_fail(tmp_path):
    def boom(_p):
        raise RuntimeError("boom")
    g = QualityGate(rules=[{"name": "boom", "fn": boom}])
    r = g.evaluate(_proposal(), schema_valid=True)
    assert r["overall"] == "NEEDS_REVIEW"
    assert r["rule_results"][0]["pass"] is False
    assert "rule error" in r["rule_results"][0]["detail"]
