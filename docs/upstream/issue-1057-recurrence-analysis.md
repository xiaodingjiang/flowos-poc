# 503 复发机制深挖（2026-08-14，PR #1171 补充证据）

> ✅ **已发布**（2026-08-16）：本文件全文已作为评论发布到 PR #1171——
> https://github.com/agentscope-ai/AgentTeams/pull/1171#issuecomment-5303246259

## 1. 复发事实

- 2026-08-12：修复（service source static + provider 引用 .static）→ 闭环跑通
- 2026-08-14：26 小时后 Worker 休眠唤醒，LLM 全部 503
- 现场定位：provider 的 `openaiCustomServiceName` 又变回 `openai-compat.dns`（.static 被覆盖）

## 2. 决定性实验（复现）

| 步骤 | provider 状态 |
| --- | --- |
| 重启前（已修复状态） | `openai-compat.static` |
| `docker restart agentteams-controller` + 45s | **`openai-compat.dns`** ← 默认值回填 |

结论：**controller 重启即复发**——启动路径无条件覆盖 provider 配置。

## 3. 根因（二进制证据）

`/usr/local/bin/agentteams-controller`（Go 二进制）符号表与字符串池：

- 符号：`EnsureAIProvider`、`EnsureModelProviderAuth`（controller/internal/controller）
- 字符串池（三处 `openai-compat` 上下文）：
  1. `higress login: %w` + `/v1/ai/providers/` + **`openai-compat.dns`**——启动时登录 console 并 PUT provider，serviceName **硬编码 .dns**
  2. `create %s: %w` + `openai-compat`——create provider 调用
  3. `failed to register openai-compat service source (non-fatal)`——service source 注册失败仅告警不中断

## 4. 完整故障链

```
controller 启动/重启
  → EnsureAIProvider：higress login → PUT /v1/ai/providers/（硬编码 openai-compat.dns）
  → console 中修复过的 .static 被覆盖回 .dns
  → service source 注册失败（non-fatal，DNS 类型被校验拒绝——issue 本体的根因）
  → .dns cluster 从未存在
  → Higress 路由 /v1/ → cluster_not_found
  → Worker LLM 调用 4 次重试全 503 → MODEL_EXECUTION_FAILED
```

## 5. 上游修复建议（PR #1171 补充）

1. **EnsureAIProvider 幂等化**：provider 已存在且可用时不覆盖（读-改-写而非无条件 PUT）；
2. **后缀按 service source 实际类型拼接**：static → `.static`、DNS → `.dns`，或允许 IP 走 static 分支；
3. **启动覆盖改为显式开关**：仅在 `--force-provider` 或 provider 缺失时写回默认值；
4. **service source 注册失败改为阻塞或告警**：当前 non-fatal 导致 .dns 悬挂引用静默存在。

## 6. 现场处置（缓解）

PUT provider `openaiCustomServiceName=openai-compat.static`（console API）→ 立即恢复；
但在 controller 下次重启前，任何修复都会被再次覆盖——**缓解不是根治**。
