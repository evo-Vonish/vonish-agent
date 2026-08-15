# OpenCode x DeepSeek Harness 深度对比与注入路线

状态：第一阶段架构研究
日期：2026-08-15

## 1. 研究范围

本报告基于以下本地源码快照：

- OpenCode：`anomalyco/opencode`，`dev@4643e65`
- DeepSeek Harness：`deepseek-ai/deepseek-harness`，`master@47f9438`
- VonishAgent：当前工作区，不修改现有未提交内容

主要源码证据：

- `external/agent-reference/opencode/CONTEXT.md`
- `external/agent-reference/opencode/specs/v2/session.md`
- `external/agent-reference/opencode/specs/v2/tools.md`
- `external/agent-reference/opencode/specs/v2/instructions.md`
- `external/agent-reference/opencode/packages/core/src/session/runner/llm.ts`
- `external/agent-reference/opencode/packages/core/src/tool/registry.ts`
- `external/agent-reference/opencode/packages/core/src/plugin.ts`
- `external/agent-reference/deepseek-harness/docs/architecture.md`
- `external/agent-reference/deepseek-harness/docs/agent-lifecycle.md`
- `external/agent-reference/deepseek-harness/docs/subsystems/session.md`
- `external/agent-reference/deepseek-harness/docs/tool-execution-pipeline.md`
- `external/agent-reference/deepseek-harness/docs/capability-seams.md`

本文的“注入”不是把 DSH 源码复制到 OpenCode，也不是把 Cordis 和 Effect 同时塞进一个进程。目标是：

> 以 OpenCode 的成熟产品边界、持久化、Provider 生态和客户端协议为宿主，将 DSH 已验证的生命周期、插件组合、Agent 作用域、工具管线、事件语义和投影设计逐层移植进去。

## 2. 执行结论

OpenCode 最新 V2 与 DSH 已经在多个方向趋同：

- 都采用 typed service 和 scoped lifecycle。
- 都把 Session 逐步转向 durable event source。
- 都将工具注册和工具执行从 Agent Loop 中抽离。
- 都在削弱大型应用服务，将策略移到插件。
- 都区分持久事实与进程内协调状态。

因此，不能把 OpenCode 当前 V2 当作旧架构全部推倒。正确策略是三类处理：

1. **保留 OpenCode**：它已经更完整或更适合生产的部分。
2. **注入 DSH**：OpenCode 尚未完成，但 DSH 已形成清晰契约的部分。
3. **重新设计**：两边都不能直接满足 VonishAgent 云端、多模式和办公交付需求的部分。

优先级最高的 DSH 注入不是插件商店，也不是 UI，而是：

1. DSH Tool Execution Pipeline
2. DSH Agent/Session lifecycle taxonomy
3. DSH scoped capability overlays
4. DSH projection registry
5. DSH request reconstructability
6. DSH capability seam discipline

## 3. 总体比较矩阵

| 维度 | OpenCode | DSH | 注入决策 |
|---|---|---|---|
| 产品完整度 | CLI、TUI、Desktop、Server、SDK、Provider、MCP 较完整 | Harness 和 Web/Headless Profile，仍为开发预览 | 保留 OpenCode 产品外壳 |
| 运行框架 | Effect Layer、Location Node、Global Node | Cordis plugin tree、fiber、effect disposer | 保留 Effect，移植 DSH 语义 |
| 插件哲学 | V2 正在把行为移出 Core，但 Core 仍有固定服务图 | Everything is a plugin，无特权业务核心 | 逐步削薄 OpenCode Core，不移植 Cordis |
| 插件生命周期 | Effect Scope，支持 add/remove/wait | 注册即 effect，卸载自动反向撤销，支持层叠覆盖 | 加强 OpenCode 的 scoped overlay 与回退语义 |
| Session 输入 | Durable admitted inbox，promotion 原子化 | Agent inbox 支持 next-turn/next-step 和丰富 splice，但主要绑定 live agent | 保留 OpenCode durable inbox，吸收 DSH 路由词汇 |
| Session 历史 | Durable EventV2 + SQL projection + message tables | Append-only SessionEvent log 是唯一事实源 | 保留 OpenCode 存储，引入 DSH 更严格事件语义 |
| 模型历史 | 从投影消息构造 | 直接从 session surface 派生 | 保留 OpenCode SQL projection，明确 surface projection |
| 上下文 | Typed Context Source、Snapshot、Epoch、safe boundary | Prompt section registry、request/header、inject | OpenCode 主导；补 DSH 请求重建能力 |
| Provider 延续 | 明确保留 Native Continuation Metadata | Adapter seam 和完整 request header | OpenCode 主导 |
| Turn/Step | Step 事件存在；Session Drain 明确不是 durable domain | Turn 和 Step 都是明确的 durable boundary | 增加 durable Turn，但不把进程 Drain 当作事实 |
| Agent Loop | V2 runner 正在拆分，仍有多个明确 TODO | 默认 loop 可替换，生命周期已形成稳定事件图 | 用 DSH 状态机重构 OpenCode runner |
| Tool Registry | 类型安全、作用域注册、stale call 捕获、结果 bounding | pre/guard/around/post/finalize/result 完整管线 | 以 DSH 管线替换 OpenCode 简单 settle 路径 |
| Tool 输出 | 完整输出托管文件 + bounded model projection | model result + error identity + opaque UI meta + spill | 合并两者 |
| Tool 调度 | 当前本地调用 eager 且未限并发 | barrier、rolling pool、executionMode、模型顺序提交 | 注入 DSH 调度器 |
| 权限 | Agent rules + saved approvals，部分执行器自行授权 | pre-execute + approval + monotonic guards | 统一到 DSH 式不可逆 guard 管线 |
| Projection | 固定 SessionProjector 写 SQL 表 | 插件注册纯 fold unit，版本化 cache，一致水位 | 新增通用 Projection Registry |
| UI 扩展 | 主要依赖消息 Part 和客户端既有组件 | Tool presentation intent + Conversation Node | 注入中立展示意图，不允许 UI 猜工具 JSON |
| 持久化 | SQLite EventV2，事务和序号成熟 | Persistence seam，可替换 JSONL/SQLite | 保留 OpenCode 实现，抽象 EventStore seam |
| 崩溃恢复 | 持久 Inbox 较强；provider dispatch ambiguity 仍待设计 | open turn/tool crash repair 和 interrupted 终态更明确 | 合并两边恢复语义 |
| 多会话并发 | process-global coordinator 按 Session 串行，不同 Session 并行 | 每 Agent driver 与 scope 独立 | 保留 OpenCode coordinator，增加 durable ownership |
| 多节点运行 | 明确列为后续工作 | 主要仍是单机插件运行 | VonishAgent 自行实现 lease/fencing |
| Profile/Mode | Agent 配置、Location 服务、插件 | ordered bundles + profile + patch overlay | 用 typed Profile 实现 Chat/Work/Code |
| Capability seam | 有 Service，但部分能力仍直接依赖具体实现 | Definition/Provider/Consumer 三角色明确 | 全面采用 DSH seam 审查标准 |
| API 合同 | HttpApi 为权威来源，可生成 Promise/Effect Client | API Gateway/Typert，但产品面较新 | 保留 OpenCode API 合同 |

## 4. OpenCode 必须保留的优势

### 4.1 Durable Prompt Admission

OpenCode 将用户输入分成两个阶段：

```text
PromptAdmitted -> durable inbox
Prompted       -> model-visible history
```

这比“先放进内存队列，Agent claim 后再写历史”更适合前端离线、多窗口、断线重连和云端运行。

必须保留的性质：

- 同一个 message ID 重试具有幂等性。
- admission 与 promotion 分离。
- promotion 与可见消息投影原子提交。
- steer 与 queue 有明确的不同推进规则。
- 进程崩溃不会丢掉尚未进入模型历史的用户输入。

DSH 的 `next-turn` / `next-step` 词汇可以加入，但不能退回进程内 Inbox 作为唯一事实源。

### 4.2 Context Epoch

OpenCode 的 Context Source 是当前两者中更完整的上下文抽象：

- 稳定 namespaced key
- 类型 codec
- infallible/stale-while-revalidate loader
- baseline/update/removal renderer
- model-hidden snapshot
- safe provider-turn boundary
- immutable cache baseline
- compaction 后创建新 epoch
- Context Source 变化生成 durable chronological system message

DSH 的 System Prompt Registry 更适合简单静态段落，而 OpenCode Context Epoch 更适合长期会话、Provider cache 和动态工作区。

结论：不替换 Context Epoch。只补入 DSH 的 request/header、插件作用域和可重建约束。

### 4.3 Provider、Catalog 与 Integration

OpenCode 已经拥有大范围 Provider 支持、Credential、Model Variant、Catalog Transform、Integration Connection 和 provider-native continuation 处理。

这部分直接移植 DSH adapter 会造成能力回退。DSH 应贡献 adapter 生命周期和测试范式，而不是替换 Provider 生态。

### 4.4 Authoritative API Contract

OpenCode 将具体 HttpApi 作为客户端合同来源，并生成 Promise/Effect 客户端。这一点非常适合 VonishAgent：

- 前后端事件类型不再手写两遍。
- SSE 新事件不会再次触发白名单漂移。
- Embedded 与 Networked 共享同一 Router 和 Handler。
- 测试可以替换 transport，而不替换业务调用面。

### 4.5 Tool Output Store

OpenCode 已经把“模型看到的有界结果”和“完整结果的托管文件”分开。应保留该机制，并增加 DSH 的语义摘要、展示 meta、错误 identity 和可展开引用。

## 5. DSH 应注入 OpenCode 的核心设计

### 5.1 Everything is a Plugin 的约束，而不是 Cordis 本体

OpenCode V2 已有 Effect Service 和 Effect Scope，因此不应在同一运行时再引入 Cordis。需要移植的是以下约束：

- 业务能力不得依赖具体 Provider。
- 注册必须由 Scope 拥有。
- 卸载必须自动撤销注册和覆盖。
- 同名注册采用有序 overlay，卸载顶部后恢复前一项。
- Agent Loop 只是 Agent Service 的一个 Provider。
- Tool、Prompt、Projection、Policy、Presenter 都是独立贡献。
- 插件不能拿到无限权力的 host object。

OpenCode 当前 PluginV2 已具备 child Scope，但 Host 能力表仍偏固定，Location service graph 仍较刚性。应增加“按 capability 注入，而不是按整个应用对象注入”的细粒度 host。

### 5.2 Agent-scoped Realm

OpenCode 的 ToolRegistry 是 Location-scoped；Agent 主要通过 permission rules 过滤工具。这不能完整表达：

- Chat 模式不挂载 Workspace 能力。
- Work 模式挂载文档、Research 和 Artifact。
- Code 模式挂载 Worktree、Shell、LSP 和 Sandbox。
- 同一 Location 内两个 Agent 使用不同 Provider 或执行后端。
- 一个 Subagent 继承或隔离父 Agent 的能力。

需要引入 DSH 式 agent child scope：

```text
Application Scope
  -> Location Scope
    -> Session/Agent Scope
      -> Turn Scope
        -> Tool Invocation Scope
```

每一层可以增加或限制能力，但下层不能绕过上层的 deny guard。

### 5.3 Typed Event Domains

OpenCode EventV2 很强，但目前主要表达 durable publish/project 和 live subscription。DSH 额外区分：

- Durable Session facts
- Live Agent coordination
- Capability policy/interception

并提供不同 dispatch mode：

- `emit`：提交后的事实通知
- `serial`：有顺序的终止检查
- `parallel`：并行 checkpoint/flush
- `waterfall`：可包裹或转换的中间件

OpenCode 不必复制 Cordis API，但应该引入同等语义的 typed hook runner。否则插件只会继续依赖任意回调和应用内部方法。

### 5.4 Durable Turn/Step Taxonomy

OpenCode 正确地规定 Session Drain 不是 durable entity。这个原则应保留。

但 DSH 的 durable Turn 仍然有价值。两者并不冲突：

- Drain：当前进程的一次调度行为，不持久化。
- Turn：从一批用户/系统输入开始，到模型不再欠后续步骤为止的业务边界。
- Step：一次 Provider Request 加其工具执行。

建议新增：

```text
turn/started
step/started
provider/request-prepared
assistant/*
tool/*
step/ended
turn/ended
```

`turn/ended.reason` 至少包括：

```text
completed
aborted
blocked
error
max_tokens
interrupted
```

这样 UI 工作区间、审计、成本、错误恢复和“最后一个 Tool 后静默停止”都有可验证终态。

### 5.5 Request Reconstructability

OpenCode 持久化 Context Epoch baseline，但没有完整落实 DSH 的：

> Model-visible means logged.

每次实际 Provider 请求应持久记录可重建 envelope：

```text
provider/model/variant
generation controls
exact rendered system context
effective agent prompt
advertised tool schemas and registration generation
provider-native request options
context epoch id
history boundary
```

不要求保存 Secret，也不要求保存最终 HTTP body。目标是从日志中重建“模型为什么看到了这些内容”，而不是重放授权凭据。

这能解决：

- Provider 切换后无法解释请求差异。
- Tool schema 热更新后 stale tool call 无法审计。
- System Prompt 修改后旧会话不可复现。
- 上下文压缩后无法确定当时模型看到什么。

### 5.6 完整 Tool Execution Pipeline

OpenCode V2 当前的核心路径大致是：

```text
lookup -> decode -> execute -> encode -> bound -> settle
```

DSH 的目标管线更完整：

```text
capture advertised registration
  -> pre-execute waterfall
  -> approval
  -> monotonic guards
  -> around-execute waterfall
  -> tool body
  -> post-execute waterfall
  -> normalize
  -> definition finalize
  -> immutable result notification
  -> durable tool/result
  -> presentation projection
```

必须移植的性质：

- 工具身份在 Provider Turn materialize 时捕获，执行中不能被热更新替换。
- guard 只能 deny/abstain，不能覆盖另一个 guard 的 deny。
- approval 在 guard 前后有明确位置，缺少交互能力时 fail closed。
- timeout/retry/metrics 作为 around wrapper，不侵入工具正文。
- thrown tool 也要进入 post policy 和 normalization。
- cancellation 不能被 broad catch 吃掉。
- tool failure 是正常模型可见结果，不等于 workflow failure。
- result 在 durable append 前冻结并验证 lossless JSON。
- Tool presenter 读取同一份持久 meta，刷新后重建相同卡片。

这是第一批真正应该修改 OpenCode Core 的位置。

### 5.7 Tool Scheduling

OpenCode V2 当前代码明确写着 eager local tool execution 尚未限并发。DSH 已定义更成熟的模式：

- barrier calls
- bounded rolling pool
- reclassify before start
- 允许并行执行，但按模型调用顺序提交 result
- 所有工具 settle 后才进入下一 Provider Step

建议为 ToolDefinition 增加：

```ts
executionMode: "parallel" | "barrier" | "serial"
concurrencyKey?: string
timeoutPolicy?: string
resultOrder: "model"
```

实际超时、重试和限流由 Pipeline Provider 提供，不写死在 ToolDefinition。

### 5.8 Projection Registry

OpenCode 当前 SessionProjector 是固定映射器：每新增一种 Agent/UI 状态，都要改中央 projector 或新增专门 SQL 投影。

DSH 的 ProjectionDefinition 更适合插件化产品：

```text
key
schema
init()
apply(previous, event)
view(state)
stateVersion
```

建议在 OpenCode EventV2 上建立 `ProjectionRegistry`：

- 插件注册 pure fold unit。
- 统一订阅 durable event stream。
- 每个 projection 有 version。
- snapshot 返回一致 `asOfSeq`。
- cache 用 `(aggregate, key, version, seq, value)`。
- 插件卸载后 projection 能力自然消失。
- UI 只消费完成投影，不自行扫描和猜测事件。

VonishAgent 可以用它承载：

- 工作流区间
- Todo
- 当前目标
- Browser running
- Artifact 列表
- Research 汇总状态
- Tool failure aggregation
- Session runtime status

### 5.9 Presentation Intent 与 Conversation Node

DSH 把工具执行和 UI 展示分离：工具可提供中立的 call/result presentation intent，前端决定具体视觉实现。

VonishAgent 不应再根据工具名和 JSON 内容猜卡片。建议把显示数据持久化为：

```text
presentation.kind
presentation.title
presentation.summary
presentation.status
presentation.locations
presentation.diff
presentation.resources
presentation.actions
presentation.privateMeta
```

复杂功能使用稳定 business id 组合为 Conversation Node，例如：

- Browser Session
- Research Run
- PPT Build
- DOCX Build
- User Interaction
- Approval
- Background Job

### 5.10 Capability Seam 审查标准

每一个跨层能力必须同时回答：

1. Service Definition 是什么？
2. Provider 有哪些实现？
3. Consumer 通过什么接口调用？

例如文件能力：

```text
FileSystem service
  providers: local / sandbox / remote workspace
  consumers: read tool / edit tool / LSP / artifact renderer
```

如果新增远程 Sandbox 需要修改 read、edit、shell、LSP 四套代码，说明 seam 设计失败。

## 6. 不应从 DSH 注入的部分

### 6.1 不引入 Cordis Runtime

OpenCode 已经深度使用 Effect。再引入 Cordis 会产生两套：

- Scope
- Dependency Injection
- Event Dispatch
- Error Model
- Fiber Lifecycle
- Resource Finalizer

应将 DSH 的设计映射成 Effect Service、Layer、Scope、Ref、Queue 和 Stream。

### 6.2 不替换 OpenCode Durable Inbox

DSH 的 live Agent inbox 具有更灵活的 next-turn/next-step 操作，但 OpenCode 的 durable admission 更适合云端。只移植路由和事件语义。

### 6.3 不默认持久化每个原始 Token Chunk

DSH 将 raw assistant chunks 写入 canonical log，回放精度高，但对十人以内云 Agent 仍会带来显著写放大。

建议：

- connected UI：使用 ephemeral delta。
- durable log：按时间或字符阈值 coalesce。
- assistant/message：保存最终完整内容与 source ranges。
- debug profile：可开启 raw chunk durability。

### 6.4 不采用无限制 Everything-is-a-Plugin

以下能力必须是小型可信内核：

- Identity and tenancy
- Authorization root policy
- Durable EventStore transaction
- Secret access
- Runtime ownership fencing
- Schema/version validation

其他业务能力才允许插件化。否则恶意插件可以替换系统的信任根。

### 6.5 不照搬整行 Config Patch

Chat/Work/Code 应使用 schema-validated typed profile，而不是任意 YAML 覆盖整个配置行。配置必须支持来源、优先级、diff、回滚和策略限制。

## 7. 目标架构

```mermaid
flowchart TB
  Client["Vonish Workbench"]
  API["OpenCode HttpApi Contract"]
  Edge["Vonish Edge Plugin Pack"]
  Runtime["OpenCode V2 Runtime"]
  Events["Durable EventStore"]
  Context["Context Epoch Engine"]
  Agent["DSH-style Agent State Machine"]
  Pipeline["DSH-style Tool Pipeline"]
  Projections["Projection Registry"]
  Python["Vonish Python Capability Workers"]
  Exec["Execution Runtime / Sandbox"]

  Client --> API
  API --> Runtime
  Edge --> Runtime
  Runtime --> Events
  Runtime --> Context
  Runtime --> Agent
  Agent --> Pipeline
  Pipeline --> Python
  Pipeline --> Exec
  Events --> Projections
  Projections --> Client
```

### 7.1 可信内核

- EventStore
- Identity/Tenant boundary
- Runtime ownership lease
- Schema registry
- Secret broker
- Root policy

### 7.2 Location 作用域

- Provider Catalog
- Workspace provider
- Project instructions
- MCP connections
- Plugin set

### 7.3 Agent 作用域

- Chat/Work/Code Profile
- Tools and restrictions
- Prompt contributors
- Skills
- Artifact capabilities
- Agent-local policy

### 7.4 Invocation 作用域

- cancellation
- timeout
- retry budget
- approval receipt
- telemetry span
- captured tool registration

## 8. 从 OpenCode 边缘开始的注入顺序

### Phase 0：Donor Isolation

目标：不污染参考仓库，不阻塞 VonishAgent 当前开发。

- 保留 `external/agent-reference/*` 为只读参考快照。
- 新建独立 Runtime fork 或 vendor branch，不直接编辑 shallow clone。
- 记录 upstream commit、补丁栈和许可证。
- 每项注入先写契约测试，再改宿主。

### Phase 1：Edge Tool Bridge

先不改 Agent Loop，让 OpenCode 从插件边缘调用 VonishAgent 现有 Python Tool Service。

```text
OpenCode Plugin
  -> fetch Vonish tool catalog
  -> materialize individual typed tool definitions
  -> execute through HTTP/IPC bridge
  -> retain full result in ToolOutputStore
  -> publish structured presentation intent
```

验收条件：

- OpenCode 能真实调用 Research、PPT、DOCX 和 Browser 工具。
- Tool failure 作为结果返回，不中断 Session。
- 前端重连后能恢复 Tool 卡片。
- Tool catalog 更新不会让旧 call 调用到新实现。

### Phase 2：Tool Pipeline Replacement

这是第一项 Core 注入：将 OpenCode `ToolRegistry.settleWith()` 扩展为明确 Pipeline。

新增内部服务：

```text
ToolPolicyRegistry
ToolGuardRegistry
ToolMiddlewareRegistry
ToolPresentationRegistry
ToolScheduler
```

保持现有 `Tool.make()` 和 ToolOutputStore 兼容，让已有工具无需一次性重写。

### Phase 3：Projection Registry

在 EventV2 上建立插件化投影，不立即删除现有 SessionProjector。

采用双轨：

```text
EventV2
  -> legacy SessionProjector
  -> new ProjectionRegistry
```

先迁移 Todo、Runtime Status、Tool Summary 和 Artifact；消息历史最后迁移。

### Phase 4：Turn/Step and Request Envelope

- 增加 durable Turn boundary。
- 保留 Session Drain 为 process-local coordinator。
- Provider 调用前写入 prepared request envelope。
- Provider 调用后保证一个明确 terminal event。
- 恢复逻辑根据 durable facts，而不是根据前端是否连着。

### Phase 5：Agent-scoped Profiles

将 Chat/Work/Code 从 UI 模式改为真正的 Agent Profile：

```text
Chat = conversation + light research
Work = workspace + research + office artifacts
Code = workspace + worktree + shell + LSP + browser
```

Profile 决定能力组合；UI 只显示当前组合，不负责控制后端权限真相。

### Phase 6：Agent Loop Provider Replacement

OpenCode 的 SessionRunner 接口保持不变，替换其默认实现为 DSH 式状态机：

```text
claim -> pre-step -> prepare request -> stream -> settle batch
      -> continuation checkpoint -> next step or turn end
```

这样 API、Session Store、Context Epoch、Catalog 和客户端不需要同时替换。

### Phase 7：Capability Seam Extraction

按 blast radius 依次抽离：

1. Subprocess
2. Filesystem
3. Sandbox
4. Browser
5. Worktree
6. Artifact Store
7. Subagent

完成后，本地 Provider 可以替换成云端隔离 Provider，而不修改工具定义。

## 9. 第一批编码切入点

### Slice A：Pipeline Contract

只增加类型和测试，不改变现有执行结果：

```text
ToolExecutionContext
PreToolDecision
ToolGuard
ToolMiddleware
PostToolDecision
ToolFinalOutcome
```

然后让当前 settle 路径通过一个默认全部放行的 Pipeline。

### Slice B：Presentation Envelope

在 Tool settlement 中增加可选的结构化展示数据，保证：

- 不进入模型结果正文。
- 可持久化、可回放。
- 无对应前端能力时仍可回退到文本。

### Slice C：Durable Turn End

先给每次 OpenCode runner continuation 添加明确的 Turn terminal reason，并建立 invariant：

> 每个已开始 Turn 最终必须 exactly once 结束或在 crash repair 中标记 interrupted。

### Slice D：Projection Registry MVP

先实现内存 fold 和一致 `asOfSeq`，再加 SQLite cache。第一个 projection 使用 `runtime.status`，不触碰消息历史。

## 10. 主要风险

### 10.1 OpenCode V2 仍在迁移

它同时存在 legacy `packages/opencode` 和新 `packages/core`。必须只在 V2 seam 上工作，避免把旧逻辑继续带入新内核。

### 10.2 事件双写不一致

迁移期 legacy projector 和新 projection 会并存。任何双写必须以同一 durable event transaction 为源，不能在两个调用点分别写状态。

### 10.3 插件热卸载与进行中调用

进行中的 Tool Invocation 必须捕获注册 generation。卸载只影响下一次 materialize，不能替换正在执行的 handler。

### 10.4 Provider 原生元数据

Reasoning signature、hosted tool result 和 provider item ID 不能被通用 JSON 文本化。OpenCode 的 native continuation 规则必须继续作为主导。

### 10.5 所有东西都插件化造成信任根消失

身份、租户、Secret、EventStore 和 root policy 必须保持内核所有权。

### 10.6 过早替换前端

前端只能消费稳定投影。运行时事件和投影尚未收敛前，大改 UI 会再次出现工具顺序错乱、刷新丢卡片和模式串线。

## 11. 决策摘要

### 保留 OpenCode

- Durable admitted prompt inbox
- SQLite EventV2 transaction and aggregate sequence
- Context Source and Context Epoch
- Provider/Catalog/Integration ecosystem
- Native continuation metadata rules
- ToolOutputStore
- HttpApi and generated clients
- Location service ownership
- Multi-session local coordinator

### 从 DSH 注入

- Plugin-owned reversible overlays
- Agent-scoped realm
- Typed event dispatch modes
- Durable Turn/Step lifecycle
- Request/header reconstructability
- Full tool execution pipeline
- Monotonic guards
- Tool scheduler and barriers
- Projection registry and versioned cache
- Presentation intent and Conversation Node
- Capability seam discipline
- Plugin-owned invariants
- Agent factory replaceability
- Typed Profiles/Bundles semantics

### VonishAgent 自行实现

- Multi-tenant identity and quota
- Distributed run lease and stale-owner fencing
- Python capability worker bridge
- Research/PPT/DOCX/Spreadsheet artifact domains
- Chat/Work/Code product profiles
- Workbench artifact editing and citation workflow
- Cloud workspace isolation

## 12. 最终判断

OpenCode 应作为宿主，因为它已经拥有更完整的产品面、Provider 生态、持久输入、Context Epoch 和 API 合同。

DSH 应作为内核设计规范，因为它对 Agent 生命周期、Tool Pipeline、作用域覆盖、投影、展示和能力边界的定义更完整。

第一项实际注入应从 **OpenCode ToolRegistry 的边缘兼容层** 开始，随后替换其内部 settle 管线。这样可以最早接入 VonishAgent 的真实工具，同时验证 DSH 的生命周期设计，又不需要立刻重写 OpenCode Session、Context 或客户端。

## 13. 源码级注入地图

下表是下一轮可以直接编码的落点。OpenCode 列是宿主接入位置，DSH 列是设计参考，不表示复制整份实现。

| 能力 | OpenCode 宿主位置 | DSH 设计来源 | 第一项改动 | 明确不做 |
| --- | --- | --- | --- | --- |
| Tool 合同 | `packages/core/src/tool/tool.ts` 的 `Definition`、`Context`、`settle` | `packages/core/tools/src/index.ts` 的 `ToolDefinition`、`ToolExecution`、`ToolExecutionResult` | 新增与现有 `Definition` 兼容的 `ToolExecutionContext` 和终态联合类型 | 不改变现有工具 schema，不要求工具作者立即迁移 |
| Tool 注册与执行 | `packages/core/src/tool/registry.ts` 的 `register`、`materialize`、`settleWith` | `packages/core/tools/src/index.ts` 的 staged scheduler 和完整 pipeline | 在 `settleWith` 外围接默认放行 Pipeline，保持当前返回值完全一致 | 不绕过 captured materialization，不允许卸载替换进行中的 handler |
| 工具并发调度 | `packages/core/src/session/runner/llm.ts` 的 `runTurnAttempt` 和 tool execution loop | `packages/core/agent-loop/src/tool-calls.ts` | 引入 exclusive barrier 与有界 rolling pool，结果按模型调用顺序发布 | 不做无界 `Promise.all`，不按完成时间打乱结果 |
| Turn/Step 生命周期 | `packages/schema/src/session-event.ts` 当前只有 `Step.Started/Ended/Failed`，runner 中的 `runTurn` 只是进程内编排边界 | `packages/core/session/src/types.ts` 的 `turn/start`、`turn/end`、`step/start`、`step/end` 和 `TurnEndReason` | 新增 durable Turn 和 exactly-once terminal reason，同时保留既有 Step 事件兼容性 | 不把正常工具失败升级为工作流崩溃 |
| 请求可重建 | `packages/core/src/session/context-epoch.ts` 与 runner 的 provider request 构建处 | `packages/core/session/src/request-header.ts`、`packages/core/session/src/types.ts` 的 `request/header` | 持久化 canonical request envelope：模型配置、系统提示哈希、工具 schema 哈希、Context Epoch | 不重复持久化 Secret，不把 provider 临时凭证写进事件 |
| 会话投影 | `packages/core/src/session/projector.ts` 与 EventV2 aggregate sequence | `packages/session/session-projection/src/index.ts` 的 `ProjectionDefinition`、`stateVersion`、`asOfSeq` | 先注册只读 `runtime.status` projection，与 legacy projector 对读验证 | 不在两个入口分别写状态，不先替换消息投影 |
| 前端 Tool 展示 | Tool settlement 和会话事件中的 metadata 扩展点 | `packages/core/tools/src/presentation.ts` | 增加可选 `presentation` envelope，支持 terminal、diff、search、read、web、artifact | 不把展示 JSON 塞进模型正文，不让前端解析工具私有输出猜卡片 |
| 插件生命周期 | `packages/core/src/plugin.ts` 的 PluginV2 child scope | DSH 的 scope-owned overlays 和 disposer 语义 | 用 Effect child scope 实现可逆 Tool/Projection/Profile 注册 | 不引入第二套 Cordis 容器、事件总线或 fiber runtime |
| Agent 作用域 | `packages/core/src/location-service-map.ts` 和 runner 获取配置的位置 | DSH Agent realm、factory、profile/bundle | 在 Location 下增加 Agent/Turn/Invocation scope，Chat/Work/Code 只作为 typed profile | 不把三种模式复制成三套 runner，不动态修改全局 system prompt |
| Python 工具桥 | 新增 OpenCode PluginV2，不修改 Provider 或 Session API | DSH capability seam 与 Tool pipeline | 拉取 VonishAgent Tool catalog，映射 schema，经 HTTP/IPC 执行并写 ToolOutputStore | 不把 Python worker 逻辑搬进 TypeScript 进程 |

### 13.1 OpenCode 现有能力对应的具体符号

- `packages/schema/src/session-event.ts`
  - `PromptAdmitted`：持久但尚未对模型可见的输入。
  - `Prompted`：已晋升为模型历史的输入。
  - `ContextUpdated`：Context Source 更新事实。
  - 当前存在 `Step.Started/Ended/Failed`、`Tool.Called/Success/Failed`；不存在 durable `Turn.Started/Ended`。Turn 必须作为新 schema 增加，而不是误认为已有能力。
- `packages/core/src/session/projector.ts`
  - 已投影 `PromptAdmitted`、`Prompted`、`ContextUpdated` 和 Step 事件，适合作为新 Projection Registry 的对照真值。
- `packages/core/src/session/runner/llm.ts`
  - `runTurnAttempt` 在请求前 materialize tools，并负责 Step 结束；是 Tool scheduler 和 terminal reason 的接入点。
  - `runTurn` 已包裹 overflow compaction 重试；新 lifecycle 不能破坏这一恢复路径。
- `packages/core/src/tool/registry.ts`
  - `materialize` 生成一次调用使用的捕获视图。
  - `settleWith` 是最窄的兼容注入点。
- `packages/core/src/plugin.ts`
  - PluginV2 已拥有 child scope 和卸载等待语义，应复用而不是另建插件运行时。

### 13.2 DSH 参考实现对应的具体符号

- `packages/core/tools/src/index.ts`
  - `ToolRuntimeScheduler.prepare/dispatch/finalize` 给出三阶段调度合同。
  - `ToolGuard` 是单调拒绝，不允许某个插件强制覆盖其他拒绝。
  - `PreToolDecision`、`PostToolDecision`、`ToolExecutionResult` 分离策略、执行和终态。
  - `finalizeContent` 在调用开始时捕获，避免热更新改变进行中执行的归属。
- `packages/core/agent-loop/src/tool-calls.ts`
  - 并行安全调用进入有界 rolling pool；非并行调用形成 barrier；发布顺序保持模型顺序。
- `packages/core/session/src/types.ts`
  - `TurnEndReasonMap` 提供可扩展终止原因。
  - `request/header` 使真实模型请求可审计、可重建。
  - `tool/result` 将模型结果、错误身份和 UI metadata 分开。
- `packages/session/session-projection/src/index.ts`
  - `ProjectionDefinition` 约束纯 `init/apply/view` fold。
  - `stateVersion` 控制缓存失效。
  - `asOfSeq` 保证一次读取中的多个 projection 来自同一事件切面。
- `packages/core/tools/src/presentation.ts`
  - Tool call/result view 是能力协商后的展示意图，客户端不支持时回退到原始文本。

### 13.3 第一份实现 PR 的边界

第一份 PR 只做 **Pipeline Contract + 兼容适配器**：

1. 在 OpenCode `packages/core/src/tool/` 内新增 pipeline 类型和默认实现。
2. `ToolRegistry.settleWith` 通过 `prepare -> dispatch -> finalize`，默认阶段全部保持旧行为。
3. 增加单元测试，证明成功、工具失败、schema 失败、取消和 stale registration 的输出与改造前一致。
4. 不改 Session event schema，不改前端，不接审批，不启用并发。

完成这个零行为变化的切片后，再依次增加 Presentation Envelope、monotonic guards、bounded scheduler 和 durable Turn terminal reason。这样每一层都可独立回滚，也能准确定位兼容性回归。

## 14. 研究方法、证据边界与成熟度判断

### 14.1 固定研究快照

本报告基于以下本地源码快照，而不是项目宣传页：

| 项目 | 路径 | 分支 | Commit |
| --- | --- | --- | --- |
| OpenCode | `external/agent-reference/opencode` | `dev` | `4643e65` |
| DeepSeek Harness | `external/agent-reference/deepseek-harness` | `master` | `47f9438` |

两个目录都是浅克隆，当前各只有一个可见 commit。因此本报告不会用“提交历史长”“贡献者多”一类无法从当前快照验证的指标判断成熟度。本文所说的成熟度分成三种：

1. **产品面成熟度**：用户界面、Provider、API、权限、安装和真实使用路径的覆盖广度。
2. **语义成熟度**：生命周期、错误、取消、恢复、并发、投影等合同是否明确且有测试。
3. **云运行成熟度**：多进程 ownership、fencing、租户隔离、远程执行和崩溃恢复是否闭环。

基于静态规模统计，OpenCode 当前约有 36 个 `package.json`、3227 个 TS/TSX 文件和 725 个测试文件；DSH 约有 226 个 `package.json`、2240 个 TS/TSX 文件和 763 个测试文件。这只能说明：OpenCode 用较大的产品域包组织代码，DSH 将能力拆成大量细粒度 contract 包，并在较小源码规模下维持了很高的测试密度。它**不能**证明 DSH 的 226 包拓扑更适合 VonishAgent。

### 14.2 证据等级

后续结论按以下等级理解：

| 等级 | 含义 | 示例 |
| --- | --- | --- |
| A | 源码与测试都直接证明 | DSH 的 tool scheduler 有 barrier、rolling pool 和顺序提交测试 |
| B | 源码直接证明，但缺少对应故障测试 | OpenCode 的 `FileMutation.writeIfUnchanged` 有目标锁和内容比较 |
| C | 文档明确声明，源码只验证了主要路径 | DSH 的 projection cache 冷恢复协议 |
| D | 本报告的工程推导 | 将 Agent Scope 映射到 Effect child Scope |

迁移时，A/B 级能力可以直接进入实现计划；C 级能力需要先补 contract test；D 级设计必须先做零行为兼容切片。

### 14.3 最关键的重新定性

OpenCode 不是“旧壳”，DSH 也不是“可直接替换的新内核”。更准确的关系是：

```text
OpenCode = product host + durable authority + provider/API ecosystem
DSH      = semantic donor + lifecycle contracts + extension discipline
Vonish   = policy/profile/artifact/research/cloud execution layer
```

因此“注入 DSH”应解释为：把 DSH 已证明的**不变量和合同**重写为 OpenCode 的 Effect/EventV2 语言，而不是复制 Cordis、JSONL、226 个包或第二套前端运行时。

## 15. 两条真实端到端调用链

### 15.1 OpenCode 当前链路

```mermaid
sequenceDiagram
  participant UI as "Client"
  participant API as "HttpApi"
  participant IN as "SessionInput"
  participant EV as "EventV2 + SQLite"
  participant RC as "RunCoordinator"
  participant RUN as "SessionRunner"
  participant CE as "ContextEpoch"
  participant LLM as "LLMClient"
  participant TR as "ToolRegistry"

  UI->>API: "submit prompt"
  API->>IN: "admit(idempotency key)"
  IN->>EV: "PromptAdmitted + projector transaction"
  API->>RC: "wake(session)"
  RC->>RUN: "single local drain"
  RUN->>IN: "promote steers / one queued prompt"
  IN->>EV: "Prompted"
  RUN->>CE: "initialize / prepare / reconcile"
  RUN->>TR: "materialize advertised tools"
  RUN->>LLM: "stream(request)"
  LLM-->>EV: "text/reasoning/tool events"
  RUN->>TR: "eager settle local tool calls"
  TR-->>EV: "tool success/failure"
  RUN->>RUN: "continue when tools or steers remain"
  RUN-->>EV: "Step.Ended or Step.Failed"
```

强项位于链路两端：输入先持久化，事件与投影原子提交。薄弱点位于中间：运行 ownership 是进程内的，Turn 不是 durable domain，工具并发缺少 barrier/预算，Provider 请求不能完整重建。

### 15.2 DSH 当前链路

```mermaid
sequenceDiagram
  participant C as "Caller"
  participant A as "Agent state machine"
  participant S as "Session log"
  participant I as "Inbox"
  participant L as "LLM adapter"
  participant P as "Tool pipeline"
  participant X as "Projection/Persistence"

  C->>A: "turn() / wake()"
  A->>S: "turn/start"
  A->>I: "claim next-turn and next-step inputs"
  A->>S: "step/start + user messages"
  A->>A: "buildRequest + request/header"
  A->>L: "stream(prepared call)"
  L-->>S: "assistant/chunk"
  A->>S: "assistant/message(source seqs)"
  A->>P: "pre -> approval -> guard -> around -> body -> post"
  P-->>S: "tool/result in model order"
  A->>S: "step/end"
  A->>A: "turn stopping checks"
  A->>S: "turn/end exactly once"
  S-->>X: "async persistence + pure projections"
```

强项是中间语义非常完整：Turn/Step、请求头、工具流水线、取消和终态都具名。薄弱点位于链路两端：Inbox 和 Agent residency 主要是进程内语义，持久化通过监听器批量落盘，多节点 lease/fencing 仍未闭环。

### 15.3 合并后的正确链路

```text
OpenCode durable admission
  -> distributed run lease/fence
  -> DSH-style Turn state machine
  -> OpenCode Context Epoch
  -> request envelope + OpenCode provider stack
  -> DSH-style tool pipeline/scheduler
  -> OpenCode EventV2 atomic fact commit
  -> DSH-style pure projections/presentation
  -> OpenCode HttpApi/generated client
```

这条链路中，DSH 不拥有数据库、Provider 或 API；OpenCode 不再私自定义模糊的执行终态和工具失败语义。

## 16. Agent 状态机的形式化差异

### 16.1 OpenCode 当前隐式状态

OpenCode 的 `run-coordinator.ts` 保证同一 Session 的本地 drain 串行，不同 Session 可以并行。`runner/llm.ts` 通过循环、`needsContinuation`、工具 fiber 和异常分支隐式表达状态。它能工作，但系统无法仅通过 durable facts 回答：

- 当前 Session 是否仍有合法 owner？
- 前端断开后工作流是 busy、retrying、blocked 还是已经静默终止？
- 最后一个工具完成后为何没有下一次模型调用？
- 某个 Step.Failed 是否结束整个 Turn？
- 进程崩溃时哪个 Turn 需要补 `interrupted`？

`runner/llm.ts` 顶部 TODO 已明确承认 durable status、multi-node ownership、stale attachment fencing、bounded retry、重复工具调用保护、cancellation settlement 和 final cleanup 尚未完成。

### 16.2 DSH 显式状态

DSH 的 Agent 至少有 `idle | maintenance | running` 三相，并把 AbortController、当前 turn/step、wake latch 和 activity promise 放入同一状态机。关键性质是：

- `runMaintenance()` 只从 idle 进入 maintenance，并保留维护期间到达的 wake。
- `whenIdle()` 跟随被替换的 activity promise，避免等待旧任务后误判空闲。
- `turn()` 在 claim 输入前写入 `turn/start`，并在 `finally` 中 exactly-once 写 `turn/end`。
- 每个模型请求外层都有 `step/start` / `step/end`。
- 初始 claim 为空时可以不调用模型而完成 Turn。
- 请求异常可以通过 waterfall 分类重试；工具失败是结果，不默认抛成 Agent 崩溃。

DSH 仍不是分布式状态机：它没有数据库 lease，也承认 continuable subagent 在 cancellation convergence 期间存在 wake gap。因此目标状态机必须继续向云端扩展。

### 16.3 Vonish 目标状态

```text
idle
  -> acquiring_lease
  -> preparing_turn
  -> requesting_model
  -> settling_tools
  -> checkpointing
  -> completed

任意运行态可进入：
  waiting_interaction
  retry_backoff
  cancelling
  interrupted
  failed_terminal
```

状态分成两层：

- **durable status**：给刷新恢复、审计、后台继续和多节点接管使用。
- **live progress**：给流式文字、当前工具、速度和动画使用，不要求逐 token 持久化。

不允许 UI 根据“最后收到的 SSE 是什么”猜工作流是否结束。UI 必须读取 durable Turn terminal reason 或 runtime projection。

## 17. 运行时不变量清单

以下不变量应成为 OpenCode 注入工程的验收合同。没有这些测试，所谓“换内核”只是移动复杂度。

| ID | 不变量 | OpenCode 当前 | DSH 当前 | 目标处理 |
| --- | --- | --- | --- | --- |
| I01 | 用户输入在返回 accepted 前已持久化 | 强 | 弱于 OpenCode | 保留 OpenCode |
| I02 | 同一输入 ID 重试不产生第二条 prompt | 强 | 依赖调用方 | 保留 OpenCode |
| I03 | 同 Session 同时最多一个有效 runner owner | 仅进程内 | 仅 Agent 实例内 | 新增 DB lease + fence token |
| I04 | 不同 Session 可独立并行 | 有 | 有 | 保留并做压力测试 |
| I05 | 每个 durable Turn 恰有一个终态 | 缺 Turn | 强 | 移植 DSH 语义 |
| I06 | 每个开始的 Step 恰有一个终态 | 有事件，恢复不完整 | 强 | 增加 crash repair |
| I07 | Tool call 在副作用前持久化 | 有 | 有 | 保留 OpenCode authority |
| I08 | Tool failure 不等于 workflow failure | 部分路径可能升级 | 明确 | 移植 DSH normalization |
| I09 | 工具结果按模型 call 顺序进入历史 | eager 后汇合，需锁定 | 明确且有 scheduler | 移植 DSH |
| I10 | exclusive 工具与 parallel 工具形成 barrier | 缺 | 有 | 移植 DSH |
| I11 | 并行工具有全局和 key 级上限 | 缺 | rolling pool | 移植并扩展 concurrencyKey |
| I12 | 取消后所有已启动工具都被 drain | 不完整 | 有 | 移植 |
| I13 | 未启动工具在取消后得到可解释终态 | 不完整 | 合成结果 | 移植 |
| I14 | 热替换不能改变进行中调用 handler | captured materialization | captured finalize | 合并两边 |
| I15 | 任何 deny 不能被后续插件 allow 覆盖 | Permission 有聚合规则 | monotonic guard | 在 pipeline 固化 |
| I16 | approval 不可用时默认拒绝 | 当前交互链另行处理 | 明确 fail closed | 移植 |
| I17 | 模型实际看到的请求可重建 | 部分 | 强 | 新增 RequestPrepared |
| I18 | Secret 永不写入请求审计事件 | 依靠调用约束 | 依靠 adapter | 新增 redaction schema test |
| I19 | Context Source 更新只在安全边界生效 | 强 | prompt registry 较轻 | 保留 OpenCode |
| I20 | Compaction 不拆开 tool call/result 对 | 未显式保证 | surface selector 保证 | 移植 selector |
| I21 | Compaction 开始后一定可检测完成或孤儿 | Started/Ended 但信息较少 | compaction id/range 完整 | 增强 OpenCode 事件 |
| I22 | 投影来自同一 `asOfSeq` | DB projector 原子，但扩展读取分散 | 明确 snapshot watermark | 增加 registry snapshot |
| I23 | 投影 no-op 不制造 UI 重渲染 | 未形成合同 | reference-stable no-op | 移植 |
| I24 | 未知 Tool presentation 仍可通用展示 | 前端按工具名猜测较多 | 明确 fallback | 移植 |
| I25 | 文件 CAS 失败不会覆盖并发编辑 | `writeIfUnchanged` 有 | version token/compare-write | 保留并统一错误码 |
| I26 | Shell 非零退出是正常工具事实 | 工具相关路径不统一 | 明确 | 统一 ToolFailure 分类 |
| I27 | 进程树在超时/取消时被终止 | 平台路径需验 | subprocess 明确 | 借鉴实现并做 Windows 测试 |
| I28 | 子 Agent 释放 ownership 前先提交 settlement | 旧 task/job 语义不统一 | 明确 | 移植 ordering |
| I29 | 未支持的持久化 schema 必须拒绝启动 | 有 typed schema，但兼容策略需审 | 明确 fail closed | 增加 version gate |
| I30 | 前端刷新不改变运行、权限或工具结果 | 后端可运行但恢复状态不完整 | projection 模型更完整 | durable status + projection |

优先级不是平均分配。I01/I02/I07/I19/I25 是 OpenCode 已有资产，破坏任意一个都属于迁移失败；I03/I05/I08/I10/I12/I17/I20/I22/I30 是首批必须补齐的缺口。

## 18. 失败语义矩阵

当前 VonishAgent 历史问题大量来自“所有错误都被叫做 workflow error”。目标必须先区分事实类别，再决定是否重试和展示。

| 故障 | 是否写 Tool Result | 是否结束 Step | 是否结束 Turn | 默认重试 | UI |
| --- | --- | --- | --- | --- | --- |
| Tool 返回业务失败 | 是，`tool_error` | 否 | 否 | 由模型换策略 | 普通可展开失败卡片 |
| Tool schema 输入无效 | 是，`invalid_arguments` | 否 | 否 | 不自动重复同参数 | 工具失败，标出字段 |
| Tool handler 抛异常 | 是，`tool_internal` | 否 | 否 | 按幂等性和预算 | 聚合，不炸工作流 |
| Shell exit code 非零 | 是，`process_exit` | 否 | 否 | 模型判断 | 命令卡片失败态 |
| Tool timeout | 是，`timeout` | 否 | 否 | 最多受预算控制 | 显示超时，可继续 |
| 用户拒绝审批 | 是，`denied` | 否 | 可能 blocked | 否 | 交互决定记录 |
| 用户取消 Turn | 对已发 call 收口 | 是，aborted | 是，aborted | 否 | 已停止 |
| Provider 429/5xx | 否 | 暂不终结或写 retry fact | 否 | bounded backoff | 紧凑重试状态 |
| Provider context overflow | 否 | 当前尝试终止 | 否 | compaction 后一次 | 压缩状态 |
| Provider 无效请求 | 否 | 是，failed | 是，error | 否 | 会话内错误行 + 诊断 |
| 事件持久化失败 | 不可声称成功 | 是 | 是/待恢复 | 基础设施策略 | 高优先级故障 |
| Runner 进程崩溃 | 已提交事实保留 | 未闭合 | repair 为 interrupted | lease 接管 | 恢复提示，不伪造完成 |
| 前端断开 | 无影响 | 无影响 | 无影响 | 重连 | 后台继续 |
| Projection 插件崩溃 | 不影响 canonical log | 无影响 | 无影响 | 禁用投影 | 通用 fallback |

### 18.1 重试预算必须是运行时能力

至少需要四层预算：

```text
providerAttemptBudget
toolNameFailureBudget
toolSignatureRepeatBudget
domainOrResourceFailureBudget
```

预算归零后的行为不是抛出一个模糊 500，而是向模型注入结构化事实：该能力暂时不可用、失败摘要、已经尝试过的签名、可选降级路线。这样可阻止 Research 场景中同一抓取错误连续制造几十张红卡。

## 19. 模块级判决：保留、适配、替换、拒绝

| 模块 | 判决 | 原因 | 目标宿主 |
| --- | --- | --- | --- |
| OpenCode EventV2 + SQLite transaction | 保留 | 当前最强 durable authority，事件与 projector 原子 | OpenCode Core |
| OpenCode SessionInput | 保留 | durable admission、幂等和 promotion 优于 DSH live inbox | OpenCode Core |
| OpenCode Context Epoch | 保留 | 动态上下文、baseline 和 safe boundary 更完整 | OpenCode Core |
| OpenCode LLM provider/protocol stack | 保留 | Provider 广度显著高于 DSH | `packages/llm` |
| OpenCode HttpApi/generated SDK | 保留 | 产品 API、分页、类型和 transport 完整 | API layer |
| OpenCode Tool captured materialization | 保留 | 热替换时调用身份稳定 | ToolRegistry |
| OpenCode Permission rule language | 保留 | wildcard、resource 聚合、saved policy 已产品化 | Policy layer |
| OpenCode FileMutation CAS | 保留并增强 | 已有目标锁、内容比较和 stale error | FS provider |
| DSH Turn state machine | 适配 | 生命周期和 exactly-once 终态优秀，但需 EventV2 化 | SessionRunner |
| DSH request/header | 适配 | 可重建性优秀，但不能含 Secret，需适配 OpenCode provider | Request audit |
| DSH Tool pipeline | 适配并替换 settle 内部 | pre/approval/guard/around/post/finalize 完整 | Tool execution |
| DSH scheduler | 适配 | barrier、rolling pool、顺序提交直接解决现有缺口 | Tool execution |
| DSH ProjectionDefinition | 适配 | pure fold、version、asOfSeq、热卸载适合插件状态 | Projection layer |
| DSH presentation intent | 适配 | 将模型内容、内部错误和 UI 视图分开 | Tool result/UI |
| DSH compaction transaction | 适配 | compaction id、surface range、pair preservation 更完整 | Context layer |
| DSH scoped overlay | 用 Effect 重写 | 需要语义，不需要 Cordis runtime | PluginV2 scopes |
| DSH FS/Shell/Subprocess contracts | 分阶段适配 | 远程 workspace 和 Windows 取消需要这些 seam | Execution providers |
| DSH subagent settlement ordering | 适配 | child-first dispose、先落 settlement 再释放 ownership | Background jobs |
| DSH Goals | 延后适配 | CAS revision 和 durable snapshots 有价值，但非首批 runner 前提 | Capability plugin |
| DSH Workflow | 拒绝当前实现 | 无 journaling/resume，不适合作为云端长期工作流内核 | 暂不迁移 |
| DSH JSONL persistence | 拒绝替换 | 会让 OpenCode 现有事务和查询能力回退 | 不进入目标架构 |
| DSH Cordis runtime | 拒绝 | 与 Effect 重复 Scope/DI/event/fiber/error | 不进入目标架构 |
| DSH 226 包拓扑 | 拒绝照搬 | package 粒度不是运行时能力，会放大构建与发布成本 | 保持 OpenCode 域包 |
| DSH API Gateway 替换 HttpApi | 拒绝 | unary Remote 不覆盖现有流式/分页/投影产品面 | 仅借鉴 lookup/dedupe |
| DSH 前端整体替换 OpenCode UI | 拒绝首批实施 | 风险过大；应先用 adapter 引入节点/投影 | 渐进迁移 |

## 20. 目标核心合同

### 20.1 Durable Turn

```ts
type TurnEndReason =
  | "completed"
  | "aborted"
  | "blocked"
  | "max_tokens"
  | "provider_error"
  | "runtime_error"
  | "interrupted"

interface TurnStarted {
  turnId: string
  sessionId: string
  admittedThroughSeq: number
  leaseFence: number
  agentProfile: string
  startedAt: string
}

interface TurnEnded {
  turnId: string
  reason: TurnEndReason
  finalStepId?: string
  outputMessageId?: string
  endedAt: string
}
```

`turnId` 不能由 UI 猜测，也不能等同于 assistant message ID。`leaseFence` 用来拒绝旧 owner 在接管后继续提交事件。`TurnEnded` 的幂等 key 应为 `(sessionId, turnId)`，重复完成只能返回已有事实，不能生成第二个终态。

### 20.2 Prepared Request Record

```ts
interface PreparedRequestRecord {
  requestId: string
  turnId: string
  stepId: string
  provider: string
  model: string
  variant?: string
  contextEpoch: string
  historyFromSeq: number
  historyThroughSeq: number
  systemContextHash: string
  toolCatalogHash: string
  toolRegistrationGeneration: number
  generation: {
    maxOutputTokens?: number
    temperature?: number
    reasoning?: string
  }
  redactions: string[]
}
```

事件保存 hash、边界和非敏感 generation config；调试 profile 可以把 canonical request 存入受租户隔离的 blob store，并以 handle 引用。API key、Authorization header、临时 token 和 signed URL 永不进入事件。

### 20.3 Tool Execution Result

```ts
type ToolExecutionResult = {
  callId: string
  toolName: string
  status: "success" | "failure" | "denied" | "cancelled"
  modelContent: unknown
  error?: { code: string; message: string; retryable: boolean }
  artifactHandles?: string[]
  deferredContexts?: unknown[]
  concludesTurn?: boolean
  presentation?: ToolPresentation
  metrics: { startedAt: string; endedAt: string; attempts: number }
}
```

这里最重要的是分离：

- `modelContent`：进入下一次模型请求的内容。
- `error`：稳定、可聚合、可预算的机器错误身份。
- `artifactHandles`：大结果和交付物引用。
- `presentation`：前端展示意图，绝不能反向决定模型上下文。
- `metrics`：审计和性能，不塞进模型正文。

### 20.4 Projection Definition

```ts
interface ProjectionDefinition<State, View> {
  key: string
  stateVersion: number
  init(): State
  apply(previous: State, event: DurableEvent): State
  view(state: State): View
}
```

约束：`apply` 必须纯、同步、确定；语义 no-op 必须返回原引用；`view` 必须过 schema；一批读取返回统一 `asOfSeq`。外部 IO、模型调用、文件读取和当前时间都禁止出现在 fold 内。

### 20.5 Runtime Scope

```text
ApplicationScope
  LocationScope(workspace/runtime provider)
    AgentScope(profile/tool/prompt/policy overlays)
      TurnScope(lease/request budgets/cancellation)
        InvocationScope(call/approval/timeout/progress)
```

每层只覆盖白名单 capability。Identity、tenant root、EventStore、SecretStore、lease fencing 和 schema validation 不允许被 Agent/Profile 插件替换。

## 21. EventV2 上的事件迁移设计

### 21.1 为什么保留 EventV2，而不是迁移 DSH persistence

OpenCode `EventV2.publish` 在 SQLite immediate transaction 中完成：

1. 校验 aggregate sequence ownership。
2. 写 canonical event。
3. 执行类型化 projectors。
4. 提交本地 aggregate sequence。

事件与核心投影具有同一事务边界。DSH persistence 的长处是 batch、flush-to-quiescence、SessionHeader 和 open-turn repair，但 canonical session append 先进入内存，再由监听器异步复制到持久层。对于桌面单机这很灵活，对于“前端关闭、后端继续、未来十人云部署”的 VonishAgent，OpenCode 的 durable authority 更合适。

正确做法是把 DSH 的**恢复协议**搬到 EventV2，而不是把 EventV2 换成 JSONL。

### 21.2 新事件最小集合

```text
session.next.turn.started
session.next.turn.ended
session.next.runtime.status.changed
session.next.provider.request.prepared
session.next.provider.retry.scheduled
session.next.tool.result.normalized
session.next.compaction.planned
session.next.compaction.committed
session.next.runtime.lease.acquired
session.next.runtime.lease.released
```

现有 `Step.Started/Ended/Failed`、`Tool.Called/Success/Failed` 先不删除。首阶段新事件作为补充事实；等读模型完全迁移后，再决定是否将 `Tool.Success/Failed` 统一成 normalized result。

### 21.3 事件的职责边界

| 事件 | Durable | 是否模型可见 | 是否 UI 可见 | 作用 |
| --- | --- | --- | --- | --- |
| `turn.started` | 是 | 否 | 投影后可见 | 业务回合边界、owner fence |
| `runtime.status.changed` | 是 | 否 | 是 | 刷新恢复当前状态 |
| `provider.request.prepared` | 是 | 否 | 调试态 | 请求可重建和审计 |
| token/text delta | 默认否 | 流式中可见 | 是 | 实时体验 |
| `Text.Ended` | 是 | 是 | 是 | 完整文本 replay boundary |
| `tool.result.normalized` | 是 | 是 | 是 | 统一工具终态 |
| `turn.ended` | 是 | 否 | 投影后可见 | exactly-once 终止 |

“模型可见”不表示事件原样进入 prompt，而表示它对 canonical model surface 有确定映射。运行状态、指标、Secret redaction 和 presentation metadata 不进入模型 surface。

### 21.4 双写和双读顺序

迁移不能一次替换所有客户端：

1. **Schema only**：发布类型和迁移，不产生新事件。
2. **Shadow write**：runner 在旧事件之外写 `turn.*` 和 `request.prepared`。
3. **Shadow projection**：新 projector 生成 `runtime.status.v2`，与旧 busy/step 推导对照。
4. **Read preference**：新客户端优先读 v2 projection，缺失则回退旧消息推导。
5. **Cutover**：服务端状态判断只依赖 v2；旧 projection 保持一个版本周期。
6. **Cleanup**：确认旧客户端窗口结束后删除冗余推导，不删除历史 canonical events。

每一步都有独立 feature flag。禁止同一业务事实由旧、新两个入口分别写数据库状态，否则会形成双主。

### 21.5 崩溃修复算法

启动或接管 Session 时：

```text
1. acquire lease and new fence
2. read last durable turn boundary
3. if no open turn: resume admitted inbox normally
4. if open turn belongs to stale fence:
   a. close every durable called-but-unsettled tool as interrupted/unknown-outcome
   b. close open step as interrupted
   c. append turn/ended(reason=interrupted)
   d. project runtime idle/interrupted
5. never delete already valid assistant/tool facts
6. decide whether a new turn may continue from durable inbox
```

`unknown-outcome` 不能伪装成 `failed`：写文件或调用第三方 API 可能已经成功，只是结果尚未提交。只有具有 idempotency key 且 Provider 确认可重放的工具才允许自动重试。

### 21.6 Lease 与 fencing

建议 lease 表至少包含：

```text
session_id
owner_id
fence
lease_until
heartbeat_at
runtime_generation
```

所有 runner 写事件必须携带当前 fence，并在事务内验证。旧节点即使网络恢复，也不能用过期 fence 继续写。单纯的 `owner_id` 或内存 coordinator 都不足以防止 split brain。

## 22. Tool Pipeline 的真正注入方式

### 22.1 不直接复制 DSH 的 1900 行 Registry

OpenCode 已有两个值得保留的性质：

- Effect Schema 是工具输入、输出和错误合同。
- materialize 时捕获 registration identity，热替换不会劫持进行中 call。

因此第一步不是重写 Registry，而是在 `settleWith` 周围建立零行为 pipeline：

```text
materialized definition
  -> prepare(execution)
  -> authorize(pre + approval + guards)
  -> dispatch(around wrappers + body)
  -> finalize(post + definition finalize)
  -> normalize/freeze/validate
  -> persist
```

### 22.2 每个阶段的异常规则

| 阶段 | 可做什么 | 抛异常后的标准化 |
| --- | --- | --- |
| prepare | 捕获注册身份、解析 execution mode、创建 metrics | `runtime_prepare_error`，不执行 body |
| pre | allow/deny/ask，追加审计上下文 | `policy_error` 默认拒绝 |
| approval | 与用户交互、记录 asked/decided | unavailable/cancelled 都 fail closed |
| guard | 只 deny/abstain，检查最新策略 | deny 胜出，不允许 allow 覆盖 |
| around | timeout、retry、tracing、sandbox、rate limit | 不吞 Abort/Cancellation |
| body | 工具实际副作用 | thrown -> `tool_internal` |
| post | redact、replace、block、DLP | policy throw -> block 原始结果 |
| finalize | 定义所有者补内容、artifact/presentation | captured owner 执行 |
| normalize | lossless JSON、size、handle、freeze | 失败则内部错误，不写坏事件 |

`post` 必须看到包括 thrown error 在内的结果，否则 DLP、Secret redaction 和审计插件会在最需要运行时被绕过。

### 22.3 Approval 与 Permission 的组合

OpenCode 当前 Permission 语言更成熟，应继续决定 wildcard/resource policy。DSH 贡献的是执行位置：

```text
advertise filter
  -> pre policy
  -> optional user approval
  -> monotonic latest-state guard
  -> body
  -> post policy
```

原因：模型看到工具不等于获准执行；用户批准后，组织策略或工作区状态可能已经变化。因此 body 前必须再跑不可逆的 deny guard。审批只能解除“需要用户确认”，不能解除 tenant root deny。

### 22.4 调度算法

目标不是把所有 call 丢进 `Promise.all`。模型顺序为：

```text
read A, read B, write C, read D, shell E
```

如果 `read` 可并行、`write/shell` 是 barrier，则批次为：

```text
[read A || read B] -> [write C] -> [read D] -> [shell E]
```

执行完成顺序可以是 B、A，但持久化的 tool result 顺序仍是 A、B。这样下一次模型请求和 replay 不因机器调度不同而变化。

调度器还需要：

- `maxParallel` 全局上限。
- `concurrencyKey`，例如同一个 browser session、同一文件或同一 git repo 串行。
- start 前重新分类，防止等待期间策略/资源状态变化。
- cancellation 时停止启动新 call，drain 已启动 call。
- 对未启动 call 产生 `cancelled_before_start` 终态。
- 只有所有结果 durable settle 后才允许下一 Step。

### 22.5 Tool Result Store 2.0

OpenCode 当前 2000 行/50KB head-tail preview 很实用，但对搜索、日志、diff、PPT 构建和网页正文不够语义化。目标存储分三层：

```text
Inline model surface
  - bounded key excerpts
  - head/tail
  - error identity
  - artifact/result handles

Full result blob
  - tenant/session/tool ownership
  - content type + hash + size
  - expiry/retention policy

Presentation view
  - title/summary/status/actions/resources
  - no secrets, no model-only content
```

截断算法应优先保留：

1. structured error/code/exit status；
2. 搜索结果标题、URL、摘要和关键证据；
3. diff 文件名、hunk header、失败 hunk；
4. 日志中的 error/warn/traceback 周边；
5. 首尾窗口；
6. 可展开 handle。

不能只按字符数切中间，因为 JSON、traceback 和 patch 的关键段落通常不在首尾。

## 23. Provider、Reasoning 与请求可重建

### 23.1 只移植 DSH 的调用纪律

OpenCode `packages/llm` 已覆盖 Anthropic、OpenAI Chat/Responses、Gemini、Bedrock 及多种 Provider；DSH 主要是 DeepSeek direct 和 `pi-ai` adapter。替换 Provider 栈会明显回退。

应移植的 DSH 能力是：

- adapter 注册在请求开始时捕获。
- exact model resolution 和 context window 被记录。
- default reasoning/max output 解析结果被记录。
- retry policy 属于 prepared call，而不是动态全局配置。
- terminal failure 归一化为稳定错误类型。
- request/header 区分 initial、resume 和 config change。

### 23.2 DeepSeek thinking tool-call 回放

DSH 的 direct adapter 对 `reasoning_content` 做了专门约束：它只在需要按 DeepSeek 官方协议回放的 assistant tool-call turn 传回，并对 Pro thinking 的 tool-call roundtrip、`high/max/off` 做了测试。

OpenCode 新 OpenAI-compatible protocol 已经识别和回放 canonical reasoning，但当前快照中没有看到与 DSH 同等完整的 DeepSeek 专项矩阵。因此迁移对象应是**conformance tests**，不是 DSH adapter：

```text
DeepSeek Pro + thinking=max + tool call + tool result + continuation
DeepSeek Flash + thinking on/off
assistant tool-call missing reasoning_content
multiple tool calls with one reasoning segment
compaction across reasoning/tool boundary
retry after provider 400 without corrupting history
```

这能直接防止此前 VonishAgent 出现的 `thinking is enabled but reasoning_content is missing` 400。

### 23.3 请求审计的隐私边界

Prepared Request 允许记录：model、variant、generation、工具 schema hash、system/context hash、message seq ranges、协议类型和 adapter generation。

禁止记录：API key、Authorization、Cookie、signed URL、原始 SecretStore 值、用户未授权的本地文件内容。需要完整复现时，内容进入加密且租户隔离的 debug blob，并有短 retention 和审计访问。

## 24. Context Epoch、Compaction 与模型表面

### 24.1 不能用 DSH prompt registry 替换 Context Epoch

OpenCode 的 Context Epoch 具备 baseline、update/removal renderer、stale-while-revalidate、safe provider boundary 和 compaction 后新 baseline。DSH 的 prompt registry 更适合静态插件段落。目标是：

- Context Epoch 决定动态事实何时进入模型。
- Agent/Profile scope 决定有哪些静态 prompt contribution。
- RequestPrepared 记录两者最终渲染后的 hash 和来源清单。

### 24.2 Compaction 事务

OpenCode 当前 compaction 已有 token estimate、20k buffer、8k retained history、Started/Ended 和 overflow 重试，但缺少足够的事务身份和 pair-aware surface。

目标事件：

```text
compaction/planned {
  compactionId,
  reason,
  surfaceFromSeq,
  surfaceThroughSeq,
  protectedPairs,
  estimatedTokens,
  modelConfig
}

compaction/committed {
  compactionId,
  summaryMessageId,
  summaryHash,
  shadowedSeqs,
  actualTokens
}
```

如果只有 planned 没有 committed，恢复时可以明确重试或废弃，而不是猜测 summary 是否生效。

### 24.3 Model surface selector

压缩前先构造合法 surface：

- assistant tool call 与对应 tool result 不可拆。
- reasoning 和由它发出的 tool calls 保持协议所需邻接。
- request/header、runtime status、presentation 不进入模型 surface。
- 当前未完成 Turn 的 call/result 不被旧 summary 覆盖。
- 最近关键 tool result 先做语义 pruning，再决定是否送 summary model。
- 用户显式要求展开 result 时，通过 handle 展开有限轮次，并记录 expansion policy，而不是永久污染全历史。

这比简单“保留最近 N 条消息”更适合 Agent。

## 25. Projection 与前端迁移

### 25.1 OpenCode 当前前端的问题不是样式，而是读模型

OpenCode app 当前从 Message/Part 数组在客户端构造 timeline rows，`TimelineRowMap` 是中央 closed union。新增 Research Run、Browser Session、Artifact Build、Approval、后台任务或 workflow interval 都容易在多个组件重复扫描和归组。

DSH 的优势是：Host 先构造 projection 和稳定 Conversation Node，客户端只消费结果；未知节点可 fallback，插件可注册自己的 node definition 和 tool presenter。

### 25.2 渐进适配，不重写 UI

第一阶段增加一个 `PresentationEnvelope -> legacy TimelineRow` adapter：

```text
durable events
  -> runtime/tool/artifact projections
  -> conversation node assembler
  -> adapter
  -> existing OpenCode timeline components
```

这样先获得稳定节点身份、刷新恢复和插件展示，不改变现有视觉组件。第二阶段再让新页面直接消费 registry-backed nodes。

### 25.3 必须由 projection 提供的状态

- `runtime.status`：idle/running/waiting/retrying/interrupted/failed。
- `turn.summary`：处理时长、工具数、token、终态。
- `tool.groups`：同一处理回合的工具聚合和失败统计。
- `interaction.pending`：ask/approval 接管 composer。
- `artifact.index`：交付物、预览位置和版本。
- `browser.sessions`：活动页面、控制权和 stop action。
- `research.run`：搜索、抓取、证据和失败预算。
- `todo.current`：当前任务列表。

前端不再从最后一条消息、最后一个卡片或 SSE 是否关闭推断这些状态。

### 25.4 热卸载和 fallback

Projection/Presentation 插件卸载时：

- canonical events 不删除。
- 对应 projection key 从能力列表消失。
- 客户端已知 view 失效，回退 generic event/tool card。
- 重新安装相同 `stateVersion` 可以从 cache/tail replay 恢复。
- 新 `stateVersion` 强制重算，不能读旧状态。

## 26. 文件、命令、Sandbox 与远程 Workspace

### 26.1 文件能力

OpenCode 已有 `FileMutation.writeIfUnchanged`：在 per-target lock 内读取当前 bytes，与 expected 比较，不一致返回 `StaleContentError`，一致才写。这是必须保留的 CAS 行为。

DSH 值得移植的是 provider-neutral 文件身份：

```text
targetKey      stable identity
displayPath    user-facing
processPath    subprocess-facing
fileUrl        editor/browser-facing
versionToken   compare-and-write
```

这使 local、sandbox、remote workspace 和云容器可以共用工具合同，而不是让工具依赖 Windows 绝对路径。

### 26.2 命令能力

DSH 把 shell 语义定义得更准确：非零 exit、timeout 和 abort 是命令执行事实，不是基础设施异常；只有启动失败、transport 断裂、protocol corruption 才 reject service call。

目标命令结果应包括：

```text
argv/shellKind/cwd
exitCode/signal
timedOut/cancelled
stdoutHandle/stderrHandle
boundedPreview
duration
```

PowerShell 与 CMD 是 shell provider，不应复制成完全不同的工作流错误路径。Windows 取消必须验证整个 process tree 被终止，而不仅是父 PID。

### 26.3 Sandbox 的真实边界

DSH sandbox 的 fail-closed 和 same-world 检查值得借鉴，但当前实现主要覆盖文件 policy 和拒绝诊断，不能把它宣传为完整安全隔离。云端还需要：

- 容器/VM 级进程和 syscall 隔离。
- 网络 egress policy。
- Secret broker，按工具和域名发短期凭证。
- CPU、内存、磁盘、进程数和执行时间配额。
- tenant-scoped volume 和 artifact store。
- runtime lease 与 workspace identity 绑定。

## 27. Jobs、Goals、Workflow 与 Subagent

### 27.1 OpenCode 已经有后台任务，不应重复建设

OpenCode legacy task/background job 已具备 parent session、depth、background mode、resume task id、Effect scope、Deferred、取消和 promotion。DSH 也有 owner-scoped jobs 和 subagents，但主要仍是 process-local residency。

因此注入重点是合同，而非再建一套 Task 工具：

- durable child descriptor。
- 明确 parent/child/delegationDepth。
- first-wins settlement。
- child-first disposal。
- settlement 先持久化，再释放 ownership。
- 结构化 child output，而不是拼接聊天文字。
- projection-backed child list。

### 27.2 Goals 值得后置引入

DSH Goal 的 revision CAS、whole-snapshot change、严格 replay 和 explicit phase 很适合长任务。它应作为独立 capability plugin 建在 Turn/Projection 稳定之后。否则 Goal 会再次成为一个与真实 runner 状态不同步的第二状态机。

### 27.3 当前不采用 DSH Workflow

DSH Workflow 具有 result-never-reject、holder ownership、bounded cancellation 和 observe-only event 等优点，但当前没有 journaling/resume，也没有完整 token budget。它适合进程内组合，不适合作为 Vonish 云端“前端关闭仍继续”的工作流权威。

可以复用其 result algebra 和 cancellation tests，不迁移 runtime。

## 28. Chat、Work、Code 的正确实现位置

三种模式不应复制三套 Agent Loop，也不应运行时修改全局 system prompt。它们应是 typed Agent Profile：

| 维度 | Chat | Work | Code |
| --- | --- | --- | --- |
| 默认交互 | 对话优先 | 交付物优先 | 仓库任务优先 |
| Workspace | 可无 | 可选或项目化 | 必须明确 |
| Tool overlays | 搜索、浏览、轻量文件 | Research、DOCX/PPTX/XLSX、Artifact | Shell、FS、Git、LSP、Browser、测试 |
| Prompt contributions | 解释、澄清、简洁答复 | 规划、材料、审校、交付 | 读仓、修改、验证、风险报告 |
| Permission baseline | 最小 | Workspace + artifacts | Workspace + execution |
| Projection | conversation | artifact/research/todo | diff/test/runtime/todo |

Profile 只能缩小或添加被 root policy 允许的 capability，不能绕过 tenant policy。Session 创建时记录 profile ID/version；已有 Turn 中不能静默换 profile，切换需在下一安全边界产生 durable configuration-change fact。

## 29. 云端与多租户补充

OpenCode 和 DSH 当前都不能单独解决 Vonish 的云部署。至少需要：

1. `tenant_id` 成为 Session、Workspace、Event、Blob、Artifact、Lease、Credential 的联合边界。
2. 所有读取都由服务端注入 tenant scope，绝不接受客户端自由传 tenant id 作为授权依据。
3. Tool Result/Artifact handle 是 opaque ID，解析时再次校验 tenant/session ownership。
4. 每个运行中的 Turn 持有 lease/fence；节点重启可接管，旧节点不可写。
5. Workspace runtime 有独立 OS 身份或容器，不共享用户 home、temp、browser profile。
6. Secret 由 broker 按调用发放，工具结果和日志统一 redaction。
7. Provider、Tool、Browser、Research 都有租户/用户/会话三级 quota。
8. Projection cache 可删除重建，canonical event/blob 不依赖 cache 才能恢复。
9. 审计记录谁批准了哪次高风险调用，以及当时 policy generation。
10. 管理员不能通过普通 UI 读取其他租户模型上下文和文件内容。

这些是 Vonish 自己必须补的层，不能因为使用 OpenCode 或 DSH 就认为自然获得。

## 30. 可回滚的 12 个实现 PR

### PR-01：Tool Pipeline Contract，零行为变化

- 新增 prepare/authorize/dispatch/finalize 接口和 default pass-through。
- `ToolRegistry.settleWith` 经过 pipeline，但输出与旧实现逐字节一致。
- 覆盖成功、schema error、throw、abort、stale registration。
- 回滚：关闭 feature flag，直接走旧 settle。

### PR-02：Normalized Tool Result 与错误分类

- 引入 stable code、retryable、modelContent、presentation、artifact handles。
- adapter 将 normalized result 写回旧 `Tool.Success/Failed`。
- 正常工具失败不再抛到 workflow error。
- 回滚：仅禁用 normalized writer，旧事件仍完整。

### PR-03：Approval 与 Monotonic Guard

- 保留 OpenCode Permission rule language。
- 增加 pre/approval/latest guard/post audit。
- 交互不可用 fail closed。
- 回滚：guard provider 退回 only-current-permission。

### PR-04：Bounded Tool Scheduler

- `parallel/barrier/serial` 和 concurrency key。
- bounded rolling pool、模型顺序提交、取消 drain。
- 初始只把纯 read 工具标为 parallel，其余默认 barrier。
- 回滚：`maxParallel=1` 等价串行。

### PR-05：Durable Turn Events

- 新增 Turn.Started/Ended 和 terminal reason。
- runner `finally` exactly-once close。
- shadow projection，不切 UI。
- 回滚：停止写新事件；旧 Step 读模型仍在。

### PR-06：Prepared Request Record

- 记录 Provider/model/config、Context Epoch、history boundary 和 hashes。
- Secret redaction contract tests。
- 移植 DeepSeek thinking tool-call conformance suite。
- 回滚：停止审计写入，不影响请求本身。

### PR-07：Crash Repair 与 Durable Runtime Status

- 检测 open Turn/Step/tool calls。
- stale owner 补 interrupted/unknown-outcome。
- runtime projection 取代 UI 末事件猜测。
- 回滚：保留修复代码只读报告，不自动 append。

### PR-08：Projection Registry

- pure fold、schema、stateVersion、asOfSeq、cache/tail replay。
- 首个 `runtime.status` 与 legacy 推导对照。
- mismatch 只报警，不切主读。
- 回滚：客户端继续 legacy projection。

### PR-09：Presentation Envelope 与 Conversation Node Adapter

- generic fallback。
- terminal/diff/search/read/browser/artifact 首批 presenter。
- 适配现有 timeline，不重写视觉组件。
- 回滚：隐藏 envelope，显示旧 tool card。

### PR-10：Compaction Transaction 与 Semantic Result Pruner

- planned/committed、pair-aware surface、orphan repair。
- Tool Result key excerpts + handle。
- shadow 计算 token/surface，先不切生产摘要。
- 回滚：继续旧 compaction。

### PR-11：Agent/Turn/Invocation Effect Scopes

- Location 下增加 scope-owned overlays。
- Profile 贡献 Tool/Prompt/Policy/Projection/Presentation。
- Chat/Work/Code 迁到 typed profiles。
- 回滚：默认 profile 映射当前全局配置。

### PR-12：Lease/Fencing 与 Remote Execution Seams

- DB lease、fence validation、heartbeat、stale takeover。
- FS/Shell/Subprocess provider interface。
- 首个 provider 仍是 local，云容器作为第二实现。
- 回滚：单节点部署使用固定 local owner，但 schema 保留。

### 30.1 为什么这个顺序不可颠倒

- 没有 normalized result，scheduler 无法可靠收口失败。
- 没有 Turn terminal，crash repair 不知道修复哪个业务边界。
- 没有 durable status/projection，前端仍会猜测并制造“静默断开”。
- 没有 projection/presentation，Agent Profile 会继续把业务状态耦合进 UI。
- 没有前 11 项，直接上 multi-node lease 只会把不确定性分布到更多机器。

## 31. 验证矩阵与故障注入

### 31.1 Contract tests

- 同 input id 并发提交 100 次，只产生一条 admitted fact。
- 同 Session 100 次 wake 只启动一个 owner，不丢最后一次 wake。
- `turn.started` 后任意 throw/abort 都恰有一个 `turn.ended`。
- Tool pre/post/finalize 任一阶段 throw 都得到合法 normalized result。
- guard A deny、guard B allow 时最终仍 deny。
- approval 后 policy generation 变化为 deny 时 body 不执行。
- parallel tool 随机完成，持久结果顺序始终等于模型 call 顺序。
- cancellation 后无悬挂 fiber/process；未启动 call 有终态。
- registration 热替换时旧 call 使用旧 captured handler，新 call 使用新 handler。
- projection 从空重放、checkpoint+tail 重放结果完全相同。

### 31.2 Crash points

对每个点强制 kill 进程：

```text
after PromptAdmitted
after TurnStarted
after RequestPrepared before provider dispatch
after provider accepted before first chunk
after ToolCalled before side effect
after side effect before ToolResult
after StepEnded before TurnEnded
after CompactionPlanned before summary
after summary before CompactionCommitted
```

每次重启检查：无输入丢失、无双 owner 写入、无重复非幂等副作用、无孤立 busy 状态、已有有效事件不被截断。

### 31.3 Provider conformance

- OpenAI Chat、Responses、Anthropic、Gemini 各一套 text/tool/retry/cancel。
- DeepSeek Pro thinking `max` 的 reasoning passback 专项。
- Provider 400/401/429/500、连接断开、半流终止、context overflow。
- retry 不重复提交已经成功的 local tool result。

### 31.4 Windows execution

- PowerShell/CMD 非零退出、UTF-8/GBK 输出、长 stdout/stderr。
- timeout 后 child process tree 全部消失。
- 文件 BOM 保留、CAS stale、只读文件、长路径、DACL、符号链接/联接点。
- browser runtime headless，不弹出外部 Chrome 窗口，取消后 profile/process 清理。

### 31.5 性能门槛

- Pipeline pass-through 对单工具调用的额外 P95 小于 2ms，不含工具正文。
- 10k/100k event replay 有基线；projection checkpoint 后恢复不扫描全历史。
- 流式 delta 不逐 token 写 SQLite；coalesce 写放大有上限。
- 大 Tool Result 不进入 Session row；inline model surface 有硬上限。
- 10 个用户并发、每人多 Session 时，Session 间无 head-of-line blocking。

## 32. 最终深度结论

### 32.1 哪些 DSH 设计真正高于 OpenCode

不是 Cordis，也不是包数量。真正更强的是：

1. Turn/Step 的显式业务语义和 exactly-once 终态。
2. request/header 让真实模型请求可解释、可重建。
3. Tool pipeline 将策略、审批、guard、执行、后处理和展示分层。
4. bounded scheduler 同时满足并行效率、barrier 安全和确定性顺序。
5. Tool result 把模型内容、内部错误、UI metadata 和后续上下文分开。
6. ProjectionDefinition 的 pure fold、stateVersion 和统一 `asOfSeq`。
7. Conversation Node/Presenter 让业务能力扩展而不修改中央消息 union。
8. Compaction 对 model surface、call/result pairing 和事务身份的严谨性。
9. Subagent 的 ownership/settlement/disposal 顺序。
10. Capability seam 的 Definition/Provider/Consumer 审查纪律。

### 32.2 哪些 OpenCode 设计不能被替换

1. durable input admission 与 promotion。
2. EventV2 事件、sequence 和 projector 的原子事务。
3. Context Epoch。
4. Provider/protocol/catalog/integration 生态。
5. HttpApi 和 generated clients。
6. captured tool materialization identity。
7. Permission policy language 与 saved policy。
8. FileMutation CAS。
9. 当前产品 UI、安装和真实用户路径。

### 32.3 最终架构句子

目标不是“OpenCode 加几个 DSH 工具”，也不是“DSH 套上 OpenCode UI”。目标是：

> 用 OpenCode 保管事实、输入、上下文、Provider 和产品合同；用 DSH 重写执行过程的不变量、工具流水线、投影和能力边界；用 VonishAgent 补齐多租户、远程 Workspace、Research/Artifact 和 Chat/Work/Code 产品策略。

第一份实现 PR 仍然应该从 Tool Pipeline Contract 开始，但现在理由已经严格：它是 DSH 语义进入 OpenCode 的最窄边界，既能保留 captured registry 和现有工具 schema，又能为正常失败、审批、并发、展示、结果托管和后续 Turn 状态机提供统一落点。
