"""任务状态机测试：迁移表、事件驱动迁移、非法迁移 fail-closed、真实时间线回放。"""
from __future__ import annotations

import json
from pathlib import Path

from agentteams_poc.statemachine import (STATES, TaskStateMachine, replay)


def _sm() -> TaskStateMachine:
    return TaskStateMachine()


def test_initial_state_empty():
    sm = _sm()
    assert sm.current is None
    assert not sm.is_complete()


def test_classify_rules():
    sm = _sm()
    assert sm.classify("@admin:x", "【缺陷任务】请定位") == "TASK_DISPATCHED"
    assert sm.classify("@defect-tracer:x", "我已收到缺陷定位任务并完成根因分析") == "TRACING"
    assert sm.classify("@fix-engineer:x", "以下为最终修复提案 JSON") == "FIX_PROPOSED"
    assert sm.classify("@quality-gate:x", "执行 5 条确定性规则，全部通过，裁决：PASS") == "GATE_PASSED"
    assert sm.classify("@admin:x", "【L2 人工审批-放行】") == "APPROVED"
    assert sm.classify("@quality-gate:x", "门禁报告证据链已归档审批留痕") == "ARCHIVED"
    assert sm.classify("@defect-tracer:x", "闲聊") is None  # 无关消息不触发迁移


def test_happy_path_transitions():
    sm = _sm()
    events = [
        ("@admin:x", "【缺陷任务】@defect-tracer 请定位"),
        ("@defect-tracer:x", "✅ 完成根因分析：root_cause=..."),
        ("@fix-engineer:x", "✅ 以下为最终修复提案 JSON"),
        ("@quality-gate:x", "✅ 5 条确定性规则全过，裁决：PASS"),
        ("@admin:x", "【L2 人工审批-放行】approved_by=admin"),
        ("@quality-gate:x", "门禁报告证据链已归档审批留痕"),
    ]
    for s, b in events:
        r = sm.on_event(s, b)
        assert r["accepted"], r["note"]
    assert sm.is_complete()
    assert sm.current == "ARCHIVED"


def test_out_of_order_rejected():
    """乱序事件（跳过 TRACING 直接 FIX_PROPOSED）→ 拒绝且不迁移。"""
    sm = _sm()
    r1 = sm.on_event("@admin:x", "【缺陷任务】请定位")
    assert r1["accepted"]
    r2 = sm.on_event("@fix-engineer:x", "以下为最终修复提案 JSON")  # 跳步
    assert not r2["accepted"]
    assert r2["note"].startswith("rejected")
    assert sm.current == "TASK_DISPATCHED"  # 状态未动（fail-closed）


def test_duplicate_rejected():
    """重复事件（同状态重复触发）→ 拒绝。"""
    sm = _sm()
    sm.on_event("@admin:x", "【缺陷任务】请定位")
    r = sm.on_event("@admin:x", "【缺陷任务】再派一次")
    assert not r["accepted"]
    assert "rejected" in r["note"]


def test_irrelevant_events_recorded_not_rejected():
    sm = _sm()
    r = sm.on_event("@defect-tracer:x", "我先查看任务状态与仓库证据包")
    assert not r["accepted"]
    assert r["note"] == "irrelevant-event"
    assert sm.current is None


def test_terminal_rejects_more():
    sm = _sm()
    for s, b in [
        ("@admin:x", "【缺陷任务】请定位"),
        ("@defect-tracer:x", "完成根因分析"),
        ("@fix-engineer:x", "以下为最终修复提案 JSON"),
        ("@quality-gate:x", "执行 5 条确定性规则，全部通过"),
        ("@admin:x", "【L2 人工审批-放行】"),
        ("@quality-gate:x", "门禁报告证据链已归档审批留痕"),
    ]:
        assert sm.on_event(s, b)["accepted"]
    r = sm.on_event("@admin:x", "【缺陷任务】再来一条")
    assert not r["accepted"]
    assert "rejected" in r["note"]


def test_replay_real_timeline():
    """真实 27 条房间消息回放 → 状态机完整走完六态。

    真实时间线含一次「缺陷任务-重发」（#02），重复事件被状态机拒绝（fail-closed），
    这是预期行为——乱序/重复/跳步全部留痕拒绝，不静默。
    """
    p = Path(__file__).resolve().parents[2] / "evidence" / "agentteams-runtime" / "team-room-timeline.jsonl"
    if not p.exists():
        return  # 证据文件不在则跳过（CI 无证据场景）
    msgs = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    sm = replay(msgs)
    accepted = [r for r in sm.trace if r.get("accepted")]
    assert [r["from"] for r in accepted if r["from"]] == STATES[:-1]
    assert sm.current == "ARCHIVED"
    assert sm.is_complete()
    # 真实闭环的迁移链完整；重发事件被拒（fail-closed 留痕）
    rejected = [r for r in sm.trace if r.get("note", "").startswith("rejected")]
    assert any("TASK_DISPATCHED" in r["note"] for r in rejected)
