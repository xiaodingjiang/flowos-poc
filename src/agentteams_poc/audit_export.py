"""AgentTeams POC —— 审计一键导出（E2E Auditor audit-export 的最小实现）。

对应用户方案中 E2E Auditor「审计一键导出（按 req_id/release_id/人员）」的最小切片：
把一条缺陷闭环的完整证据链装配为可提交审计员的报告——
正向可追溯（任务输入 → 定位 → 修复 → 门禁 → 审批 → 沉淀），
反向可审计（谁在什么时候基于什么证据批准了什么），
附证据链完整性校验结果（chain valid + hash 链）。

用法：
    PYTHONPATH=src python -m agentteams_poc.audit_export \
        evidence/run-golden.jsonl --out evidence/audit-export-DF-0001.json
"""
from __future__ import annotations

import json
from pathlib import Path

from agentteams_poc.evidence import EvidenceChain


def build_audit_report(evidence_path: Path) -> dict:
    chain = EvidenceChain(evidence_path)
    ok, problems = chain.verify(require_seal=True)

    records = []
    prev = None
    for line in evidence_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        records.append(obj)

    # 装配：按事件类型组织为审计章节
    sections: dict[str, list] = {
        "task_input": [], "handoff": [], "gate": [],
        "human_approval": [], "registry": [], "experience": [],
        "llm_degraded": [], "seal": [],
    }
    for r in records:
        kind = r.get("kind", "unknown")
        sections.setdefault(kind, []).append({
            "ts": r.get("ts"),
            "trace_id": r.get("trace_id"),
            "hash": r.get("hash"),
            "prev_hash": r.get("prev_hash"),
            "data": r.get("data"),
        })

    # 关键审计事实提取
    defect_id = ""
    gate_overall = ""
    approved_by = ""
    approval_ts = ""
    root_cause_type = ""
    for r in records:
        d = r.get("data") or {}
        if isinstance(d, dict):
            defect_id = defect_id or str(d.get("defect_id", ""))
            if r.get("kind") == "gate":
                gate_overall = str(d.get("overall", ""))
            if r.get("kind") == "human-approval":
                approved_by = str(d.get("approver", ""))
                approval_ts = str(d.get("ts", ""))
            if r.get("kind") == "registry":
                root_cause_type = str(d.get("root_cause_type", "")) or root_cause_type
        if r.get("kind") == "handoff" and isinstance(d, dict) and d.get("payload"):
            p = d["payload"]
            if isinstance(p, dict):
                defect_id = defect_id or str(p.get("defect_id", ""))
                if p.get("approved_by"):
                    approved_by = str(p.get("approved_by", ""))
                if p.get("approval_ts"):
                    approval_ts = str(p.get("approval_ts", ""))

    return {
        "audit_report": {
            "exported_at": records[-1].get("ts") if records else "",
            "defect_id": defect_id,
            "trace_id": records[0].get("trace_id", "") if records else "",
            "evidence_chain": {
                "record_count": len(records),
                "integrity": "valid" if ok else "INVALID",
                "problems": problems,
                "seal_hash": sections["seal"][-1]["hash"] if sections.get("seal") else "",
            },
            "timeline": {
                "task_input_ts": sections["task_input"][0]["ts"] if sections.get("task_input") else "",
                "gate_ts": sections["gate"][0]["ts"] if sections.get("gate") else "",
                "approval_ts": approval_ts,
            },
            "decisions": {
                "gate_overall": gate_overall,
                "approved_by": approved_by,
                "root_cause_type": root_cause_type,
            },
            "llm_degraded_events": len(sections.get("llm_degraded", [])),
            "handoff_count": len(sections.get("handoff", [])),
            "full_chain": sections,
        }
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="agentteams-audit")
    parser.add_argument("evidence", help="证据链 JSONL 路径")
    parser.add_argument("--out", default="evidence/audit-export.json", help="审计报告输出路径")
    args = parser.parse_args(argv)

    report = build_audit_report(Path(args.evidence))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    meta = report["audit_report"]
    print(f"audit exported: {out}")
    print(f"  defect_id      : {meta['defect_id']}")
    print(f"  trace_id       : {meta['trace_id']}")
    print(f"  evidence chain : {meta['evidence_chain']['record_count']} records, "
          f"integrity={meta['evidence_chain']['integrity']}")
    print(f"  gate           : {meta['decisions']['gate_overall']} | "
          f"approved_by={meta['decisions']['approved_by']}")
    print(f"  llm-degraded   : {meta['llm_degraded_events']} events（失败不隐藏）")
    return 0 if meta["evidence_chain"]["integrity"] == "valid" else 2


if __name__ == "__main__":
    import sys
    sys.exit(main())
