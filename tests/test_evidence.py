import os
import sys
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.agentteams_poc.evidence import EvidenceChain  # noqa: E402


def test_evidence_append_and_verify(tmp_path):
    path = tmp_path / "ev.jsonl"
    chain = EvidenceChain(path)
    r1 = chain.append("task-input", {"from": "user"})
    r2 = chain.append("handoff", {"from": "defect-tracer", "to": "fix-engineer"},
                      trace_id="tr-1")
    assert r1["hash"] and r2["hash"]
    assert r2["prev_hash"] == r1["hash"]
    ok, problems = chain.verify()
    assert ok, problems


def test_evidence_tamper_detected(tmp_path):
    path = tmp_path / "ev.jsonl"
    chain = EvidenceChain(path)
    chain.append("a", {"x": 1})
    chain.append("b", {"x": 2})
    # 篡改第一条记录内容
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["data"]["x"] = 999
    path.write_text(json.dumps(first, ensure_ascii=False) + "\n" + "\n".join(lines[1:]),
                    encoding="utf-8")
    ok, problems = chain.verify()
    assert not ok
    assert any("hash mismatch" in p for p in problems)


def test_evidence_append_restores_prev(tmp_path):
    """重开链后仍从最后一条 hash 续接。"""
    path = tmp_path / "ev.jsonl"
    c1 = EvidenceChain(path)
    c1.append("a", {"v": 1})
    c2 = EvidenceChain(path)
    r = c2.append("b", {"v": 2})
    ok, problems = EvidenceChain(path).verify()
    assert ok, problems
    assert r["prev_hash"]  # 续接正确
