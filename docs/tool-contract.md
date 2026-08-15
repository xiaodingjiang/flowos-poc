# 工具集成契约（等价 MCP 契约）

> 赛道 Checklist 要求：未使用 MCP 时须给出等价工具集成契约，覆盖
> **协议 / 鉴权 / Schema / 错误处理 / 审计 / 迁移成本** 六要素。
> 本包不引入 MCP Server，三个 Skill 声明的依赖工具（repo-reader / repo-writer /
> test-runner）以**包内 Python 函数 + 文件系统**实现等价能力，本文档给出逐项契约。
> 迁移到 MCP Server（复赛）：每个工具实现为一个 MCP tool，协议适配层约 0.5~1 人日/工具。

## 0. 通用约定

| 要素 | 说明 |
| --- | --- |
| 协议 | 进程内函数调用（Python），数据为 JSON 可序列化对象；MCP 迁移时改为 JSON-RPC（stdio/SSE） |
| 鉴权 | 本地文件系统权限（只读/草稿区写）；无网络鉴权。迁移 MCP 后走 MCP 鉴权（OAuth/token） |
| Schema | 入参/出参见下表；与 contracts/*.schema.json 同风格 |
| 错误处理 | 调用失败返回结构化 `{"ok": false, "error": "..."}` 或抛 `ValueError`；上层降级（见 SKILL.md 失败处理） |
| 审计 | 每次工具调用由调用方写入证据链（kind='handoff' 的 payload 中附工具名/参数摘要）；MCP 迁移后在 Server 侧记 Audit 日志 |
| 幂等 | 三个工具均为只读/幂等写（追加式），重复调用无副作用 |

## 1. repo-reader（等价：`repo_bundle_read`）

Skill 依赖：`repo-reader (MCP, 只读)` —— 本包内对应 `scenarios/order-pay-fail/input/repo-bundle/` 目录读取。

| 要素 | 契约 |
| --- | --- |
| 调用入口 | `def read_repo_bundle(repo_dir: Path) -> dict`（`src/agentteams_poc/tools.py`） |
| 入参 Schema | `{"repo_dir": "string(路径，必填)"}` |
| 出参 Schema | `{"files": [{"path": "string", "content": "string", "bytes": "integer"}], "ok": true}` |
| 鉴权 | 只读打开；对目录外的路径（`..` 穿越）返回错误 |
| 错误处理 | 目录不存在 → `{"ok": false, "error": "repo dir not found"}`；文件不可读 → 记 error 并跳过 |
| 审计 | 调用方在结论包 `evidence_refs` 记录 `repo:<path>`；证据链 handoff 事件保留参数摘要 |
| 迁移到 MCP | 实现 `mcp.tool(name="repo-reader")`，入参 `repo_dir`，返回同上；协议适配仅 `urllib`→`MCPClient.call_tool`，约 0.5 人日 |

## 2. repo-writer（等价：`repo_bundle_write_draft`）

Skill 依赖：`repo-writer (MCP, 仅草稿区写)` —— 本包内 fix-engineer 只把补丁写入
`proposal["patch"]`（字符串 diff），落盘为草稿文件需显式调用。

| 要素 | 契约 |
| --- | --- |
| 调用入口 | `def write_draft_patch(repo_dir: Path, patch: str, defect_id: str) -> Path`（`src/agentteams_poc/tools.py`） |
| 入参 Schema | `{"repo_dir": "string", "patch": "string", "defect_id": "string(^DF-\\d{4}$)"}` |
| 出参 Schema | `{"draft_path": "string", "ok": true}` |
| 鉴权 | 仅写 `repo_dir/drafts/` 草稿区；禁止写 `.git/`、`src/` 生产路径（白名单校验） |
| 错误处理 | 非草稿区路径 → `{"ok": false, "error": "outside draft area"}`；写入失败 → error 返回 |
| 审计 | 调用方在提案 `compliance.note` 记录草稿路径；证据链保留写入摘要 |
| 迁移到 MCP | `mcp.tool(name="repo-writer")`，鉴权边界移到 MCP Server 白名单；约 1 人日 |

## 3. test-runner（等价：`run_bundle_tests`）

Skill 依赖：`test-runner (MCP, 执行自测)` —— 本包内为确定性门禁中的测试存在性校验
（`tests_added` 非空）与语法级补丁检查。

| 要素 | 契约 |
| --- | --- |
| 调用入口 | `def run_tests(proposal: dict) -> dict`（`src/agentteams_poc/tools.py`）；当前由 `QualityGate._tests_added` 确定性实现 |
| 入参 Schema | `{"tests_added": "array[{name:string, type:enum[unit,integration,regression]}]"}` |
| 出参 Schema | `{"pass": "bool", "detail": "string", "tests": "integer"}` |
| 鉴权 | 无外部执行权限；POC 内不做真实测试执行（复赛接 pytest runner） |
| 错误处理 | 缺 `tests_added` → `{"pass": false, "detail": "未添加任何测试"}` |
| 审计 | 门禁报告 `rule_results[].detail` 记录；证据链 gate 事件保留 |
| 迁移到 MCP | `mcp.tool(name="test-runner")`，内部接真实 pytest/测试容器；约 1 人日 |

## 4. 等价性论证

- 三个工具均以「文件系统 + 确定性函数」实现 MCP tool 的读/写/执行语义；
- 入参/出参均为 JSON Schema 可描述对象，与 MCP tool 的 `inputSchema` 直接映射；
- 鉴权边界（只读 / 草稿区白名单 / 无外部执行）在函数内显式校验，迁移时平移为 Server 侧策略；
- 审计：证据链已记录每次交接的工具依赖与产物；MCP 迁移仅需在 Server 侧补 Audit 日志。

## 5. 迁移成本汇总

| 工具 | 实现量 | 适配层 | 总成本 |
| --- | --- | --- | --- |
| repo-reader | 20 行 | 0.5 人日 | 0.5 人日 |
| repo-writer | 30 行 | 0.5 人日 | 1 人日 |
| test-runner | 15 行 | 1 人日 | 1 人日 |

> 结论：迁移到 MCP Server 仅需协议适配（`urllib`/函数调用 → `MCPClient.call_tool`），
> Schema/鉴权/审计语义不变，与赛道「仅需协议适配」的论证一致。
