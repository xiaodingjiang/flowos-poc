import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from agentteams_poc.gates import QualityGate  # noqa: E402
from agentteams_poc.llm import LLMClient  # noqa: E402
from agentteams_poc.pipeline import HumanApprover, run_pipeline  # noqa: E402
from agentteams_poc.registry import Registry  # noqa: E402

SCENARIO = Path(__file__).parent.parent / "scenarios" / "order-pay-fail"


def test_pipeline_end_to_end_mock(tmp_path):
    """集成测试：mock LLM 全链路 N14→N15→M4→L2。"""
    evidence_path = tmp_path / "run.jsonl"
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=evidence_path,
        llm=LLMClient(),            # 默认 mock
        gate=QualityGate(),
        registry=Registry(),
        approver=HumanApprover(approve_fn=lambda r: r.get("overall") == "PASS"),
    )
    assert result["defect_id"].startswith("DF-")
    assert result["evidence_chain_valid"] is True
    assert result["gate_overall"] in ("PASS", "NEEDS_REVIEW")
    assert evidence_path.exists()


def test_pipeline_evidence_contains_three_handoffs(tmp_path):
    from agentteams_poc.evidence import EvidenceChain

    evidence_path = tmp_path / "run2.jsonl"
    run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=evidence_path,
        llm=LLMClient(),
        approver=HumanApprover(approve_fn=lambda r: r.get("overall") == "PASS"),
    )
    kinds = []
    for line in evidence_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            kinds.append(__import__("json").loads(line)["kind"])
    # 至少包含 3 次交接 + 1 次人工审批
    assert kinds.count("handoff") >= 3
    assert any(k == "human-approval" for k in kinds)


def test_pipeline_human_deny_fail_closed(tmp_path):
    """默认拒绝（fail-closed）：高风险不通过时审批留痕且 approved=False。"""
    from agentteams_poc.pipeline import HumanApprover

    evidence_path = tmp_path / "run3.jsonl"
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=evidence_path,
        llm=LLMClient(),
        approver=HumanApprover(default_approve=False),
    )
    assert result["approved"] is False
