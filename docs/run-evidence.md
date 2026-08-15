# 运行证据（AgentTeams 真实运行时 + 纯 Python 机制切片）

> 本文件汇总两类运行证据：
> 1. **真实 AgentTeams 运行时闭环**（2026-08-12 / 08-14）：Embedded v1.2.2 + WSL2 Docker，4 Worker + Team + Human，Matrix 房间**两次独立端到端缺陷闭环**（DF-0001 27 条消息 PASS / DF-0002 14 条消息 NEEDS_REVIEW fail-closed）
> 2. **纯 Python 机制切片**（58 测试全绿 + mock 端到端）：交接契约/证据链/门禁/主数据/状态机/审计导出

---

## 一、AgentTeams 真实运行时闭环（2026-08-12）

### 1.1 资源状态（agt get 实测）

```
workers: 4
  - defect-flow-lead: Running runtime=copaw model=deepseek-v4-flash
  - defect-tracer: Running runtime=copaw model=deepseek-v4-flash
  - fix-engineer: Running runtime=copaw model=deepseek-v4-flash
  - quality-gate: Running runtime=copaw model=deepseek-v4-flash
teams: 1
  - defect-team: Active leaderReady=True readyWorkers=3/3
humans: 1
  - approver: Active permissionLevel=2
managers: 1
  - default: Running
```

原始 JSON 快照：`evidence/agentteams-runtime/{workers,teams,humans,managers}.json`

### 1.2 端到端闭环时间线（Matrix 团队房间，27 条消息）

```
@admin           【缺陷任务】@defect-tracer 定位"订单支付失败"（String→枚举契约漂移）
@defect-tracer   收到缺陷定位任务，先查看任务状态与仓库证据包
@defect-tracer   ✅ 根因结论包：root_cause=枚举迁移兼容性缺陷 / confidence=0.85
                 / root_cause_type=NPE / impact=订单+支付+账单三链路 / needs_human_review=false
                 （诚实标注：repo-bundle 不可见，未编造证据引用）
@admin           【修复任务】@fix-engineer 基于结论生成修复提案
@fix-engineer    确认任务 → 尝试写文件生成提案 → 触发 Tool Guard 人工审批（人类在环）
@admin           /approve（审批通道不稳定，改为直接输出 JSON）
@fix-engineer    ✅ 修复提案：PaymentStatus.java LEGACY_MAPPING 兼容层补丁
                 + 5 条测试（3 unit/1 regression/1 integration）+ risk_level=MEDIUM
                 + 5 步回滚预案 + compliance 双 true
@admin           【门禁任务】@quality-gate 执行确定性门禁校验
@quality-gate    ✅ 门禁报告：5 条规则全过 → overall=PASS（fail-closed，schema_valid=true）
                 + 建议 L2 审批核对 IN_PROGRESS 占位
@admin           【L2 审批-放行】approved_by=admin + approval_ts 留痕
@quality-gate    ✅ 审批留痕归档（approved_by=admin, approval_ts=2026-08-12T11:50:00+08:00）
```

完整 JSONL：`evidence/agentteams-runtime/team-room-timeline.jsonl`

### 1.3 关键结论

- **LLM 链路**：deepseek-v4-flash 经 Higress AI 网关（consumer key 鉴权、凭证零暴露）→ 上游 OpenAI 兼容网关，实测 200（1.18s）
- **人类在环**：fix-engineer 的 `execute_shell_command` 触发 Tool Guard 护栏（TOOL_CMD_DANGEROUS_RM，HIGH）→ 人工审批才放行——真实演示"审批/回滚/审计"闭环
- **诚实行为**：三个 Worker 均如实说明"共享任务目录为空、repo 不可见"，未编造证据（对齐 SOUL 边界约束）

### 1.4 部署复现

```bash
# WSL2 Ubuntu 24.04 + Docker Engine 29.7.2
# 安装 AgentTeams Embedded v1.2.2（非交互，杭州镜像）：
AGENTTEAMS_NON_INTERACTIVE=1 AGENTTEAMS_LLM_PROVIDER=openai-compat \
AGENTTEAMS_OPENAI_BASE_URL=<base>/v1 AGENTTEAMS_LLM_API_KEY=<key> \
AGENTTEAMS_DEFAULT_MODEL=deepseek-v4-flash AGENTTEAMS_VERSION=v1.2.2 \
bash agentteams-install.sh

# apply manifests（已核验真实 CRD，agentteams.io/v1beta1）：
bash scripts/wsl-apply-manifests.sh

# 采集证据：
bash scripts/wsl-collect-evidence.sh
```

> 自定义 LLM 网关 503 修复：见 README 7.5（static service-source + provider openaiCustomServiceName 修正）。

---

## 二、纯 Python 机制切片（58 测试全绿）

## 证据链校验
```
chain valid: True
```

## 证据链记录（kind / trace_id / 状态）
```
task-input tr-9e1ed6e33afacfc4 
handoff    tr-9e1ed6e33afacfc4 ACCEPTED
handoff    tr-9e1ed6e33afacfc4 ACCEPTED
gate       tr-9e1ed6e33afacfc4 
human-approval tr-9e1ed6e33afacfc4 
handoff    tr-9e1ed6e33afacfc4 ACCEPTED
registry   tr-9e1ed6e33afacfc4 
experience tr-9e1ed6e33afacfc4 
seal       tr-9e1ed6e33afacfc4 
```

（黄金样本 `evidence/run-golden.jsonl` 与 `expected-output/gate-report.json` 逐字段对齐；`python -m pytest tests/ -q` → 58 passed）

---

生成时间：2026-08-12 · 由 AgentTeams 真实运行 + 脚本采集

---

## 三、五要素遗留项核验（2026-08-14）

### 3.1 任务拆解 DAG 原语：v1.2.2 实测不存在，降级方案落地验证

- **核验方式**：`docker exec agentteams-controller ls /opt/agentteams/config/crd`（controller 容器内 CRD 目录）
- **结果**：CRD 仅四类——humans.agentteams.io / managers.agentteams.io / teams.agentteams.io / workers.agentteams.io；grep workerflow/workflow 无命中；`agt` CLI 亦无 workerflow 命令。
- **结论**：v1.2.2 无 DAG 原语。方案层「F-Task Graph」的降级方案「事件驱动状态机替代」已落地为 `src/agentteams_poc/statemachine.py`（TaskStateMachine：迁移表预声明 + 消息事件驱动 + 非法迁移 fail-closed）。
- **真实回放验证**：用真实房间 27 条消息回放——6 次合法迁移走完六态（TASK_DISPATCHED→TRACING→FIX_PROPOSED→GATE_PASSED→APPROVED→ARCHIVED），2 次重复派发被拒绝（fail-closed 留痕），19 条无关消息不触发迁移。轨迹见 `evidence/agentteams-runtime/task-state-trace.jsonl`。
- **测试**：`tests/test_statemachine.py` 8 个用例（迁移表/顺序/乱序拒绝/重复拒绝/终态拒绝/无关消息/真实回放），全绿；全套测试 58 个全绿。

### 3.2 Matrix 消息协议细节：已核验（完整事件结构采集入库）

- **核验方式**：Matrix Client API `/_matrix/client/v3/rooms/{roomId}/messages` 分页拉取全量事件（707 条扫描，27 条 m.room.message + 661 条 room.meta）。
- **协议发现**：
  1. **room.meta 自定义 state 事件**（AgentTeams 协议扩展）：teamName/leaderWorker/humanMembers/roomKind(team_room)/lifecycle(persistent)/schemaVersion(1)/createdBy——团队房间元数据由该事件承载，Worker 状态变化时重复发布；
  2. **消息事件结构**：m.room.message + msgtype=m.text + **format=org.matrix.custom.html**（AgentTeams 自定义 HTML 格式）+ formatted_body 富文本；字段含 event_id/origin_server_ts/room_id/sender/unsigned.age；
  3. **@提及机制**：无结构化 m.mentions 字段——提及为 body/formatted_body 内文本形式 `@userID:matrix-local.agentteams.io:18080`，Agent 通过解析文本 @ 定位收件人。
- **证据入库**：`evidence/agentteams-runtime/room-messages-raw.json`（27 条完整原始事件）、`room-meta-latest.json`、`room-protocol-summary.json`、`crd-verification.json`、`crd-dir-listing.txt`。

### 3.3 细粒度权限 API：已核验 + 运行时验证（2026-08-14）

- **CRD schema 权限模型（三层）**：
  1. Human 级：permissionLevel 1~3（1=Admin equivalent / 2=Team-scoped / 3=Worker-only）+ accessibleTeams（L2 范围）+ accessibleWorkers（L3 范围）；
  2. Worker 能力级：spec.skills 内置技能白名单（禁 nacos:// 前缀）/ remoteSkills（nacos:// 远程注册表 + authType 枚举 sts-agentteams|nacos|none）/ mcpServers（name+url+transport http|sse）/ toolWhitelist 工具白名单；
  3. 云凭证级：accessEntries（service 枚举 object-storage|ai-gateway|ai-registry|schedulerx3 × permissions 枚举 read|write|list|delete × scope blob，模板变量 ${self.name}）。
- **运行时强制执行（四项实测）**：
  1. L2 approver（accessibleTeams=[defect-team]）在 defect-team 房间真实审批（2026-08-12 闭环）；
  2. L3 scoped-reviewer（permissionLevel=3, accessibleWorkers=[quality-gate]）创建后，defect-team 房间 room.meta humanMembers 仍仅 approver——团队隔离生效；
  3. 创建 audit-team 引用 defect-tracer 时 controller 拒绝（HTTP 400: Worker already a member）——Worker 跨 Team 成员关系运行时唯一；
  4. Matrix 房间 join_rules=invite——房间级权限边界。
- **证据**：`evidence/agentteams-runtime/permission-verification.json`、`humans-after-scoped.json`、`teams-after-audit-fail.json`。
- **结论**：五要素待核验清单清零——①角色编排（含权限 API）/②任务拆解/③上下文传递/④协同执行/⑤状态追踪全部有运行证据支撑。

---

## 四、第二次真实闭环：DF-0002 连接泄漏（2026-08-14 现场重跑）

### 4.1 现场全链路（14 条消息，真实 LLM）

| 环节 | Worker | 真实产出 |
| --- | --- | --- |
| 任务输入 | admin | 派发连接泄漏缺陷（P99 120ms→8s、池耗尽、2 万用户受影响 40 分钟） |
| N14 定位 | defect-tracer | 根因结论：连接池耗尽，二义诚实标注（泄漏 vs 慢查询无法从堆栈区分，confidence=0.65，needs_human_review=true，未编造证据） |
| N15 修复 | fix-engineer | try-with-resources 重构补丁（Connection/PreparedStatement/ResultSet 逆序自动关闭）+ 5 条测试（2 unit+1 regression+2 integration）+ MEDIUM + 5 步回滚预案 + compliance 双 true |
| M4 门禁 | quality-gate | 确定性 5 规则真实执行：4 过 1 不过（needs_human_review 未通过——根因未定版）→ **NEEDS_REVIEW**（fail-closed 转人工，系统拒绝自动放行） |
| L2 审批 | admin（Human） | 有条件放行：泄漏修复先行合入；慢查询排查立 DF-0003；CI 门禁+晚高峰灰度观察 30 分钟 |
| 归档 | quality-gate | 审批结论回填门禁报告（approved_by/approval_ts）并归档留痕，DF-0002 闭环 |

**看点**：① 门禁 fail-closed 真实生效——根因低置信时系统自动转人工而非放行；② 缺陷定位诚实行为——堆栈无法区分泄漏与慢查询时明确标注二义，不编造结论；③ 与 DF-0001（27 条消息）形成两次独立闭环，状态机回放均完整走完六态。

证据：`evidence/agentteams-runtime/live-connleak-timeline.jsonl`（简化时间线）、`live-connleak-raw.json`（完整原始事件）、`live-state-trace.jsonl`（状态机轨迹）。

### 4.2 现场故障：LLM 网关 503 复发（PR #1171 同款 bug 复现 + 复发机制已破案）

26 小时后 Worker 全部 Sleeping（空转自动休眠），唤醒后派发任务出现 LLM 503。定位链：

1. worker 容器日志：`openai.InternalServerError: Error code: 503`（4 次重试全失败）；
2. Higress 路由表：`/v1/` → cluster `openai-compat.dns`（`cluster_not_found` 的典型前置条件）；
3. console API 查 provider：`openaiCustomServiceName` 又变回 **`openai-compat.dns`**——上次修复（.static）被覆盖复发；
4. 上游 <upstream-host>:3000 直测 200（上游健康），问题在引用名。

**修复（与 PR #1171 同法）**：PUT provider `openaiCustomServiceName=openai-compat.static` → worker 网关调用恢复 HTTP 200。

**复发机制已破案（2026-08-14，决定性实验）**：

| 步骤 | provider 状态 |
| --- | --- |
| 重启前（已修复状态） | `openai-compat.static` |
| `docker restart agentteams-controller` + 45s | **`openai-compat.dns`** ← 默认值回填 |

根因（二进制证据）：controller 启动路径 `EnsureAIProvider` 硬编码 `openai-compat.dns`——每次启动/重启无条件 PUT provider 覆盖已修复配置；service source 注册失败仅告警（`failed to register openai-compat service source (non-fatal)`），.dns cluster 从未存在 → 503。
这是 PR #1171 的补充证据：**bug 不仅存在且会复发（重启即复发），修复需要上游根治而非配置打补丁**。
4 条根治建议（幂等化 ensure / 后缀按实际类型拼接 / 显式开关 / 失败阻塞）见 `docs/upstream/issue-1057-recurrence-analysis.md`；
该分析已作为评论发布到 PR #1171（2026-08-16）：https://github.com/agentscope-ai/AgentTeams/pull/1171#issuecomment-5303246259

---

## 五、交接时延指标卡 + 审计一键导出（2026-08-14）

### 5.1 交接时延指标卡（handoff-latency-card.json）

从两次闭环 Matrix 房间消息 origin_server_ts（真实时间戳）计算 10 个交接样本：

| 交接点 | n | min | p50 | p95 | max |
| --- | --- | --- | --- | --- | --- |
| 派发→定位结论 | 2 | 720.4s | 725.1s | 720.4s | 729.8s |
| 结论→修复提案 | 2 | 124.1s | 132.5s | 124.1s | 140.9s |
| 提案→门禁报告 | 2 | 96.5s | 326.3s | 96.5s | 556.2s |
| 门禁→审批 | 2 | 59.2s | 76.1s | 59.2s | 93.0s |
| 审批→归档 | 2 | 7.2s | 8.3s | 7.2s | 9.5s |

口径：含 LLM 推理与人机交互的真实时延，非模拟。

### 5.2 审计一键导出（audit-export-DF-0001.json）

`PYTHONPATH=src python -m agentteams_poc.audit_export evidence/run-golden.jsonl --out evidence/audit-export-DF-0001.json`

- 9 条记录装配为完整审计报告：证据链完整性 valid、seal 封口存在；
- 可回答“谁在什么时候基于什么批准了什么”（approved_by=human-l2 / approval_ts 留痕）；
- 篡改检测：改动任一条记录 → integrity=INVALID（tests/test_audit_export.py 3 用例全绿）。
