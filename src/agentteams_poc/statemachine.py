"""AgentTeams POC —— 任务状态机（事件驱动，DAG 降级方案落地）。

背景：AgentTeams v1.2.2 真实核验无 WorkerFlow/DAG 原语（CRD 目录仅
humans/managers/teams/workers 四类，见 docs/upstream 证据）。
方案层「F-Task Graph 跨模块任务树」的降级方案是「事件驱动状态机替代」——
本模块把该降级方案落地为可执行、可回放、可测试的最小实现：

- 任务拆解 = 预声明的状态迁移表（N14→N15→M4→L2 闭环的顺序约束）
- 状态流转 = 房间消息事件驱动（谁在何时产出什么产物 → 触发哪条迁移）
- 非法迁移（顺序错乱/重复/缺失）→ 拒绝并留痕（fail-closed，不静默）
- 与 8 项闭环的「任务拆解」对应：无 DAG 原语时，状态机就是任务树的最小形态

用法：
    python -m agentteams_poc.statemachine replay evidence/agentteams-runtime/team-room-timeline.jsonl \
        --out evidence/agentteams-runtime/task-state-trace.jsonl
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# 闭环六态（对齐真实运行的 N14→N15→M4→L2 顺序）
STATES = [
    "TASK_DISPATCHED",   # admin 派发缺陷任务
    "TRACING",           # defect-tracer 定位中/产出根因结论包
    "FIX_PROPOSED",      # fix-engineer 产出修复提案
    "GATE_PASSED",       # quality-gate 裁决 PASS
    "APPROVED",          # L2 人工审批放行
    "ARCHIVED",          # 门禁报告归档审批留痕（闭环终态）
]

# 事件 → 状态迁移规则：按 (sender 前缀, body 关键词) 判定
# 关键词对齐真实房间消息文本（2026-08-12 闭环）：
#   #02 admin「【缺陷任务-重发】...请定位以下缺陷根因」（2026-08-14 第二闭环同理）
#   #04 defect-tracer「我已收到缺陷定位任务并完成根因分析」
#   #18 fix-engineer「以下为最终修复提案 JSON」
#   #23 quality-gate「执行 5 条确定性规则，全部通过，裁决：PASS」
#   #24 admin「【L2 人工审批-放行】」
#   #26 quality-gate「门禁报告证据链已归档审批留痕」
RULES = [
    ("TASK_DISPATCHED", "@admin", ["缺陷任务"]),
    ("TRACING", "@defect-tracer", ["完成根因分析", "根因结论"]),
    ("FIX_PROPOSED", "@fix-engineer", ["修复提案"]),
    ("GATE_PASSED", "@quality-gate", ["5 条确定性规则"]),
    ("APPROVED", "@admin", ["审批-放行", "L2 人工审批"]),
    ("ARCHIVED", "@quality-gate", ["归档审批留痕", "归档留痕"]),
]


@dataclass
class TaskStateMachine:
    """事件驱动任务状态机：迁移表预声明，事件驱动迁移，非法迁移 fail-closed。"""

    states: list[str] = field(default_factory=lambda: list(STATES))
    rules: list[tuple] = field(default_factory=lambda: list(RULES))
    trace: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._idx = -1

    @property
    def current(self) -> Optional[str]:
        return self.states[self._idx] if self._idx >= 0 else None

    def classify(self, sender: str, body: str) -> Optional[str]:
        """把一条房间消息分类为目标状态（未命中任何规则 → None，即无关消息）。

        关键词支持单个字符串或列表（任一命中即可）——真实闭环两条时间线的
        措辞差异（如“完成根因分析”vs“根因结论”）由多关键词覆盖。
        """
        for state, s_prefix, keywords in self.rules:
            if not sender.startswith(s_prefix):
                continue
            if isinstance(keywords, str):
                keywords = [keywords]
            if any(k in body for k in keywords):
                return state
        return None

    def on_event(self, sender: str, body: str, ts: Optional[int] = None,
                 event_id: Optional[str] = None) -> dict:
        """处理一条消息事件：合法迁移则迁移，否则拒绝并留痕。"""
        target = self.classify(sender, body)
        result = {
            "ts": ts, "sender": sender, "event_id": event_id,
            "from": self.current, "target": target, "accepted": False,
        }
        if target is None:
            result["note"] = "irrelevant-event"
            self.trace.append(result)
            return result
        if self._idx + 1 < len(self.states) and self.states[self._idx + 1] == target:
            self._idx += 1
            result["accepted"] = True
            result["note"] = "transition-ok"
        else:
            # 重复 / 乱序 / 跳步 → fail-closed 拒绝，不静默吞掉
            expected = (self.states[self._idx + 1]
                        if self._idx + 1 < len(self.states) else "TERMINAL")
            result["note"] = f"rejected: expected {expected}, got {target}"
        self.trace.append(result)
        return result

    def reached(self, state: str) -> bool:
        return self._idx >= self.states.index(state)

    def is_complete(self) -> bool:
        return self.current == self.states[-1]


def replay(messages: list[dict], sm: Optional[TaskStateMachine] = None) -> TaskStateMachine:
    """用真实房间消息时间线回放驱动状态机。"""
    sm = sm or TaskStateMachine()
    for m in messages:
        sm.on_event(
            sender=m.get("sender", ""),
            body=m.get("body", ""),
            ts=m.get("ts"),
            event_id=m.get("event_id"),
        )
    return sm


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="agentteams-statemachine")
    sub = parser.add_subparsers(dest="cmd")

    replay_p = sub.add_parser("replay", help="回放真实房间消息时间线，产出状态迁移轨迹")
    replay_p.add_argument("timeline", help="team-room-timeline.jsonl 路径")
    replay_p.add_argument("--out", default="evidence/agentteams-runtime/task-state-trace.jsonl")

    check_p = sub.add_parser("check", help="校验状态迁移轨迹")
    check_p.add_argument("trace", help="task-state-trace.jsonl 路径")

    args = parser.parse_args(argv)
    if args.cmd == "replay":
        tl = Path(args.timeline)
        msgs = [json.loads(l) for l in tl.read_text(encoding="utf-8").splitlines() if l.strip()]
        sm = replay(msgs)
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for rec in sm.trace:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        accepted = [r for r in sm.trace if r.get("accepted")]
        rejected = [r for r in sm.trace if r.get("note", "").startswith("rejected")]
        print(f"messages: {len(msgs)} | accepted transitions: {len(accepted)} "
              f"| rejected: {len(rejected)} | irrelevant: {len(sm.trace) - len(accepted) - len(rejected)}")
        print("state sequence:", " -> ".join(s for s in [r["from"] for r in accepted if r["from"]] + [sm.current]))
        print(f"complete: {sm.is_complete()} (终态 {sm.current})")
        print(f"trace written: {out}")
        return 0 if sm.is_complete() else 2
    if args.cmd == "check":
        recs = [json.loads(l) for l in Path(args.trace).read_text(encoding="utf-8").splitlines() if l.strip()]
        bad = [r for r in recs if r.get("note", "").startswith("rejected")]
        ok = [r for r in recs if r.get("accepted")]
        print(f"accepted: {len(ok)} | rejected: {len(bad)}")
        for r in bad:
            print("  !", r.get("note"))
        return 0 if not bad else 2
    parser.print_help()
    return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
