import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

ROOT = Path(__file__).parent.parent
SCENARIO = ROOT / "scenarios" / "order-pay-fail"


def _run_cli(args, env=None):
    """以 CLI 进程方式跑端到端（模拟评审直接运行）。"""
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(
        [sys.executable, "-m", "agentteams_poc"] + args,
        cwd=ROOT, env=e, capture_output=True, text=True, timeout=120,
    )


def test_e2e_run_and_verify(tmp_path):
    """端到端：run-demo 等价 CLI，跑出证据链并 verify 通过。"""
    ev = tmp_path / "e2e.jsonl"
    env = {"LLM_MOCK": "1", "PYTHONPATH": str(ROOT / "src")}
    r = _run_cli(["run", str(SCENARIO / "input"), "--evidence", str(ev)], env)
    assert r.returncode == 0, r.stderr
    assert ev.exists()
    # 产物含 gate 结果
    txt = r.stdout
    assert "gate" in txt.lower()

    v = _run_cli(["verify", str(ev)], env)
    assert v.returncode == 0, v.stdout
    # verify 输出为确定文本（无死代码；断言链完整）
    assert "chain valid: True" in v.stdout


def test_e2e_deny_returns_nonzero_on_invalid(tmp_path):
    """fail-closed：--deny 时 approved=False、退出码非 0，证据链仍完整。"""
    ev = tmp_path / "e2e_deny.jsonl"
    env = {"LLM_MOCK": "1", "PYTHONPATH": str(ROOT / "src")}
    r = _run_cli(["run", str(SCENARIO / "input"), "--evidence", str(ev), "--deny"], env)
    assert r.returncode != 0, r.stdout
    assert "approved=False" in r.stdout, r.stdout
    assert ev.exists()
    # verify 通过（fail-closed 也留痕完整）
    v = _run_cli(["verify", str(ev)], env)
    assert v.returncode == 0, v.stdout
    # 证据链里的审批记录 approved=False
    lines = ev.read_text(encoding="utf-8").splitlines()
    approvals = [json.loads(l) for l in lines
                 if l.strip() and json.loads(l)["kind"] == "human-approval"]
    assert approvals and approvals[-1]["data"]["approved"] is False
