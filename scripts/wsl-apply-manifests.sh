#!/bin/bash
# apply 全部 manifests 到真实 AgentTeams（v1.2.2）
# 用法: bash wsl-apply-manifests.sh   （在 WSL 宿主执行，/tmp/manifests-new 已同步）
set -uo pipefail
MANIFESTS="${1:-/tmp/manifests-new}"
for f in defect-tracer fix-engineer quality-gate defect-flow-lead; do
  docker cp "$MANIFESTS/00-workers/$f.yaml" agentteams-manager:/tmp/apply-$f.yaml
  docker exec agentteams-manager agt apply -f "/tmp/apply-$f.yaml" 2>&1 | tail -1
done
echo "--- 状态 ---"
docker exec agentteams-manager agt get workers
