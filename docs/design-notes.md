# 设计与全流程方案对齐表

> 本包是 05-roadmap 三层协同方案在初赛可执行层面的「最小可运行切片」。下表说明每个机制对应全流程方案的哪个能力。

| 本包机制 | 全流程方案能力 | 说明 |
| --- | --- | --- |
| `contracts/handoff.py`（交接契约 + 准入校验 + BLOCK） | S-FL-1 `fullflow-handoff` | 每次交接"准出→广播→准入"，缺项即 BLOCK（留痕，不中断流水线） |
| `src/agentteams_poc/evidence.py`（append-only + SHA-256 链 + 封口 + 跨进程锁） | E2E Auditor `evidence-chain-assemble` | 审计域唯一写方、只追加、链式哈希可校验、截断可检出 |
| `src/agentteams_poc/registry.py`（defect_id/trace_id 单写多读 + 血缘） | Data Steward `entity-registry-sync` | 主数据签发 + 血缘（pipeline 每次交接调用 register/link） |
| `src/agentteams_poc/gates.py`（确定性门禁规则） | M4 Quality Gate（模块级门禁聚合） | 门禁裁决与审批分离；高风险转人工、schema 失败 FAIL |
| `src/agentteams_poc/llm.py`（OpenAI 兼容 + mock + 降级） | 工程总纲 D1/D2（LLM 适配与工具调用） | 无网可复现，接真实 LLM 只改环境变量；任何失败确定性降级并写证据 |
| `src/agentteams_poc/tools.py` + `docs/tool-contract.md` | 等价工具集成契约（MCP 替代） | repo-reader/repo-writer/test-runner 六要素契约，迁移仅协议适配 |
| `skills/*/SKILL.md`（9 要素） | Skill 工程体系（Skill=能力抽象层） | 可平移到 Nacos Skill Registry |
| `manifests/`（Worker/Team/Human CRD + SOUL） | AgentTeams 五要素映射 | ✅ 已按 AgentTeams **v1.2.2 真实 CRD schema（agentteams.io/v1beta1）** 重写并 `agt apply -f` 实测（configured）；2026-08-14 补齐两项遗留核验：DAG 原语实测不存在（CRD 仅 4 类）→ 降级方案事件驱动状态机落地验证（`src/agentteams_poc/statemachine.py`）；Matrix 消息协议细节已核验（room.meta 自定义 state 事件 + org.matrix.custom.html + 文本式 @提及）
  WorkerSpec 字段对齐 `model/runtime/identity/soul/skills/state`，TeamSpec 对齐 `workerMembers[team_leader/worker]`，
  HumanSpec 对齐 `displayName/permissionLevel/accessibleTeams`；Embedded 真实拉起 4 Worker + Team + Human 验证 |
| L2 人工审批（fail-closed） | 工程总纲 D5 人机交互 / D4 审批回滚 | 高风险默认拒绝，审批留痕，approved_by/approval_ts 回填 |
| `knowledge/patterns.jsonl` + `kind='experience'` | 经验沉淀（缺陷模式库） | 结论包回写模式库，供后续 few-shot 复用（最小实现） |

## 8 项闭环在本包的落点
1. 任务输入：defect-report + stack-trace（scenarios/input，先写 kind='task-input' 证据事件）
2. 任务拆解：pipeline 固定 N14→N15→M4→L2 顺序（Manager 拆解形态；真实 AgentTeams 中由
   f-orchestrator Manager 编排，见 manifests/10-team/f-orchestrator.yaml）
3. 上下文传递：交接契约 Schema 校验 + 结论包/提案/门禁报告流转（payload 即上下文）
4. 工具调用：3 个 Skill（defect-localization / fix-generation / quality-gate）+ 等价工具集成
   （tools.py，契约见 docs/tool-contract.md）
5. 结果验证：门禁规则 + Schema 校验（真实执行；schema 失败 FAIL，高风险 NEEDS_REVIEW）
6. 执行证据沉淀：证据链 JSONL（SHA-256 链 + 链尾 seal 封口，截断可检出）
7. 审批与回滚：L2 人工审批留痕（fail-closed 默认拒绝）+ 回滚预案随提案
8. 经验沉淀：缺陷模式库（knowledge/patterns.jsonl + kind='experience' 证据事件），
   结论包（root_cause_type 指纹 → 根因 → 修复建议）回灌供 few-shot 复用

## RAG / 记忆（诚实标注）
- 本包**不引入 RAG/向量检索**。赛道「RAG 4 取 2」的替代论证：
  - **共享状态管理**：以本地文件 + JSONL（registry 主数据 + evidence 证据链 +
    knowledge/patterns.jsonl）等价承载，进程退出不丢（落盘）；
  - **记忆/经验沉淀**：最小缺陷模式库（knowledge/patterns.jsonl + experience 事件）。
- 正式 RAG 与分布式共享状态（Nacos/PolarDB/向量）在复赛引入，本包机制可直接平移。
