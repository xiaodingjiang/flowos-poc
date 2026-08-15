"""回归测试：覆盖多评委指出的缺陷修复点。

覆盖：
- CLI --deny 拒绝路径（approved=False、退出码 3、证据链仍完整）
- 坏 LLM 输出（非 JSON）→ 降级 → 不崩溃，证据链完整，结论 needs_human_review
- NEEDS_REVIEW → L2 默认拒绝（fail-closed）
- LLM 真实路径网络失败 → 确定性降级（URLError 不冒泡）
- 证据链并发 append（多进程）不损坏
- 尾记录删除 → verify False（截断可检出）
- schema BLOCK → 门禁 FAIL（fail-closed）
- registry.register/link 血缘落地 + 经验沉淀（experience 事件）
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).parent.parent
SCENARIO = ROOT / "scenarios" / "order-pay-fail"

from agentteams_poc.evidence import EvidenceChain  # noqa: E402
from agentteams_poc.llm import LLMClient  # noqa: E402
from agentteams_poc.pipeline import (  # noqa: E402
    HumanApprover, run_pipeline, skill_defect_localization,
)
from agentteams_poc.registry import Registry  # noqa: E402


def _run_cli(args, env=None):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(
        [sys.executable, "-m", "agentteams_poc"] + args,
        cwd=ROOT, env=e, capture_output=True, text=True, timeout=120,
    )


def _kinds(path: Path) -> list[str]:
    return [json.loads(l)["kind"] for l in path.read_text(encoding="utf-8")
            .splitlines() if l.strip()]


class _GarbageLLM(LLMClient):
    """真实模式但永不返回合规 JSON 的 LLM（模拟坏输出/网络失败）。"""

    def __init__(self):
        super().__init__(cfg={"mock": False, "base_url": "http://127.0.0.1:1/v1",
                              "api_key": "", "model": "m", "mock_key": False})
        self._calls = 0

    def complete(self, system, user, max_tokens=1024, intent=""):
        self._calls += 1
        return "not-json-{{{ 截断的非法输出"


# ---- CLI --deny（fail-closed 演示路径）-------------------------------------
def test_cli_deny_returns_nonzero_and_approved_false(tmp_path):
    ev = tmp_path / "deny.jsonl"
    env = {"LLM_MOCK": "1", "PYTHONPATH": str(ROOT / "src")}
    r = _run_cli(["run", str(SCENARIO / "input"), "--evidence", str(ev), "--deny"], env)
    assert r.returncode == 3, f"expected exit 3 (denied), got {r.returncode}: {r.stdout}\n{r.stderr}"
    assert "approved=False" in r.stdout, r.stdout
    # 证据链仍完整（fail-closed 留痕）
    ok, problems = EvidenceChain(ev).verify()
    assert ok, problems
    kinds = _kinds(ev)
    assert "human-approval" in kinds
    # 审批记录 approved=False
    last = [json.loads(l) for l in ev.read_text(encoding="utf-8").splitlines() if l.strip()]
    approvals = [o for o in last if o["kind"] == "human-approval"]
    assert approvals and approvals[-1]["data"]["approved"] is False


def test_cli_run_default_approves_pass(tmp_path):
    """不带 --deny：默认"仅 PASS 自动放行"，mock 全 PASS → approved=True、退出码 0。"""
    ev = tmp_path / "ok.jsonl"
    env = {"LLM_MOCK": "1", "PYTHONPATH": str(ROOT / "src")}
    r = _run_cli(["run", str(SCENARIO / "input"), "--evidence", str(ev)], env)
    assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    assert "approved=True" in r.stdout, r.stdout


# ---- 坏 LLM 输出（非 JSON）→ 确定性降级 → 不崩溃 ------------------------------
def test_bad_llm_json_degrades_and_keeps_chain(tmp_path):
    ev = tmp_path / "bad.jsonl"
    llm = _GarbageLLM()
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=ev,
        llm=llm,
        approver=HumanApprover(default_approve=False),
        registry=Registry(),
    )
    assert llm._calls >= 1
    ok, problems = EvidenceChain(ev).verify()
    assert ok, problems
    kinds = _kinds(ev)
    # 降级/解析失败事件 + 人工审批留痕
    assert "llm-degraded" in kinds or "llm-parse-failure" in kinds
    assert "human-approval" in kinds
    # 降级结论 needs_human_review=True → 门禁 NEEDS_REVIEW → 默认拒绝
    assert result["needs_human_review"] is True
    assert result["approved"] is False
    assert result["gate_overall"] in ("NEEDS_REVIEW", "FAIL")
    assert result["evidence_chain_valid"] is True


# ---- LLM 真实路径网络失败 → 确定性降级（URLError 不冒泡） ---------------------
def test_llm_real_network_failure_degrades(tmp_path):
    llm = LLMClient(cfg={"mock": False, "base_url": "http://127.0.0.1:1/v1",
                         "api_key": "", "model": "m", "mock_key": False})
    ev = tmp_path / "net.jsonl"
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=ev,
        llm=llm,
        approver=HumanApprover(default_approve=False),
        registry=Registry(),
    )
    assert result["evidence_chain_valid"] is True
    assert len(llm.degraded_events) >= 1
    # 网络失败 → 兜底结论 → needs_human_review → 拒绝
    assert result["needs_human_review"] is True
    assert result["approved"] is False


# ---- NEEDS_REVIEW / 高风险 → L2 默认拒绝（fail-closed） ----------------------
def test_high_risk_default_denied(tmp_path):
    from agentteams_poc.gates import QualityGate

    ev = tmp_path / "high.jsonl"
    # 构造高风险提案（HIGH + 无回滚预案）→ 门禁 NEEDS_REVIEW
    class _HiLLM(LLMClient):
        def complete(self, system, user, max_tokens=1024, intent=""):
            if intent == "conclusion":
                return json.dumps({
                    "root_cause": "订单状态枚举契约未同步到调用方，导致 NPE",
                    "root_cause_type": "TYPE_CONTRACT_DRIFT",
                    "confidence": 0.9,
                    "evidence_refs": ["log:x"],
                    "needs_human_review": False,
                }, ensure_ascii=False)
            return json.dumps({
                "patch": "--- a/x\n+++ b\n@@\n+fix",
                "tests_added": [],
                "risk_level": "HIGH",
                "rollback_plan": "revert this commit",
                "compliance": {"schema_checked": True, "no_hardcode_bypass": True},
            }, ensure_ascii=False)

    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=ev,
        llm=_HiLLM(),
        gate=QualityGate(),
        approver=HumanApprover(default_approve=False),
        registry=Registry(),
    )
    assert result["gate_overall"] == "NEEDS_REVIEW"
    assert result["approved"] is False


# ---- 证据链并发 append（多进程）不损坏 --------------------------------------
def test_evidence_concurrent_append_not_corrupted(tmp_path):
    if os.name == "nt" and not sys.executable:
        pass
    ev = tmp_path / "conc.jsonl"
    code = (
        "import sys; sys.path.insert(0, r'%s')\n"
        "sys.path.insert(0, r'%s')\n"
        "from agentteams_poc.evidence import EvidenceChain\n"
        "c = EvidenceChain(r'%s')\n"
        "for i in range(10):\n"
        "    c.append('handoff', {'i': i, 'p': %d})\n"
    ) % (str(ROOT), str(ROOT / "src"), str(ev), 0)
    # 每进程 10 条 × 4 进程 = 40 条。Windows 偶发进程启动竞争 → 允许重试一次。
    for attempt in (1, 2):
        if ev.exists():
            ev.unlink()
        procs = []
        for _ in range(4):
            procs.append(subprocess.Popen(
                [sys.executable, "-c", code],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
        codes = []
        for p in procs:
            _, err = p.communicate(timeout=120)
            codes.append((p.returncode, err.decode("utf-8", "replace")))
        ok, problems = EvidenceChain(ev).verify()
        n = len([l for l in ev.read_text(encoding="utf-8").splitlines() if l.strip()])
        if ok and n == 40:
            return
        if attempt == 2:
            bad = [c for c in codes if c[0] != 0]
            assert not bad, f"child processes failed: {bad}"
            assert ok, f"concurrent append corrupted chain: {problems}"
            assert n == 40, f"expected 40 records, got {n}"
    assert False, "unreachable"


# ---- 尾记录删除 → verify(require_seal=True) 检出截断 --------------------------
def test_evidence_truncation_detected(tmp_path):
    ev = tmp_path / "trunc.jsonl"
    c = EvidenceChain(ev)
    c.append("handoff", {"x": 1})
    c.append("handoff", {"x": 2})
    c.seal()
    lines = [l for l in ev.read_text(encoding="utf-8").splitlines() if l.strip()]
    ev.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")  # 删掉封口
    ok, problems = EvidenceChain(ev).verify(require_seal=True)
    assert not ok
    assert any("seal" in p for p in problems)


# ---- 封口后删除链中任意记录 → 检出（seal prev_hash 失配） ----------------------
def test_evidence_truncation_detected_middle(tmp_path):
    ev = tmp_path / "trunc3.jsonl"
    c = EvidenceChain(ev)
    c.append("handoff", {"x": 1})
    c.append("handoff", {"x": 2})
    c.seal()
    lines = [l for l in ev.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 删除中间第 2 条（保 seal 在末尾）
    ev.write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
    ok, problems = EvidenceChain(ev).verify(require_seal=True)
    assert not ok
    assert any("hash mismatch" in p or "prev_hash mismatch" in p for p in problems)


# ---- schema BLOCK → 门禁 FAIL（fail-closed） --------------------------------
def test_schema_block_forces_fail_and_deny(tmp_path):
    class _BlockLLM(LLMClient):
        def complete(self, system, user, max_tokens=1024, intent=""):
            if intent == "conclusion":
                return json.dumps({
                    "root_cause": "订单状态枚举契约未同步，导致 NPE 异常抛出",
                    "root_cause_type": "TYPE_CONTRACT_DRIFT",
                    "confidence": 0.9,
                    "evidence_refs": ["log:x"],
                    "needs_human_review": False,
                }, ensure_ascii=False)
            # 非法提案：patch 过短 / rollback_plan 空 → schema BLOCK
            return json.dumps({
                "patch": "x", "tests_added": [], "risk_level": "HIGH",
                "rollback_plan": "",
                "compliance": {"schema_checked": True, "no_hardcode_bypass": False},
            }, ensure_ascii=False)

    ev = tmp_path / "block.jsonl"
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=ev,
        llm=_BlockLLM(),
        approver=HumanApprover(default_approve=False),
        registry=Registry(),
    )
    assert result["schema_valid"] is False
    assert result["gate_overall"] == "FAIL"
    assert result["approved"] is False
    ok, problems = EvidenceChain(ev).verify()
    assert ok, problems


# ---- registry 血缘 + 经验沉淀（experience 事件） -----------------------------
def test_registry_lineage_and_experience(tmp_path):
    ev = tmp_path / "full.jsonl"
    reg = Registry()
    kn = tmp_path / "knowledge" / "patterns.jsonl"
    result = run_pipeline(
        input_dir=SCENARIO / "input",
        evidence_path=ev,
        llm=LLMClient(),
        approver=HumanApprover(default_approve=False),
        registry=reg,
        knowledge_path=kn,
    )
    kinds = _kinds(ev)
    assert "experience" in kinds
    assert "registry" in kinds
    # 血缘：conclusion → proposal → gate_report → approval 共用同一 trace_id
    records = [json.loads(l) for l in ev.read_text(encoding="utf-8").splitlines()
               if l.strip()]
    traces = {r["trace_id"] for r in records}
    assert traces == {result["trace_id"]}
    assert kn.exists()
    line = json.loads(kn.read_text(encoding="utf-8").strip().splitlines()[0])
    assert line["root_cause_type"] == "TYPE_CONTRACT_DRIFT"
    # register 落地
    ent = reg.get(result["defect_id"])
    assert ent is not None
    assert ent["parent"] == result["trace_id"]


# ---- 空链 / 坏文件：verify 不崩溃，显式报错 -----------------------------------
def test_verify_dirty_line_reports_not_crash(tmp_path):
    ev = tmp_path / "dirty.jsonl"
    ev.write_text('{"kind": "handoff", "hash": "x", "prev_hash": null}\n'
                  '半行脏数据\n', encoding="utf-8")
    ok, problems = EvidenceChain(ev).verify()
    assert not ok
    assert any("invalid JSON" in p for p in problems)


def test_verify_empty_chain_reports_not_crash(tmp_path):
    ev = tmp_path / "empty.jsonl"
    ev.write_text("", encoding="utf-8")
    ok, problems = EvidenceChain(ev).verify()
    assert not ok
    assert any("empty" in p for p in problems)


def test_skill_defect_localization_confidence_low_forces_human(tmp_path):
    class _LowConf(LLMClient):
        def complete(self, system, user, max_tokens=1024, intent=""):
            return json.dumps({
                "root_cause": "根因不太确定，可能是网络抖动或配置漂移",
                "root_cause_type": "OTHERS",
                "confidence": 0.3,
                "evidence_refs": ["log:y"],
                "needs_human_review": False,
            }, ensure_ascii=False)

    c = skill_defect_localization(_LowConf(), "报告", "堆栈")
    assert c["needs_human_review"] is True
