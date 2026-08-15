---
name: fix-generation
description: 基于缺陷结论包生成补丁、测试与回滚预案（N15 核心 Skill）
version: 0.1.0
inputs:
  conclusion: defect-conclusion 结论包（必填）
  repo: 代码库路径（可选）
outputs:
  proposal: 符合 contracts/fix-proposal.schema.json 的修复提案
call_conditions:
  - 已收到 N14 结论包且 root_cause 明确
  - 变更风险可评估（能给出 risk_level）
dependencies:
  tools:
    - repo-writer (等价工具集成: src/agentteams_poc/tools.py write_draft_patch, 仅草稿区写)
    - test-runner (等价工具集成: src/agentteams_poc/tools.py run_tests, 执行自测)
    - registry (defect_id 血缘)
    - 等价 MCP 契约见 docs/tool-contract.md
---

# fix-generation

根据根因生成最小修复补丁与配套测试，声明风险等级与回滚预案。

## 失败处理
- 自测失败 → 不产出提案，返回「需重新定位」给 N14（反馈回路）。
- 补丁无法生成 → 标记提案 `risk_level=HIGH` 并转人工。
- 回滚预案缺失且 HIGH/CRITICAL → 门禁强制转人工。

## 安全边界
- 只在草稿区写代码，不直接推送主干（合入需 M4 门禁 + L2 审批）。
- compliance.no_hardcode_bypass 必须真实，不得为凑合规隐瞒。

## 复用价值
- 可复用于任何「根因→修复」场景（缺陷修复、热修复预案、依赖升级回滚）。
- 补丁与回滚预案模板可沉淀为组织级复用资产。

## 与协同流程的关系
- N15 fix-engineer 调用；消费 N14 结论包；产出交 M4 quality-gate；审批与回滚在 L2 人工。
