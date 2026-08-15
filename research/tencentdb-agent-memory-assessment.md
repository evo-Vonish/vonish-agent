# TencentDB-Agent-Memory 对 VonishAgent Context OS 的适配评估

> 审计日期：2026-08-10
> 基线：官方 [v2.0.0](https://github.com/TencentCloud/TencentDB-Agent-Memory/releases/tag/v2.0.0)，commit `0aff21a2d9f2b8a0354aaa80a2e586aab4054562`
> 结论：值得接入为实验性 MemoryCore 投影与候选检索器，但不替换 VonishAgent 的事实源、治理层、VCCS 或 Context Compiler。

> 实施状态（2026-08-10）：评估后的完整能力已通过 anti-corruption layer 接入，包含
> L0-L3、Skill、Metadata/ACL/Loadout、Wiki、CodeGraph、Memory Hub、持久化投影队列、
> 删除账本与 Agent 工具；运行边界和部署说明见
> [`project/docs/tencentdb-agent-memory.md`](../project/docs/tencentdb-agent-memory.md)。

## 1. 为什么它值得接

它不是“又一个向量库”。它把长期记忆组织为：

```text
L0 Conversation → L1 Atom → L2 Scenario → L3 Core / Persona
```

这与我们的“原始事件 → 原子记忆 → 场景/语义 → 活跃 Core Page”高度同构。官方 v2.0.0 还提供：

- SQLite FTS5/BM25、dense embedding 与 RRF 混合召回；
- 异步 L1/L2/L3 提炼管线；
- Scenario Markdown 与 Persona/Core 文件；
- team/user/agent/task/session 隔离字段；
- Skill、Wiki、CodeGraph、ACL、Loadout 与 OpenTelemetry；
- 独立 MemoryCore 服务及 v3 HTTP API，适合通过 adapter 接入自研 Agent。

官方架构说明见 [README_CN](https://github.com/TencentCloud/TencentDB-Agent-Memory/blob/v2.0.0/README_CN.md#L223-L244)，v3 客户端契约见 [TypeScript SDK](https://github.com/TencentCloud/TencentDB-Agent-Memory/blob/v2.0.0/sdk/memory-core/typescript/src/v3/client.ts#L108-L274)。

## 2. 为什么不能整体替换

| 维度 | TencentDB-Agent-Memory v2.0.0 | Context OS 仍需自己掌握 |
|---|---|---|
| 原始事件 | L0 主要是 user/assistant，并可能过滤、清洗 | 完整 Message、ToolCall、文件/网页证据与可回放 Event Journal |
| Provenance | L1 内部有 `source_message_ids`，但 SQLite reader 会重建为空；L2/L3 缺 claim-level 强链 | source refs、derived_from、模型/prompt/version |
| 时间 | timestamp、created/updated 和部分情景时间 | event/valid/observed/recorded 四时间与 as-of query |
| 冲突 | LLM 决定 store/update/merge/skip | 并存 claim、supersede/dispute/retract 与冲突集 |
| 删除 | L0/L1 物理删除，L2/L3 单独修改 | tombstone、跨正文/向量/摘要/缓存/备份的级联 purge 与回读验证 |
| 权限 | 资产 ACL 较完整 | memory 不能授予发送、删除、支付、执行等 capability |
| 活跃页 | L3 Persona/Core | 有证据、可重建、带 probes 的 Core Memory Page 与 Turn Capsule |

尤其需要注意：

1. `conversation/delete` 只删除 L0，不会级联撤销已经生成的 L1/L2/L3；L3 没有完整 purge API。
2. `shouldExtractL1()` 中的 prompt-injection 拒绝调用在 v2.0.0 被注释掉；XML 标签也不是安全边界。[sanitize.ts](https://github.com/TencentCloud/TencentDB-Agent-Memory/blob/v2.0.0/MemoryCore/src/utils/sanitize.ts#L132-L218)
3. `V3_STRICT_ISOLATION` 默认关闭；生产必须主动开启并禁止 default bucket。
4. 官方完整部署曾默认留空 MemoryCore Bearer key，因为 Proxy 不能透传；不能把 8420 暴露到公网。[部署配置](https://github.com/TencentCloud/TencentDB-Agent-Memory/blob/v2.0.0/deploy/global-images/.env.example#L72-L82)
5. v2.0.0 标签内 MemoryCore 包版本仍写作 `2.0.0-beta.1`，Python SDK 为 `0.2.0`，且截至审计日 PyPI 包不存在；版本面仍快速变化。
6. 仓库未包含 README benchmark 的完整数据、脚本、模型参数和统计材料。PersonaMem 48%→76% 应视为厂商报告，须自行复现。[官方 benchmark](https://github.com/TencentCloud/TencentDB-Agent-Memory/blob/v2.0.0/README_CN.md#L248-L260)

## 3. 采用的边界

```text
写入
Vonish Message / ToolCall（事实源）
        └─ 完成回合后，可选异步 mirror → Tencent L0

读取
本地显式 UserMemory ───────────────┐
Tencent L1 + L3 candidate recall ─┼→ 统一 RecallHit
                                   └→ 去重/预算/不可信数据编码
                                      → ContextBuilder

保持不动
ConversationMemory / VCCS / context_map / exact tool-result recall
```

明确拒绝：

- 不部署 MemoryProxy 的 system-prompt 直注入路径；
- 不让 Tencent L0 取代 VonishAgent 数据库原始事件；
- 不把上游 `instruction` 或高 priority 映射为系统策略；
- 不把上游物理删除描述成完整遗忘；
- 不跟随默认分支或 `latest` 镜像，部署时固定 v2.0.0 commit/tag 或镜像 digest。

## 4. 已落地的试点

VonishAgent 现在包含一个默认关闭的 v3 wire adapter：

- `services/tencentdb_memory.py`：L0 capture、L1 search、L3 Core read、严格响应包络与显式隔离字段；
- `services/long_term_memory.py`：统一本地数据库记忆与远端候选，远端失败不影响聊天；
- `ContextBuilder`：不再依赖进程内空字典，能够召回数据库 `UserMemory`；
- completed turn：只有本地消息成功提交后，才可选择异步镜像到 Tencent L0；
- 所有召回以有界 JSONL `untrusted data` 呈现，role-like 标签被转义；
- `disabled / shadow / active` 三种模式，默认 `disabled`；远端 capture 再单独 opt-in。

配置示例：

```dotenv
TENCENTDB_MEMORY_MODE=shadow
TENCENTDB_MEMORY_ENDPOINT=https://memory.internal.example
TENCENTDB_MEMORY_API_KEY=...
TENCENTDB_MEMORY_SERVICE_ID=...
TENCENTDB_MEMORY_TEAM_ID=...
TENCENTDB_MEMORY_AGENT_ID=...
TENCENTDB_MEMORY_CAPTURE_ENABLED=false
```

- `shadow`：在首字响应关键路径之外执行远端召回并记录延迟/命中数，但不注入模型。
- `active`：远端 L1/L3 与本地显式记忆共同进入有界、不可信的数据块。
- `capture_enabled`：把完成回合镜像到 L0。由于上游尚无可验证级联 purge，生产阶段暂不建议开启。

## 5. 晋级门槛

从 shadow 晋级 active 前至少满足：

- 跨用户、跨 team、跨 agent 泄漏为 0；
- 远端超时或畸形响应不增加聊天失败率；
- 中文、文件路径、精确标识符的 recall@k/MRR 优于本地 baseline；
- prompt-injection 记忆获得工具权限为 0；
- superseded/disputed 事实不会直接作为当前真值；
- 删除 L0 后，L1/L2/L3 不再召回旧内容；在上游补齐前，必须由我们的 tombstone gate 阻断；
- p95 recall 延迟和注入字符预算达标；
- 在统一模型、统一数据和统一 judge 下复现 PersonaMem、LongMemEval 与 VonishAgent 专属回放集。

最终定位：**TencentDB-Agent-Memory 是优秀的记忆执行引擎与候选检索器；VonishAgent Context OS 仍然负责真相、权限、时间、冲突、删除和上下文编译。**
