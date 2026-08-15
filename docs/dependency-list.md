# 依赖与第三方声明

## 运行时依赖
| 依赖 | 版本 | 用途 | 可替代 |
| --- | --- | --- | --- |
| Python | >=3.9 | 运行时 | — |
| jsonschema | >=4.0 | 交接契约 Schema 校验 | 可去掉（handoff 有最小字段兜底，见 contracts/handoff.py） |

## 测试依赖
| 依赖 | 用途 |
| --- | --- |
| pytest | 运行 58 个测试（模块化→集成→端到端→回归→对齐→状态机→审计导出） |

## AgentTeams 生态（复赛引入，均为 Apache-2.0 类开源）
| 组件 | 版本 | 承担职责 | 替代/降级 |
| --- | --- | --- | --- |
| AgentTeams（Hiclaw） | v1.2.2（2026-08-12/14 已实测） | 多 Agent 协同框架（Manager/Worker/Team/Human CRD + Matrix 房间） | 本 POC 以纯 Python 等价承载（交接契约/证据链/门禁/主数据），见 docs/tool-contract.md 迁移论证；真实运行时两次闭环已跑通（27+14 条消息） |
| Nacos | 3.x | Skill 注册/配置/版本治理 | 本地配置文件 |
| MinIO | 开源 | 大文件证据句柄 | 本地文件 |
| RocketMQ | 5.x | 事件总线 | 进程内事件 |
| PolarDB for PostgreSQL | 开源版 | 主数据/审计/向量 | SQLite + pgvector |
| Higress | 最新 | AI 网关/鉴权/路由 | LiteLLM 类轻量代理 |

## 第三方声明
- 本包不引入任何闭源 SDK；LLM 调用走 OpenAI 兼容协议（`/v1/chat/completions`），供应商可任意切换（DeepSeek/通义/Kimi/智谱等）。
- 真实密钥不入库：`.env.example` 只给占位；代码无默认 key；运行时从环境变量读取，未配置时 `--mock 0` 确定性降级。
