#!/usr/bin/env bash
# 采集运行证据：把最新一次运行的证据链 + 输出摘要打包到 docs/run-evidence.md
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
EVIDENCE="evidence/run-demo.jsonl"
[ -f "$EVIDENCE" ] || { echo "先运行 scripts/run-demo.sh"; exit 1; }
OUT="docs/run-evidence.md"
{
  echo "# 运行证据"
  echo
  echo "生成时间: $(date '+%Y-%m-%d %H:%M:%S %z')"
  echo
  echo "> 本文件由 scripts/collect-evidence.sh 生成，引用 trace 必须存在于 evidence/ 下。"
  echo
  echo "## 证据链校验"
  echo '```'
  PYTHONPATH=src python -m agentteams_poc verify "$EVIDENCE"
  echo '```'
  echo
  echo "## 证据链记录（kind / trace_id / 状态）"
  echo '```'
  PYTHONPATH=src python -c "
import json, sys
seen = set()
for line in open(r'$EVIDENCE', encoding='utf-8'):
    line = line.strip()
    if line:
        o = json.loads(line)
        seen.add(o.get('trace_id'))
        print(o['kind'], o.get('trace_id'), o['data'].get('status',''))
print()
print('trace_id 集合:', ', '.join(sorted(seen)))
"
  echo '```'
} > "$OUT"
echo "已生成: $OUT"
