# POC 架构与机制详解（文档深度版）

> 定位：本文档是《初赛方案PPT_大纲与正文.md》P12~P16（POC 五页）的**深度版**——
> PPT 精炼讲逻辑，本文档完整展开"设计意图 → 实现 → 测试 → 真实运行验证"四层。
> 读者：深度阅读的评委 / 复赛接手工程师 / 团队内部。
> 关联代码：`agentteams-poc/`（src / contracts / tests / scenarios / evidence）。
> 更新：2026-08-12（真实 AgentTeams 运行时闭环 + PR #1171 之后）。

---

## 0. 本文档回答什么

1. POC 为什么选"缺陷流"切片？与 19 节点方案什么关系？
2. 每个核心机制的**设计意图**是什么（不是只看代码做了什么，而是为什么这么做）？
3. 每个机制对应的**方案层能力**（roadmap/工程总纲哪一节）？
4. 每个机制的**真实运行验证**结果（2026-08-12 AgentTeams Embedded v1.2.2）？

---

## 1. 切片选型：为什么是 N14→N15→M4→L2

| 维度 | 缺陷流（N14→N15→M4→L2） | 其他候选（如 M1 需求流） |
| --- | --- | --- |
| 痛点烈度 | 定位 4~8h、症状级补丁、修复引入回归占缺陷总量 10%~30%——每个团队都疼 | 需求澄清痛点真实但改造依赖上游流程成熟度 |
| 改造成本 | 低：从"缺陷信号进来"就能启动，不依赖需求/设计流程成熟 | 高：要先建需求上下文包体系 |
| 闭环完整度 | 一次缺陷 = 完整 8 项闭环（输入→拆解→上下文→工具→验证→证据→审批→沉淀） | 需求流闭环长、周期以天计 |
| 与主线关系 | "订单支付失败"主线的关键节点（N14/N15 是智能体价值最直接的环节） | 主线前段 |

**结论**：切片是"第一发子弹"——先证明**机制**（交接契约/证据链/门禁/主数据/审批）在真实 AgentTeams 上成立，再向 19 节点复制**同一套底座**（增量成本是配置不是开发，见第 7 节）。

---

## 2. 总体架构：3 个职能 Worker + L2 人工（对应方案节点）

```
任务输入（defect-report + stack-trace + repo-bundle）
    │  kind='task-input' 证据事件
    ▼
N14 defect-tracer ──结论包（defect-conclusion.schema.json）──▶ N15 fix-engineer
（根因定位，对应方案 N14 侦探）      handoff: ACCEPTED/BLOCKED      （修复生成，对应方案 N15 B 修复方案 Agent）
                                                                      │ 修复提案（fix-proposal.schema.json）
                                                                      ▼
L2 human-approver ◀──门禁报告（gate-report.schema.json）── M4 quality-gate
（fail-closed 审批，对应方案 D5）      handoff + 审批留痕            （确定性门禁，对应方案 M4 Quality Gate）
    │
    ▼
经验沉淀（knowledge/patterns.jsonl + kind='experience'）→ 链尾 seal → verify
```

| 组件 | 对应方案能力 | 职责 |
| --- | --- | --- |
| defect-tracer | N14 缺陷定位（01-nodes/N14） | 从缺陷报告+堆栈定位根因，产出结论包 |
| fix-engineer | N15 修复生成（01-nodes/N15） | 生成补丁+测试+回滚预案，产出修复提案 |
| quality-gate | M4 质量门禁（02-modules/M4） | 确定性门禁+Schema 校验，裁决放行/打回/转人工 |
| human-approver | D5 人机交互（07-engineering/D5） | L2 人工审批，fail-closed 默认拒绝 |

---

## 3. 机制①：交接契约（对应 S-FL-1 fullflow-handoff）

### 设计意图

方案层痛点：跨模块交接全是"人肉转述文档"，下游拿到的是聊天记录不是结构化产物。
**意图**：让每次交接变成"Schema 受控传递"——下游拿到的产物**可校验、可回放、可审计**；
"下游完成了"是**校验器的结论**，不是编排者的判断（防统筹层幻觉）。

### 实现

```python
# contracts/handoff.py
class Handoff:
    def deliver(self, from_agent, to_agent, payload, schema_name, *, block_on_failure=True):
        errors = validate_contract(payload, schema_name)   # jsonschema 准入校验
        record = {"from": ..., "to": ..., "schema": schema_name,
                  "payload": payload, "violations": errors,
                  "status": "BLOCKED" if errors else "ACCEPTED"}
        self.evidence.append("handoff", record, trace_id=self.trace_id)  # 留痕
        if errors and block_on_failure:
            raise ValueError(...)   # 缺项即 BLOCK（留痕，不中断流水线）
        return record
```

- 三份契约 schema：`defect-conclusion` / `fix-proposal` / `gate-report`（JSON Schema draft 2020-12）
- 约束点：`evidence_refs` 必须以 `stack-trace:/repo:/log:/test:` 前缀开头（正则）——**无证据禁止补造**；
  `root_cause_type` 枚举、`confidence` 0~1、`from/to_agent` const（防串线）
- 无 jsonschema 时降级为最小必填字段检查（兜底）

### 测试

`tests/test_handoff.py`：schema 通过 / 缺必填 / 类型错误 / deliver 写证据链 / BLOCK 语义；
`tests/test_regressions.py::test_schema_block_forces_fail_and_deny`：schema BLOCK → 门禁 FAIL → 审批拒绝全链。

### 真实运行验证（2026-08-12）

Matrix 房间三次交接全部 ACCEPTED（defect-tracer→fix-engineer→quality-gate→human-approver），
门禁报告回填 approved_by/approval_ts 后再次 handoff ACCEPTED——**交接契约在真实 AgentTeams 上生效**。

---

## 4. 机制②：链式证据链（对应 E2E Auditor evidence-chain-assemble）

### 设计意图

方案层痛点：执行证据"记了日志但不可校验、不可回放、不可审计"。
**意图**：append-only + 链式哈希——**篡改/截断可检出**；审计域唯一写方、只追加；
失败不隐藏（LLM 降级也留痕）。

### 实现

```python
# src/agentteams_poc/evidence.py
def _append_locked(self, record):
    prev = self._tail_hash()
    body = json.dumps({k: v for k, v in record.items() if k not in ("hash", "prev_hash")},
                      ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(body.encode())
    if prev: h.update(prev.encode())          # 链式：本条 hash 含上一条
    record["hash"], record["prev_hash"] = h.hexdigest(), prev
    # 跨进程文件锁 + fsync 落盘
```

- 事件类型：task-input / handoff / gate / human-approval / human-approval-timeout / registry /
  llm-degraded / llm-parse-failure / experience / seal
- `seal`（链尾封口）：记录上一 hash；verify(require_seal=True) 检出截断/未封口
- `verify` 对脏行/坏 JSON/哈希不匹配显式报错，不静默吞掉
- 跨进程锁（msvcrt/fcntl + 进程内互斥，`_lock.py`）+ fsync——多进程并发追加不损坏链

### 测试

`tests/test_evidence.py`：append/verify、**篡改检出**、链尾恢复；
`tests/test_regressions.py`：并发追加不损坏、**截断检出（链尾/链中）**、脏行不崩溃、空链不崩溃。

### 诚实边界（README 已声明）

证据链为**篡改可检出**（tamper-evident）而非"不可篡改"（tamper-proof）——hash 无密钥，
掌握写权限者可整链重算；链尾 seal 检出截断。完整防篡改自证（TEE/外部时间戳）列为决赛强化项。

### 真实运行验证（2026-08-12）

真实房间 27 条消息 + 纯 Python 切片 `chain valid: True`（黄金样本 run-golden.jsonl 与
expected-output 逐字段对齐）；坏 LLM 场景 13 个 llm-degraded 事件全部留痕——**失败不隐藏**。

---

## 5. 机制③：确定性门禁（对应 M4 Quality Gate）

### 设计意图

方案层原则："**确定性优先——凡能结构化校验的判定不经 LLM**"（工程总纲 D4 5.1 六原则之首）。
**意图**：门禁裁决是确定性代码，LLM 只提议（生成提案）、系统只确认——**LLM 幻觉无法通过系统闸门**。

### 实现（5 条规则 + 风险分级）

```python
# src/agentteams_poc/gates.py
DEFAULT_RULES = [
    rule("patch_present",      检查 patch 存在且非空),
    rule("tests_added",        检查 tests_added 非空),
    rule("no_hardcode_bypass", 检查 compliance.no_hardcode_bypass is True),
    rule("risk_acknowledged",  HIGH/CRITICAL 必须有回滚预案；MEDIUM 建议；LOW 不强制),
    rule("needs_human_review", HIGH/CRITICAL → pass=False → 强制转人工),
]
# overall 三态：
#   schema 失败 → FAIL（fail-closed）
#   规则全过   → PASS
#   否则       → NEEDS_REVIEW（→ L2 人工，默认拒绝）
```

- schema 校验真实执行（pipeline.py 中 validate_contract 实调用，非硬编码 True）
- 空规则列表 fail-closed（视为未校验 → NEEDS_REVIEW），杜绝"没校验=放行"

### 真实运行验证（2026-08-12）

quality-gate 对 fix-engineer 提案（PaymentStatus.java LEGACY_MAPPING 补丁 + 5 测试 +
MEDIUM + 5 步回滚预案）裁决：5 规则全过 → **overall=PASS**；L2 审批放行留痕。
另：schema BLOCK 场景测试验证 FAIL→默认拒绝全链（退出码 3）。

---

## 6. 机制④：LLM 适配与降级（对应 D1/D2 fail-safe）

### 设计意图

真实网关不可控（超时/截断/新枚举值/空响应）。**意图**：流水线不因 LLM 崩溃，但也不放行——
坏输出 → 确定性兜底结论（needs_human_review=true）→ 门禁 NEEDS_REVIEW → 审批默认拒绝；
**降级事件全部写证据链，失败不隐藏**。

### 实现（适配 → 归一化 → 重试 → 兜底）

1. **适配**：OpenAI 兼容 `/v1/chat/completions`；`max_tokens` 默认 8000（网关为推理型模型，
   与 reasoning 共享预算，不足会截断 content）；未设 `LLM_API_KEY` 时 401 → 捕获降级（fail-safe，不崩溃）
2. **解析**：兼容 markdown 代码块包裹；失败截取首尾花括号重试
3. **归一化**（sanitize_conclusion）：root_cause_type 新枚举→OTHERS（原文并入 root_cause 不丢信息）；
   confidence 字符串/越界→规整 0~1；evidence_refs 非前缀→`log:` 包装；impact_analysis 字符串→规整 object
4. **重试**：解析失败重试 2 次（对齐 SKILL.md 声明），每次记 llm-parse-failure
5. **兜底**：仍失败 → `_safe_conclusion()`（"根因待人工复核" + needs_human_review=true）/
   `_safe_proposal()`（补丁占位 + risk_level 规整 HIGH + compliance 兜底）——**完整满足 schema**，
   保证交接不因缺字段二次失败，但语义上是"待人工"

### 真实运行验证（2026-08-12）

- 真实 LLM（deepseek-v4-flash 经 Higress 网关）：HTTP 200，结论包/提案/门禁报告全部 schema 合规
- 坏输出测试（test_bad_llm_json_degrades）：13 个降级事件进证据链，流水线不崩溃，审批默认拒绝
- 修复记录：网关"推理型"模型 max_tokens 不足→空响应（已调 8000）；长输入空响应→fix-generation 精简上下文

---

## 7. 机制⑤：主数据 / 等价工具契约 / 审批留痕 / 经验沉淀

### 7.1 主数据（对应 Data Steward entity-registry-sync）

- defect_id / trace_id 由 Registry 签发：原子写（临时文件 + rename）+ 跨进程文件锁——多进程不重复
- 血缘：register(实体) + link(child, parent)——缺陷 → trace 父子链
- 状态目录可配置（AGENTTEAMS_POC_STATE），安装为包后不写 site-packages
- 方案层对应：Entity Registry 单写多读的最小实现；真实 AgentTeams 中由框架主数据统一签发

### 7.2 等价工具契约（对应 MCP 替代论证，docs/tool-contract.md）

| 工具 | 等价实现 | 六要素契约 | 迁移 MCP 成本 |
| --- | --- | --- | --- |
| repo-reader | `read_repo_bundle` | 协议=进程内函数；鉴权=只读+防 `..` 穿越；Schema=files[]；错误=结构化 `{ok:false}`；审计=evidence_refs 记录；幂等=只读 | 0.5 人日 |
| repo-writer | `write_draft_patch` | 仅草稿区白名单（禁 .git/生产路径）；defect_id 格式校验 | 1 人日 |
| test-runner | `run_tests` | POC 内确定性校验 tests_added；复赛接真实 pytest runner | 1 人日 |

**论证**：入参/出参均为 JSON Schema 可描述对象，与 MCP tool inputSchema 直接映射；
迁移仅协议适配（函数调用→MCPClient.call_tool），Schema/鉴权/审计语义不变——符合赛道
"仅需协议适配"论证。

### 7.3 审批留痕（对应 D5 人机交互）

- HumanApprover：fail-closed（默认拒绝）；显式 approve_fn 才可放行（CLI 默认"仅 PASS 自动放行"）
- 审批动作写证据链（human-approval 事件：gate_overall/high_risk/approved/approver/ts）
- 审批结果回填门禁报告（approved_by/approval_ts）→ 与 expected-output 逐字段对齐
  （test_golden_alignment：同一 trace/defect_id/approved_by/approval_ts）
- deny-on-timeout 为文档化策略（真实 AgentTeams 中由 Human 审批 + Element Web 完成）

### 7.4 经验沉淀（对应 N19 知识沉淀最小实现）

- 结论包按 root_cause_type 指纹沉淀缺陷模式（root_cause/confidence/fix_suggestion/needs_human_review）
- 始终写 kind='experience' 证据事件；可落盘 knowledge/patterns.jsonl 供 few-shot 复用
- 方案层对应：FullFlow-KnowledgeHub 知识回灌的机制雏形；复赛以 Nacos/PolarDB 引入正式 RAG

---

## 8. 工程细节清单（堆名词，不展开）

跨进程锁（msvcrt/fcntl + 进程内互斥）· fsync 落盘 · 原子写（tempfile + rename）· 状态目录可配置 ·
LLM key 不入库（显式传参 + .env.example 占位）· CLI 退出码语义（0 通过 / 2 证据链问题 / 3 审批拒绝 / 4 运行错误）·
黄金样本可复现（AGENTTEAMS_POC_STATE 固定 seq）· .gitignore 运行产物不入库（黄金样本保留）·
纯标准库 + jsonschema 唯一第三方依赖。

---

## 9. 测试体系（58 个全绿，六层）

| 层 | 文件 | 覆盖 |
| --- | --- | --- |
| 模块化 | test_evidence / test_registry / test_gates / test_handoff / test_tools | 证据链哈希/篡改/封口/并发、registry 单写、门禁各分支、契约准入/BLOCK、工具契约 |
| 集成 | test_pipeline / test_regressions | mock LLM 全链路、三次交接+审批留痕、人工拒绝 fail-closed、坏 LLM 降级、网络失败降级、经验沉淀+血缘 |
| 端到端 | test_e2e / test_regressions | CLI 进程级 run→verify、--deny 拒绝路径（approved=False、退出码非 0、证据链完整） |
| 对齐 | test_golden_alignment | expected-output 与 golden 逐字段对齐 |
| 状态机 | test_statemachine | 六态迁移表/顺序/乱序拒绝/重复拒绝/终态拒绝/无关消息/真实房间消息回放（两次闭环） |
| 审计导出 | test_audit_export | 审计报告装配/导出文件可写/篡改检出（integrity=INVALID） |

---

## 10. 真实运行时间线（2026-08-12 / 08-14，Embedded v1.2.2，两次独立闭环）

### 10.1 DF-0001 订单支付失败（27 条消息，overall=PASS）

完整 27 条消息见 `evidence/agentteams-runtime/team-room-timeline.jsonl`，关键节点：

| 消息 | 角色 | 内容 |
| --- | --- | --- |
| #0 | admin | 派发缺陷任务（订单支付失败：String→枚举契约漂移 + 堆栈） |
| #3 | defect-tracer | 收到任务，先查看任务状态与仓库证据包 |
| #4 | defect-tracer | **根因结论包**：root_cause=枚举迁移兼容性缺陷 / confidence=0.85 / impact=三链路 / needs_human_review=false（诚实标注 repo 不可见不编造） |
| #11 | fix-engineer | **Tool Guard 触发**：execute_shell_command（含 rm）→ 人类在环审批 |
| #18 | fix-engineer | **修复提案**：PaymentStatus.java LEGACY_MAPPING 兼容层补丁 + 5 测试 + MEDIUM + 5 步回滚预案 |
| #23 | quality-gate | **门禁报告**：5 规则全过 → overall=PASS（fail-closed 校验，schema_valid=true） |
| #24 | admin | **L2 审批放行**：approved_by=admin + approval_ts 留痕 |
| #26 | quality-gate | 门禁报告证据链已归档审批留痕 |

### 10.2 DF-0002 连接泄漏（14 条消息，NEEDS_REVIEW fail-closed 转人工）

完整 14 条消息见 `evidence/agentteams-runtime/live-connleak-timeline.jsonl`：

| 环节 | Worker | 真实产出 |
| --- | --- | --- |
| 任务输入 | admin | 派发连接泄漏缺陷（P99 120ms→8s、池耗尽、2 万用户受影响 40 分钟） |
| N14 定位 | defect-tracer | 根因结论：连接池耗尽，二义诚实标注（泄漏 vs 慢查询无法从堆栈区分，confidence=0.65，needs_human_review=true，未编造证据） |
| N15 修复 | fix-engineer | try-with-resources 重构补丁 + 5 条测试 + MEDIUM + 5 步回滚预案 + compliance 双 true |
| M4 门禁 | quality-gate | 5 规则真实执行：4 过 1 不过（needs_human_review 未通过）→ **NEEDS_REVIEW**（fail-closed 转人工，系统拒绝自动放行） |
| L2 审批 | admin（Human） | 有条件放行：泄漏修复先行合入；慢查询排查立 DF-0003；CI 门禁+晚高峰灰度观察 30 分钟 |
| 归档 | quality-gate | 审批结论回填门禁报告（approved_by/approval_ts）并归档留痕，DF-0002 闭环 |

配套资源：agt get 实测 4 Worker Running / Team Active（leaderReady 3/3）/ Human Active（L2）；
真实 LLM 经 Higress 网关 HTTP 200（凭证零暴露）；两次闭环状态机回放均 6 次合法迁移走完六态；
交接时延指标卡（10 个真实样本）：审批→归档 p50=8.3s、门禁→审批 p50=76.1s、提案→门禁 p50=326.3s。

---

## 11. 已知边界与后续（诚实标注）

1. AgentTeams 运行时已拉起（2026-08-12），两次闭环已跑通（08-14）；但 Element Web 界面操作录屏待补（评审素材）
2. Tool Guard 审批通道在聊天派发模式下交互不稳定（已用"直接输出 JSON"绕过；复赛按 D5 补齐真实审批流）
3. Mini 数据层（本地文件+JSONL）——Nacos/RocketMQ/PolarDB 复赛引入，Schema/契约/证据链可直接平移
4. 经验沉淀为机制雏形——正式 RAG 复赛引入
5. manifests 已按 v1.2.2 真实 CRD schema 核验并 apply 验证（agentteams.io/v1beta1）
