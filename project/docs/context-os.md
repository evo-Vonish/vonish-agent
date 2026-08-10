# Context OS

> **系统**: Agent 工作台系统
> **状态**: 本文区分当前实现与目标设计；最后核对于 2026-08-10。

---

## 六层上下文架构

ContextBuilder 当前按六个装配槽组装发送给模型的上下文。它们是 assembly
slots，不等同于长期记忆内核的六种对象：

```
┌──────────────────────────────────────────┐
│ Layer 6: User Query (用户查询)            │  ← 当前用户输入
├──────────────────────────────────────────┤
│ Layer 5: Tool Definitions (工具定义)      │  ← 可用工具 JSON Schema
├──────────────────────────────────────────┤
│ Layer 4: Recent Messages (近期消息)       │  ← 最近 N 轮对话
├──────────────────────────────────────────┤
│ Layer 3: Workspace State (工作区状态)     │  ← 文件列表 + 变更摘要
├──────────────────────────────────────────┤
│ Layer 2: Memory (长期记忆)                │  ← 向量召回的相关记忆
├──────────────────────────────────────────┤
│ Layer 1: System Prompt (系统提示)         │  ← 基础行为 + 格式规范
└──────────────────────────────────────────┘
```

---

## Context Profile（预算配置）

四档预设配置，控制上下文窗口使用：

| Profile | 当前 max_tokens | memory top-k | 适用场景 |
|---------|-----------------|--------------|----------|
| **Cheap** | 256K | 5 | 简单问答、短对话 |
| **Balanced** | 256K | 12 | 一般开发任务 |
| **Max** | 256K | 30 | 大型项目分析 |
| **Custom** | 256K | 12 | 特殊需求 |

---

## Token Budget 与压缩状态

当前 Builder 保留完整消息历史，不执行下表所述的旧消息渐进压缩；超过固定
256K 限制时会拒绝构建。工具结果另有 head + key sections + tail 压缩以及 VCCS
精确召回。这一节原先描述的是目标设计，不是当前运行时行为。

目标中的 Core Memory Page、Turn Capsule 和受约束语义压缩仍需独立实现与评测。

---

## Memory Selector

当前长期记忆路径为：

1. **本地事实源**：`user_memories` 数据库；使用有界 lexical/recency/confidence
   baseline 召回，已接入 ContextBuilder。
2. **TencentDB Agent Memory（可选）**：通过独立 MemoryCore v3 HTTP adapter
   获取 L1 Atom 与 L3 Core/Persona。`shadow` 在首字关键路径之外只记录结果，
   `active` 才并行召回并把候选合并到不可信数据块；远端失败会回退本地。
3. **远端候选生成**：Tencent MemoryCore 内部可使用 BM25、dense embedding 和
   RRF，但这不等于 VonishAgent 本地已经部署 pgvector/BM25/RRF。

`ConversationMemory` / VCCS、pin/unpin、`context_map` 与精确工具结果召回仍是
独立的会话内链路，不由 Tencent adapter 替换。

当前接入不再局限于召回：L0-L3、Skill、Metadata/ACL/Loadout、Wiki、CodeGraph、
Memory Hub、事务投影队列、删除账本和 Agent `memory` mode 均已实现。部署与运维见
[TencentDB-Agent-Memory 完整接入](./tencentdb-agent-memory.md)。

详见 [TencentDB-Agent-Memory 专项评估](../../research/tencentdb-agent-memory-assessment.md)。

---

## 核心文件

- `context_builder.py` — 六层上下文组装
- `context_profile.py` — 四档预算配置
- `token_budget.py` — 渐进式压缩阈值
- `services/long_term_memory.py` — 本地事实源、远端候选与安全格式化
- `services/tencentdb_memory.py` — Tencent MemoryCore v3 wire adapter
- `services/memory_projection.py` — 与消息同事务的 durable outbox、重试与删除账本
- `services/memory_platform.py` — Skill、ACL/Loadout、Wiki/CodeGraph 治理 facade
- `memory_selector.py` — 旧的进程内 compatibility baseline；不再是 Builder 主路径
- `context_memory.py` — VCCS、pin 与会话内精确召回
