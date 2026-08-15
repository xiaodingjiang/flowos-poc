# Issue #1057 补充评论（英文版，用于提交 GitHub）

> 我们在真实环境（AgentTeams Embedded v1.2.2）独立复现了此问题，并完成了字节码级根因验证和端到端修复验证，补充如下证据：

---

**Independent reproduction & bytecode-level root cause confirmation (AgentTeams Embedded v1.2.2)**

We hit the exact same failure with `AGENTTEAMS_OPENAI_BASE_URL=http://172.19.20.64:3000/v1` on a fresh Embedded v1.2.2 install: every LLM call returned `503 cluster_not_found`. Digging into the installed Higress console (higress-admin-sdk), we confirmed a **third layer** to the root cause that complements the analysis above:

**Higress console rejects bare IPs at validation time — the DNS service source is never created at all.**

- `ServiceSource$DnsServiceSourceValidator.validate()` splits `domain` by `,` and requires every segment to pass `ValidateUtil.checkDomain()`.
- `ValidateUtil.DOMAIN_PATTERN = ^(?:(?!-)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$` — the final TLD label must be **2+ letters**.
- `checkDomain("172.19.20.64")` fails (`64` is not a letter TLD) → console returns `ValidationException: serviceSource body is not valid` → the `openai-compat` DNS service source is **never created** → provider's `openaiCustomServiceName=openai-compat.dns` references a nonexistent cluster → gateway returns `503 cluster_not_found`.

So even with the port stripped (PR #1061), a bare-IP host still fails validation. The **static** service-source type is the correct path: `StaticServiceSourceValidator` uses `checkIpAddress()` (IPV4_ADDRESS_PATTERN), which accepts bare IPs.

**Verified workaround (end-to-end, production-grade):**
1. Create a **static** service source via console API:
   `POST /v1/service-sources {"type":"static","name":"openai-compat","domain":"172.19.20.64:3000","port":3000,"protocol":"http","version":"2","properties":{},"authN":{"enabled":false}}`
2. Update the provider:
   `PUT /v1/ai/providers/openai-compat` with `rawConfigs.openaiCustomServiceName: "openai-compat.static"`
3. All LLM calls succeed (HTTP 200, verified).

**Status on current `main` (checked today):** `agentteams-controller/internal/initializer/initializer.go` still unconditionally calls `EnsureServiceSource` (DNS) for both the `openai-compat` branch and the default provider branch, and still hardcodes `openaiCustomServiceName: "...dns"`. The bug is reproducible on current main.

**Proposed minimal patch** (PR submitted): detect `net.ParseIP(host) != nil` → use `EnsureStaticServiceSource` + `<provider>.static` suffix for IP hosts; keep DNS for domain hosts. This is backward compatible (domain-based setups unchanged) and fixes both the `openai-compat` and default-provider branches.
