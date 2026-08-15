---
name: quality-gate
description: 对修复提案执行确定性门禁校验与 schema 校验（M4 核心 Skill）
version: 0.1.0
inputs:
  proposal: fix-proposal 修复提案（必填）
  schema_valid: 是否已过 schema 校验（默认 true）
outputs:
  report: 符合 contracts/gate-report.schema.json 的门禁报告
call_conditions:
  - 已收到 N15 修复提案
dependencies:
  tools:
    - schema-validator (内置 jsonschema, contracts/*.schema.json)
    - rules-engine (内置门禁规则, src/agentteams_poc/gates.py)
    - evidence (证据链追加, src/agentteams_poc/evidence.py)
---

# quality-gate

执行门禁规则并输出门禁报告，交 L2 人工审批留痕。

## 失败处理
- schema 校验失败 → 一律 FAIL（fail-closed），不放行。
- 任一规则异常 → 视为该规则失败，整体转 NEEDS_REVIEW。
- 规则自身抛异常 → 该规则记 pass=false 并告警。

## 安全边界
- 不放行 schema 违规；豁免仅人能授权。
- 门禁裁决与审批分离（裁决在 Agent，审批在人）。

## 复用价值
- 规则集可复用为任意变更的门禁（热修复、发布、配置变更）。
- 报告可被 E2E Auditor 证据链、N19 复盘、审计导出共同消费。

## 与协同流程的关系
- M4 quality-gate 调用；消费 N15 提案；产出交 human-approver（L2）。
