#!/usr/bin/env bash
# AgentTeams POC —— 一键端到端演示
# 用法:
#   bash scripts/run-demo.sh            # 默认 mock 模式（LLM_MOCK=1，无需外网）
#   bash scripts/run-demo.sh --mock 1   # 强制 mock
#   bash scripts/run-demo.sh --mock 0   # 走真实 LLM（需 LLM_BASE_URL/LLM_API_KEY/LLM_MODEL）
#   bash scripts/run-demo.sh --deny     # 演示人工拒绝（fail-closed，approved=False，退出码 3）
#   bash scripts/run-demo.sh 0|1        # 兼容旧的位置参数写法
# 退出码: 0=证据链完整且通过; 2=证据链校验失败; 3=审批拒绝/门禁未过(fail-closed); 4=运行错误
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MOCK="${LLM_MOCK:-1}"
DENY=0
EVIDENCE="evidence/run-demo.jsonl"
KEEP_EVIDENCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mock)
      [[ $# -ge 2 ]] || { echo "error: --mock 需要一个值 0|1"; exit 4; }
      case "$2" in
        0|1) MOCK="$2"; shift 2 ;;
        *) echo "error: --mock 只接受 0 或 1（收到 '$2'）"; exit 4 ;;
      esac
      ;;
    --deny)
      DENY=1; shift
      ;;
    --keep-evidence)
      KEEP_EVIDENCE=1; shift
      ;;
    0|1)
      MOCK="$1"; shift
      ;;
    --help|-h)
      grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0
      ;;
    *)
      echo "error: 未知参数 '$1'（见脚本头部用法说明）"; exit 4
      ;;
  esac
done

export LLM_MOCK="$MOCK"
export PYTHONPATH="$ROOT/src"

echo "==> [1/3] 环境检查"
PYTHON="${PYTHON:-python}"
"$PYTHON" -c "import jsonschema" 2>/dev/null || { echo "缺 jsonschema: pip install jsonschema"; exit 3; }

if [[ "$MOCK" == "0" ]]; then
  if [[ -z "${LLM_API_KEY:-}" ]]; then
    echo "==> [warn] LLM_MOCK=0 但未设置 LLM_API_KEY：将触发确定性降级（fail-safe），"
    echo "        不会崩溃，但输出为兜底结论。接入真实 LLM 请先 export LLM_API_KEY/LLM_BASE_URL/LLM_MODEL。"
  fi
fi

echo "==> [2/3] 端到端跑通 缺陷定位(N14)→修复(N15)→门禁(M4)→人工审批(L2)"
if [[ "$KEEP_EVIDENCE" == "0" ]]; then
  rm -f "$EVIDENCE"
fi
ARGS=(run scenarios/order-pay-fail/input --evidence "$EVIDENCE")
[[ "$DENY" == "1" ]] && ARGS+=(--deny)
"$PYTHON" -m agentteams_poc "${ARGS[@]}" && RC=0 || RC=$?
echo "==> run 退出码: $RC (0=通过 / 3=审批拒绝或门禁未过 / 2=证据链问题 / 4=运行错误)"

echo "==> [3/3] 证据链完整性校验（SHA-256 链式哈希）"
"$PYTHON" -m agentteams_poc verify "$EVIDENCE"
echo "==> 完成。证据链: $EVIDENCE"
exit "$RC"
