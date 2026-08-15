"""审计导出测试：报告装配、完整性校验、导出文件结构。"""
from __future__ import annotations

import json
from pathlib import Path

from agentteams_poc.audit_export import build_audit_report


GOLDEN = Path(__file__).resolve().parents[1] / "evidence" / "run-golden.jsonl"


def test_build_report_golden():
    if not GOLDEN.exists():
        return
    r = build_audit_report(GOLDEN)
    meta = r["audit_report"]
    assert meta["defect_id"].startswith("DF-")
    assert meta["evidence_chain"]["integrity"] == "valid"
    assert meta["evidence_chain"]["record_count"] >= 9
    assert meta["handoff_count"] >= 3  # 三次交接
    # 审批留痕可回答"谁在什么时候批了什么"
    assert meta["decisions"]["gate_overall"] in ("PASS", "NEEDS_REVIEW", "FAIL")
    assert meta["decisions"]["approved_by"]
    assert meta["timeline"]["approval_ts"]
    # seal 封口存在
    assert meta["evidence_chain"]["seal_hash"]


def test_export_file_writable(tmp_path):
    if not GOLDEN.exists():
        return
    r = build_audit_report(GOLDEN)
    out = tmp_path / "audit.json"
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    back = json.loads(out.read_text(encoding="utf-8"))
    assert back["audit_report"]["defect_id"].startswith("DF-")


def test_integrity_detects_tamper(tmp_path):
    if not GOLDEN.exists():
        return
    tampered = tmp_path / "tampered.jsonl"
    lines = GOLDEN.read_text(encoding="utf-8").splitlines()
    lines[2] = lines[2].replace('"data": {', '"data": {"tampered": 1,')
    tampered.write_text("\n".join(lines) + "\n", encoding="utf-8")
    r = build_audit_report(tampered)
    assert r["audit_report"]["evidence_chain"]["integrity"] == "INVALID"
