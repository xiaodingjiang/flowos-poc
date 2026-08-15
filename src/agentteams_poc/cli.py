"""AgentTeams POC —— CLI 入口。

用法：
    python -m agentteams_poc run scenarios/order-pay-fail/input --evidence evidence/run.jsonl
    python -m agentteams_poc run scenarios/order-pay-fail/input --evidence evidence/run.jsonl --deny
    python -m agentteams_poc verify evidence/run.jsonl

退出码语义（写入 README）：
    0  成功（证据链完整，业务上跑通；含门禁通过/审批通过/审批拒绝均已留痕）
    2  证据链校验失败 / 输入缺失 / 其它受控错误
    3  门禁未通过（gate=FAIL/NEEDS_REVIEW 且审批默认拒绝 → approved=False）
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agentteams_poc.evidence import EvidenceChain
from agentteams_poc.llm import LLMClient
from agentteams_poc.pipeline import HumanApprover, run_pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentteams-poc")
    sub = parser.add_subparsers(dest="cmd")

    run_p = sub.add_parser("run", help="端到端跑一条缺陷闭环")
    run_p.add_argument("input_dir", help="场景输入目录（含 defect-report.txt / stack-trace.txt）")
    run_p.add_argument("--evidence", default="evidence/run.jsonl", help="证据链输出路径")
    run_p.add_argument("--mock", default="auto", choices=["auto", "0", "1"],
                       help="LLM 模式：auto 跟随环境变量，1 强制 mock，0 走真实网关")
    run_p.add_argument("--deny", action="store_true",
                       help="人工审批默认拒绝（演示 fail-closed；此时 approved=False 且退出码非 0）")
    run_p.add_argument("--knowledge", default=None,
                       help="缺陷模式库 JSONL 路径（经验沉淀回灌；默认不落盘）")

    ver_p = sub.add_parser("verify", help="校验证据链完整性")
    ver_p.add_argument("evidence", help="证据链 JSONL 路径")

    args = parser.parse_args(argv)
    if args.cmd == "run":
        try:
            return _run(args)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001 - 受控输出，不裸 traceback
            print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
            return 4
    if args.cmd == "verify":
        ok, problems = EvidenceChain(Path(args.evidence)).verify()
        print("chain valid:", ok)
        for p in problems:
            print("  !", p)
        return 0 if ok else 2
    parser.print_help()
    return 1


def _run(args) -> int:
    if args.mock != "auto":
        import os
        os.environ["LLM_MOCK"] = args.mock
    if args.mock == "0" and args.deny:
        print("note: --mock 0 且 --deny 时，真实 LLM 失败会确定性降级，审批默认拒绝",
              file=sys.stderr)
    # 默认 approver：仅 PASS 自动放行（近似"低风险自动批准"）；--deny → 全部拒绝（fail-closed 演示）
    approver = HumanApprover(
        approve_fn=(lambda _p: False) if args.deny else
        (lambda r: r.get("overall") == "PASS"))
    result = run_pipeline(
        input_dir=Path(args.input_dir),
        evidence_path=Path(args.evidence),
        llm=LLMClient(),
        approver=approver,
        knowledge_path=Path(args.knowledge) if args.knowledge else None,
    )
    print(f"defect_id : {result['defect_id']}")
    print(f"trace_id  : {result['trace_id']}")
    print(f"gate      : {result['gate_overall']} | approved={result['approved']}"
          f" | needs_human_review={result.get('needs_human_review')}")
    print(f"evidence  : {result['evidence_path']} valid={result['evidence_chain_valid']}")
    if result.get("evidence_problems"):
        for p in result["evidence_problems"]:
            print("  !", p)
    if not result["evidence_chain_valid"]:
        return 2
    if result["approved"] is False:
        # 审批拒绝 / 门禁未通过：fail-closed 留痕，退出码 3（区别于"跑通"）
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
