import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from contracts.handoff import (  # noqa: E402
    EvidenceChain, Handoff, validate_contract,
)


def _conclusion_payload():
    return {
        "defect_id": "DF-0001", "trace_id": "tr-1",
        "from_agent": "defect-tracer", "to_agent": "fix-engineer",
        "root_cause": "订单状态枚举契约未同步到 4 处调用方，导致 NPE",
        "root_cause_type": "TYPE_CONTRACT_DRIFT",
        "confidence": 0.87,
        "evidence_refs": ["stack-trace:PaymentStatusNPE.txt", "repo:PaymentService.java"],
        "needs_human_review": False,
    }


def test_schema_valid_passes():
    errors = validate_contract(_conclusion_payload(), "defect-conclusion")
    assert errors == []


def test_schema_missing_required():
    p = _conclusion_payload()
    del p["root_cause"]
    errors = validate_contract(p, "defect-conclusion")
    assert any("root_cause" in e for e in errors)


def test_schema_rejects_bad_type():
    p = _conclusion_payload()
    p["root_cause_type"] = "NOT_A_TYPE"
    errors = validate_contract(p, "defect-conclusion")
    # enum 拒绝：报错信息会包含被拒绝的值 'NOT_A_TYPE'
    assert errors, "expected enum rejection"
    assert any("NOT_A_TYPE" in e for e in errors)


def test_handoff_deliver_writes_evidence(tmp_path):
    path = tmp_path / "ev.jsonl"
    chain = EvidenceChain(path)
    ho = Handoff(chain, trace_id="tr-1")
    rec = ho.deliver("defect-tracer", "fix-engineer",
                     _conclusion_payload(), "defect-conclusion")
    assert rec["status"] == "ACCEPTED"
    ok, problems = chain.verify()
    assert ok, problems


def test_handoff_blocked_on_invalid(tmp_path):
    path = tmp_path / "ev.jsonl"
    chain = EvidenceChain(path)
    ho = Handoff(chain, trace_id="tr-1")
    bad = _conclusion_payload()
    bad["confidence"] = 2.0  # 超上限
    try:
        ho.deliver("defect-tracer", "fix-engineer", bad, "defect-conclusion")
        raised = False
    except ValueError as e:
        raised = True
        assert "BLOCKED" in str(e)
    assert raised
    # 被 BLOCK 的交接也留痕（审计）
    ok, problems = chain.verify()
    assert ok, problems
