#!/usr/bin/env bash
# 重建黄金样本：以"确定 seq + 单次运行"生成 evidence/run-golden.jsonl，
# 并从同一次运行导出 expected-output/gate-report.json，保证二者逐字段对齐。
# 用法: bash scripts/snapshot-golden.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"

echo "==> 重建黄金样本（确定性 seq + 单次运行）"
mkdir -p evidence expected-output knowledge

# 固定 defect_id 起点：用临时 state 目录使 DF-0001 可复现
GOLDEN_STATE="$(mktemp -d)"
export AGENTTEAMS_POC_STATE="$GOLDEN_STATE"

# 清空旧 golden，保证单次运行（一个 trace_id）产出全新链
rm -f evidence/run-golden.jsonl

PYTHONPATH="$ROOT/src" LLM_MOCK=1 python -m agentteams_poc run \
  scenarios/order-pay-fail/input \
  --evidence evidence/run-golden.jsonl \
  --knowledge knowledge/patterns.jsonl

PYTHONPATH="$ROOT/src" LLM_MOCK=1 python -m agentteams_poc verify evidence/run-golden.jsonl

echo "==> 导出 expected-output/gate-report.json（来自同一次运行）"
PYTHONPATH="$ROOT/src" LLM_MOCK=1 python - <<'PY'
import json, sys
sys.path.insert(0, "src")
from pathlib import Path
from agentteams_poc.evidence import EvidenceChain
path = Path("evidence/run-golden.jsonl")
records = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
gate = None
for r in records:
    if r["kind"] == "handoff" and r["data"].get("schema") == "gate-report":
        gate = r["data"]["payload"]
        break
if gate is None:
    raise SystemExit("no gate-report found in golden")
out = Path("expected-output/gate-report.json")
out.write_text(json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("wrote", out, "defect_id=", gate.get("defect_id"), "trace_id=", gate.get("trace_id"))
ok, problems = EvidenceChain(path).verify(require_seal=True)
print("golden verify:", ok, problems if problems else "")
if not ok:
    sys.exit(2)
PY

rm -rf "$GOLDEN_STATE"
echo "==> 完成。golden 与 expected-output 已对齐（同一 trace_id / defect_id / approved_by / approval_ts）。"
