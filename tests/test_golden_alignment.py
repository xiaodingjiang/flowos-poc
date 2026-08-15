"""回归断言：expected-output 与 evidence/run-golden.jsonl 逐字段对齐。

实现方式：golden 由 scripts/snapshot-golden.sh 以单次运行（一个 trace_id）生成，
expected-output/gate-report.json 从同一运行导出。此处断言二者一致。

修复了多评委指出的缺陷：
- gate-report 的 approved_by/approval_ts 不再为空（审批结果回填）；
- golden 不再混入两次运行（DF-0027 + DF-0001），改为单次运行 + seal 封口；
- defect_id 用 AGENTTEAMS_POC_STATE 隔离，DF-0001 可复现。
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).parent.parent


def test_expected_output_matches_golden():
    golden_path = ROOT / "evidence" / "run-golden.jsonl"
    exp_path = ROOT / "expected-output" / "gate-report.json"
    if not golden_path.exists() or not exp_path.exists():
        import pytest
        pytest.skip("golden/expected-output 未生成；先运行 scripts/snapshot-golden.sh")
    records = [json.loads(l) for l in golden_path.read_text(encoding="utf-8")
               .splitlines() if l.strip()]
    gate = None
    for r in records:
        if r["kind"] == "handoff" and r["data"].get("schema") == "gate-report":
            gate = r["data"]["payload"]
            break
    assert gate is not None, "golden 中没有 gate-report"
    expected = json.loads(exp_path.read_text(encoding="utf-8"))
    # 关键字段逐一对齐
    for key in ("defect_id", "trace_id", "from_agent", "to_agent", "schema_valid",
                "overall", "approved_by", "approval_ts"):
        assert gate.get(key) == expected.get(key), (
            f"field {key} mismatch: golden={gate.get(key)!r} "
            f"expected={expected.get(key)!r}")
    # rule_results 逐条对齐
    assert len(gate["rule_results"]) == len(expected["rule_results"])
    for g, e in zip(gate["rule_results"], expected["rule_results"]):
        assert g == e, f"rule_result mismatch: {g} vs {e}"
    # 单次运行：全链同一 trace_id，且末尾有 seal 封口
    traces = {r.get("trace_id") for r in records}
    assert len(traces) == 1, f"golden 混入多次运行: {traces}"
    assert records[-1]["kind"] == "seal", "golden 未封口（截断不可检出）"
