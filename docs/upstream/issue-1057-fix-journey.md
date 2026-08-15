# 完整排障与上游贡献复盘：AgentTeams v1.2.2 自定义 IP Base URL 的 503 问题

> 本文档完整记录一次「发现问题 → 定位根因 → 本地修复 → 提交上游 Issue/PR」的全过程，
> 作为本项目（GOAI 竞赛 · Agent Infra 赛道）的工程复盘沉淀，也可作为同类 Agent 基础设施
> 排障的方法论参考。
>
> 关联产出：
> - 上游 Issue 评论：https://github.com/agentscope-ai/AgentTeams/issues/1057#issuecomment-5263557203
> - 上游 PR：https://github.com/agentscope-ai/AgentTeams/pull/1171
> - 本地修复记录：`agentteams-poc/README.md` 第 7.5 节
> - 补丁文件：`docs/upstream/fix-1057.patch`
>
> 日期：2026-08-12

---

## 目录

1. [背景：我们在部署什么](#1-背景我们在部署什么)
2. [问题发现：全链路第一个 503](#2-问题发现全链路第一个-503)
3. [分层排查：从现象到根因](#3-分层排查从现象到根因)
4. [根因确认：字节码级证据](#4-根因确认字节码级证据)
5. [本地修复与端到端验证](#5-本地修复与端到端验证)
6. [上游提交：Issue 检索与差异分析](#6-上游提交issue-检索与差异分析)
7. [PR 起草、验证与提交](#7-pr-起草验证与提交)
8. [方法论沉淀：Agent 基础设施排障清单](#8-方法论沉淀agent-基础设施排障清单)
9. [时间线总览](#9-时间线总览)

---

## 1. 背景：我们在部署什么

**任务**：把 GOAI 竞赛的 `agentteams-poc`（缺陷定位→修复→门禁→L2 审批的 POC）从纯 Python 机制切片，升级为真实 AgentTeams 运行时闭环，产出评审所需运行证据。

**环境**：
| 组件 | 版本/配置 |
| --- | --- |
| 主机 | Windows 11 headless（无 Docker Desktop GUI），WSL2 Ubuntu 24.04 |
| 容器引擎 | Docker Engine 29.7.2（WSL2 内原生 dockerd，阿里云源安装） |
| AgentTeams | Embedded v1.2.2（`agentteams-install.sh` 非交互安装，杭州镜像源） |
| LLM | deepseek-v4-flash，OpenAI 兼容网关 `http://172.19.20.64:3000/v1`（内网 IP） |
| 架构 | agentteams-controller（Higress 网关 + Tuwunel Matrix + MinIO + Element Web）+ agentteams-manager + Workers |

**安装方式**（非交互）：
```bash
AGENTTEAMS_NON_INTERACTIVE=1 \
AGENTTEAMS_LLM_PROVIDER=openai-compat \
AGENTTEAMS_OPENAI_BASE_URL=http://172.19.20.64:3000/v1 \
AGENTTEAMS_LLM_API_KEY=<key> \
AGENTTEAMS_DEFAULT_MODEL=deepseek-v4-flash \
AGENTTEAMS_VERSION=v1.2.2 \
bash agentteams-install.sh
```

安装本身成功（Element Web :18088 / Higress 控制台 :18001 / Dashboard :13000 全部可用），
4 个 Worker（defect-tracer / fix-engineer / quality-gate / defect-flow-lead）+ Team + L2 Human 全部 `agt apply` 落地 Running。

---

## 2. 问题发现：全链路第一个 503

在 Matrix 团队房间向 `@defect-tracer` 派发缺陷任务后，Agent 响应：

```
[@defect-tracer] Error: Error occurred during execution of model: deepseek-v4-flash
(Details:  /tmp/copaw_query_error_p50bkp96.json)
```

查看错误文件，异常链末端：
```
openai.InternalServerError: Error code: 503
```

**初步判断**：Worker 容器 → LLM 的调用链有问题。但同一网关：
- 从 WSL 宿主直连 `172.19.20.64:3000` → **成功**（200，deepseek 正常回复）
- 从 Worker 容器内直连 → **成功**（网络通）
- 只有经 AgentTeams 的网关代理调用 → 503

说明问题不在上游 LLM，而在 **AgentTeams 内部的 LLM 代理层**（Higress AI 网关）。

---

## 3. 分层排查：从现象到根因

### 3.1 网关日志定位第一层根因

Higress 网关访问日志（`/var/log/agentteams/higress-gateway.log`）：

```
"response_code":"503","response_code_details":"cluster_not_found",
"route_name":"ai-route-default-ai-route.internal"
```

**第一层根因**：AI 路由（`ai-route-default-ai-route`）引用的上游 cluster 不存在。
`cluster_not_found` 是 Envoy 在"路由匹配到了、但没有可用上游集群"时的典型错误。

### 3.2 确认 provider 与 service source 状态

Higress console API（容器内 `127.0.0.1:8001`，需登录拿 session cookie）：

```bash
# 登录
curl -X POST http://127.0.0.1:8001/session/login \
  -d '{"username":"admin","password":"<安装密码>"}' -c cookies.txt

# 查 AI provider —— 存在且配置正确（tokens/openaiCustomUrl 都对）
GET  /v1/ai/providers/openai-compat
→ {"name":"openai-compat","type":"openai","protocol":"openai/v1",
   "rawConfigs":{"openaiCustomUrl":"http://172.19.20.64:3000/v1",
                 "openaiCustomServiceName":"openai-compat.dns",   ← 引用 .dns
                 "openaiCustomServicePort":3000}}

# 查 service sources —— 只有 higress-console 和 tuwunel，没有 openai-compat！
GET  /v1/service-sources
→ [{"name":"higress-console",...},{"name":"tuwunel",...}]
```

**第二层根因**：provider 存在，但它引用的**服务源（service source）不存在**——
`openai-compat.dns` 集群自然无从谈起。服务源创建必然失败过。

### 3.3 找到创建失败的原始错误

AgentTeams 的 controller 在安装时调用 console API 创建服务源，console 日志
（`/var/log/agentteams/higress-console.log`）：

```
WARN ... ValidationException occurs when calling
      com.alibaba.higress.console.controller.ServiceSourceController.add
com.alibaba.higress.sdk.exception.ValidationException: serviceSource body is not valid.
```

手动复现（用 AgentTeams 相同的 body）：
```bash
curl -X POST http://127.0.0.1:8001/v1/service-sources \
  -d '{"type":"dns","name":"openai-compat","domain":"172.19.20.64","port":3000,
       "protocol":"http","properties":{},"authN":{"enabled":false}}'
→ {"success":false,"message":"...ValidationException: serviceSource body is not valid."}
```

**第三层根因**：console 拒绝了 DNS 类型服务源的创建请求——校验在创建时就失败了。

---

## 4. 根因确认：字节码级证据

### 4.1 反编译校验器

从 `higress-console.jar` 中提取 Higress SDK 的 ServiceSource 校验器字节码
（`BOOT-INF/lib/higress-admin-sdk-0.0.1-SNAPSHOT.jar`）：

**`ServiceSource$DnsServiceSourceValidator.class`** 逻辑还原：
```java
validate(source):
  domains = Splitter.on(",").trimResults().omitEmptyStrings()
                        .splitToList(source.getDomain())
  if CollectionUtils.isEmpty(domains):
      return false                        // 空域名 → 失败
  return domains.stream().allMatch(d -> ValidateUtil.checkDomain(d))
                                        // 每个域名必须通过 checkDomain
```

**`ValidateUtil` 的常量池字符串**（正则原样）：
```
SERVICE_NAME_PATTERN: ^(?!-)[A-Za-z0-9-]{0,62}[A-Za-z0-9]$
DOMAIN_PATTERN:       ^(?:(?!-)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$
                      ↑ 点分标签，最后一段 TLD 必须 ≥2 个纯字母
IPV4_ADDRESS_PATTERN: (IPv4 校验)
```

### 4.2 根因链闭环

```
checkDomain("172.19.20.64")
  → DOMAIN_PATTERN 要求末段为 [a-z]{2,63}（纯字母 TLD）
  → "64" 是数字 → 匹配失败
  → DnsServiceSourceValidator 返回 false
  → console 抛 "serviceSource body is not valid"（ValidationException）
  → openai-compat 的 DNS 服务源从未被创建
  → provider 的 rawConfigs.openaiCustomServiceName = "openai-compat.dns" 引用了不存在的集群
  → Higress 网关所有 /v1/chat/completions 请求 → 503 cluster_not_found
```

**对比**：static 类型校验器（`StaticServiceSourceValidator`）用的是 `checkIpAddress`
（`IPV4_ADDRESS_PATTERN`），裸 IP 能通过——这正是修复方向。

### 4.3 共性判断

| Base URL 形态 | checkDomain 结果 | 是否触发 |
| --- | --- | --- |
| 域名（`https://api.deepseek.com` 等） | 通过 | 否（官方文档/CI 全是域名 → 官方未发现） |
| 裸 IP（`http://192.168.x.x:3000`、内网网关、Ollama、vLLM） | **失败** | **是，任何人必现** |

**结论：共性 bug，非环境特有。** 触发条件 = `AGENTTEAMS_OPENAI_BASE_URL` 使用 IP 地址。

---

## 5. 本地修复与端到端验证

### 5.1 修复方案

按 Higress 的校验语义，IP 主机必须走 **static 类型**服务源，并让 provider 引用 `.static` 后缀集群：

**① 创建 static 类型服务源**（console API，注意 domain 要带 `ip:port`）：
```bash
curl -X POST http://127.0.0.1:8001/v1/service-sources \
  -d '{"type":"static","name":"openai-compat","domain":"172.19.20.64:3000",
       "port":3000,"protocol":"http","version":"2","properties":{},
       "authN":{"enabled":false}}'
→ {"name":"openai-compat", ...}   # 成功！
```

**② 更新 provider 引用**（`openaiCustomServiceName`: `.dns` → `.static`）：
```bash
curl -X PUT http://127.0.0.1:8001/v1/ai/providers/openai-compat \
  -d '{"name":"openai-compat","type":"openai","protocol":"openai/v1","tokens":["<key>"],
       "rawConfigs":{"apiTokens":["<key>"],"protocol":"openai",
                     "openaiCustomUrl":"http://172.19.20.64:3000/v1",
                     "openaiCustomServiceName":"openai-compat.static",   ← 关键
                     "openaiCustomServicePort":3000,"agentteamsMode":true,
                     "id":"openai-compat","type":"openai"}}'
```

**③ 验证**（Higress 网关日志确认 cluster 就绪，用 Worker 的 consumer key 调用）：
```bash
curl -X POST http://127.0.0.1:18080/v1/chat/completions \
  -H "Authorization: Bearer <worker-gateway-key>" \
  -d '{"model":"deepseek-v4-flash","messages":[{"role":"user","content":"hi"}],"max_tokens":50}'
→ HTTP=200 time=1.18s   # ✅ LLM 全链路恢复
```

同时 Higress controller 日志确认服务源同步成功：
```
INFO ServiceEntry updated, host: openai-compat.static
INFO Registry Watcher is ready, type:static, name:openai-compat
```

### 5.2 修复后跑通完整业务闭环

LLM 恢复后，同一缺陷任务在 Matrix 房间完成端到端闭环（27 条消息时间线，证据见
`evidence/agentteams-runtime/team-room-timeline.jsonl`）：

1. **N14 defect-tracer**：@ 定位 → 根因结论包（枚举迁移兼容性缺陷 / confidence 0.85 / 影响面三链路，诚实标注 repo 不可见不编造证据）
2. **N15 fix-engineer**：收结论 → 修复提案（PaymentStatus.java LEGACY_MAPPING 兼容层补丁 + 5 条测试 + MEDIUM + 5 步回滚预案；期间触发 **Tool Guard 人工审批**——人类在环真实演示）
3. **M4 quality-gate**：5 条确定性门禁规则全过 → overall=PASS
4. **L2 human-approver**：admin 审批放行（approved_by/approval_ts 留痕）→ quality-gate 归档

---

## 6. 上游提交：Issue 检索与差异分析

### 6.1 检索已有 Issue（避免重复提交）

用 GitHub Search API 多关键词检索：

| 关键词 | 结果 |
| --- | --- |
| `503 cluster_not_found` | #533（OpenAI 服务类自定义 503）、#31/#83（closed）等 |
| `serviceSource body is not valid` | **无结果**（我们是首个记录该校验错误与根因的） |
| `OPENAI_BASE_URL IP` | **#1057 [open]**：`[BUG] openai-compat provider fails when using IP:port base URL` ← 命中 |
| `503 in:title` | #96、#513 等 |

**结论：Issue #1057 已存在（2026-07-17，yaoyi098 报告，label=bug，open），不需要新建。**

### 6.2 差异分析：#1057 与我们发现的异同

阅读 #1057 正文 + 其评论（作者补充了 3 个 bug 的完整分析）：

| | #1057 作者分析 | 我们的独立验证 |
| --- | --- | --- |
| Bug 1：IP 被无条件注册为 DNS 类型服务源 | ✅ 一致 | ✅ 一致，且**补上了缺失的第三层证据** |
| Bug 2：openaiCustomUrl 携带端口 | ✅ 一致（PR #1061 open 处理中） | ✅ 在我们的 console 版本中非阻塞（带端口也能 200） |
| Bug 3：只 POST 不 PUT（幂等缺失） | ✅ 一致 | 未复测（改善项非根因） |
| **根因层次** | 描述为"Envoy DNS cluster 无法解析裸 IP" | **更精确：console 校验层 checkDomain 正则直接拒绝 IP → 服务源从未创建**（字节码证据） |

关键推论：**#1057 建议的"剥离端口"修复（#1061）并不能解决 IP 场景**——因为
`checkDomain("192.168.1.10")` 无论带不带端口都会失败；必须换 static 类型。

### 6.3 历史 PR 状态核实

- **PR #1090**（RerankerGuo）：修复全部 3 个 bug（与我们方案一致），但 2026-08-11 被作者**自行关闭**，
  原因："overlap with #1061 and subsequent gateway/provider changes... should be addressed by a new minimal patch against the current provider schema"
- 检查 commit `07982e20`（PR 头分支）：**不在 main**（compare 显示 diverged，behind 29 commits）
- **核实 current main**：`initializer.go` 仍无条件 `EnsureServiceSource`（DNS）+ 硬编码 `.dns` 后缀
  → **bug 在 main 上仍复现**

**行动决策**：不新建 issue（#1057 已覆盖）；按 #1090 作者的指引，基于当前 main 提**最小 patch PR**；
同时在 #1057 下补充我们的独立根因证据（补齐"校验层拒绝 IP"这一层）。

---

## 7. PR 起草、验证与提交

### 7.1 最小 patch 设计

基于当前 main（aa650cc），只改 `agentteams-controller/internal/initializer/initializer.go`：

```go
// ① import 增加 "net"
// ② openai-compat 分支（原 343 行附近）：
svcName := "openai-compat"
svcSuffix := "dns"
if net.ParseIP(host) != nil {
    // 裸 IP 无法注册为 DNS 类型服务源（Higress console checkDomain 拒绝 IP，
    // Envoy DNS 集群也无法解析）；改用 static 服务源。
    svcSuffix = "static"
    if err := i.Gateway.EnsureStaticServiceSource(ctx, svcName, host, port); err != nil {
        logger.Error(err, "failed to register openai-compat static service source (non-fatal)")
    }
} else {
    if err := i.Gateway.EnsureServiceSource(ctx, svcName, host, port, proto); err != nil {
        logger.Error(err, "failed to register openai-compat service source (non-fatal)")
    }
}
time.Sleep(2 * time.Second)
raw := map[string]interface{}{
    "agentteamsMode":          true,
    "openaiCustomUrl":         cfg.OpenAIBaseURL,
    "openaiCustomServiceName": svcName + "." + svcSuffix,   // ← IP 时为 .static
    "openaiCustomServicePort": port,
}
// ③ default 分支（未识别 provider + 自定义 URL）：同样的 IP 检测逻辑
```

设计要点：
- **最小化**：只做 503 根因（Bug 1）；端口剥离留给 #1061（open，避免 PR 冲突）；幂等 GET→PUT 未包含
- **向后兼容**：域名路径行为与原来完全一致（DNS + `.dns`）
- **覆盖完整**：openai-compat 分支 + default 分支两处同样的 bug 都修

### 7.2 验证

```bash
# 克隆 main → 建分支 → 打 patch
git clone --depth 1 https://github.com/agentscope-ai/AgentTeams.git
git checkout -b fix/openai-compat-ip-service-source
# 应用修改（见 fix-1057.patch）

# Go 编译验证（WSL 装 golang-go 1.22）
go build ./internal/initializer/   → rc=0 ✅

# 端到端方向验证：本地手动等效修复已在 v1.2.2 实测 200 ✅
```

diff 统计：`1 file changed, 30 insertions(+), 7 deletions(-)`

### 7.3 GitHub 认证（headless 环境的坑）

本机 gh CLI 未登录、无 PAT。使用 **device flow**：
```bash
gh auth login -h github.com -p https -w
# 输出一次性设备码 6E3D-A4A3 → 用户浏览器打开 https://github.com/login/device 输入
# 注意：非交互 shell 中 gh 进程易被回收，需 setsid 后台运行 + 轮询 gh auth status
```

### 7.4 提交

```bash
# fork（xiaodingjiang/AgentTeams）→ 推分支
gh repo fork agentscope-ai/AgentTeams --clone=false
git push fork fix/openai-compat-ip-service-source

# 创建 PR（body 用 --body-file 避免特殊字符转义）
gh pr create --repo agentscope-ai/AgentTeams \
  --head xiaodingjiang:fix/openai-compat-ip-service-source \
  --base main \
  --title "fix(initializer): use static service source for IP-based openai-compat base URLs" \
  --body-file pr-body.md
→ https://github.com/agentscope-ai/AgentTeams/pull/1171  ✅ OPEN

# 补充 Issue 证据评论
gh issue comment 1057 --repo agentscope-ai/AgentTeams --body-file issue-comment.md
→ https://github.com/agentscope-ai/AgentTeams/issues/1057#issuecomment-5263557203  ✅
```

---

## 8. 方法论沉淀：Agent 基础设施排障清单

### 8.1 本次问题的时间线诊断模式（可复用）

```
现象（Agent 报模型错误）
  → 查 Worker 错误详情文件（copaw_query_error_*.json）→ 定位到 503
  → 直连上游 vs 经网关对比（隔离网络/上游问题）
  → 看网关访问日志（cluster_not_found = 上游集群缺失）
  → 查 console 状态（provider 在、service source 不在 = 创建阶段失败）
  → 复现创建请求（拿到原始 ValidationException）
  → 反编译校验器（字节码级确认正则拒绝 IP）
  → 对照 static 类型校验（确认修复方向）→ 修复 → 端到端验证
```

**通用原则**：
1. **分层隔离**：先区分"上游问题 vs 代理问题 vs 配置问题"，每层用最小请求验证
2. **看日志要看到 response_code_details**：`cluster_not_found` 这类 Envoy 细节直接指向集群层
3. **控制面 vs 数据面**：provider/service source 是控制面配置，cluster 是数据面产物；
   配置存在 ≠ 数据面就绪
4. **字节码/反编译是最后的铁证**：校验逻辑正则从 class 常量池原样提取，无歧义

### 8.2 本次踩过的环境坑（headless Windows + WSL）

| 坑 | 解法 |
| --- | --- |
| Docker Desktop GUI 起不来 | WSL2 内装原生 dockerd（阿里云源） |
| `sudo` 在无 tty 下卡密码 | `wsl -u root` 直连 |
| 嵌套 bash 变量转义地狱 | 一律写成脚本文件（`.sh`/`.py`）docker cp 进容器执行 |
| 容器内 vs 宿主端口不同 | controller 容器内 Higress=8080 / Matrix=6167；宿主映射 18080 |
| gh 设备码进程被回收 | `setsid` 后台 + 轮询 `gh auth status` |
| 带反引号/特殊字符的 PR body | `--body-file` 传文件 |

### 8.3 上游贡献的注意事项

1. **提交前必搜**：多关键词检索已有 issue（含不同表述），避免 duplicate
2. **差异分析**：即使有已有 issue，也要验证其根因分析是否完整、是否真的能修复
   （#1057 的"剥离端口"方案就漏掉了校验层根因）
3. **核实 main 状态**：历史 PR 可能被关/未合并，commit 可能不在 main；
   `git compare main...commit` 判断 diverged
4. **最小 patch 优先**：只修根因，避免与在途 PR 冲突（端口剥离留给 #1061）
5. **证据要硬**：字节码正则、实测 200、编译通过、向后兼容说明——让维护者无可辩驳

---

## 9. 时间线总览

| 时间（2026-08-12） | 事件 |
| --- | --- |
| 03:10 | AgentTeams Embedded v1.2.2 安装完成（WSL2 + Docker Engine 29.7.2） |
| 03:19 | 4 Worker + Team + Human 创建 Running |
| 03:2x | 首条缺陷任务 → defect-tracer 报 LLM 503 |
| 03:30 | 网关日志定位 `cluster_not_found`；确认 provider 存在、service source 缺失 |
| 03:31 | console 日志复现 `ValidationException: serviceSource body is not valid` |
| 03:35 | 手动创建 static 服务源成功（dns 类型 4 个变体全部失败） |
| 03:36 | provider `openaiCustomServiceName` 修正为 `.static` → LLM 200 ✅ |
| 03:38–03:50 | 缺陷闭环重跑成功：N14 定位 → N15 修复（Tool Guard 审批）→ M4 门禁 PASS → L2 放行 |
| 03:52 | 运行证据采集入库（evidence/agentteams-runtime/） |
| 14:00–14:20 | 字节码反编译确认根因（checkDomain 正则拒绝 IP）；更新 README 7.5 |
| 14:30–15:00 | GitHub 检索：#1057 存在；分析差异；核实 main 仍复现；#1090 被作者关闭 |
| 15:10 | 克隆 main → patch → Go 编译验证 → 分支提交 |
| 15:20 | device flow 认证（xiaodingjiang）→ fork → push |
| 15:30 | **PR #1171 创建（OPEN）** + **Issue #1057 证据评论发布** |

---

## 附：关联文件索引

| 文件 | 内容 |
| --- | --- |
| `docs/upstream/fix-1057.patch` | PR 完整 diff（基于 main aa650cc） |
| `docs/upstream/pr-description.md` | PR #1171 描述全文 |
| `docs/upstream/issue-1057-comment.md` | Issue #1057 证据评论全文 |
| `agentteams-poc/README.md` §7.5 | 本地修复记录（含部署复现） |
| `agentteams-poc/evidence/agentteams-runtime/` | 真实运行证据（房间时间线 + 资源快照） |
