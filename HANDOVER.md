# VonishAgent Handover

> **日期**: 2026-08-15 | **版本基线**: v2026.8.8 + Runtime V2 本地工作树 | **状态**: 维护模式 / 活跃开发 | **GitHub**: `evo-Vonish/vonish-agent`

## 1. 项目概述

AI Agent 工作台 — 多模型、多工具、流式 SSE、Workspace 隔离、人机交互暂停/恢复。

### 技术栈

| 层 | 技术 |
|----|------|
| 后端 | Python 3.12 + FastAPI + SQLAlchemy (async) + SQLite（本地）/ PostgreSQL（云端） |
| 前端 | React 18 + TypeScript + Vite + Tailwind CSS + Zustand |
| 模型 | DeepSeek V4 Pro, Kimi K3 Max, GLM-5.2 |
| 依赖 | openai SDK, jupyter_client, python-pptx, python-docx, PyPDF2 |

## v2026.8.8 当前交接基线

### 身份与多租户

- 本地账号服务、密码登录和本地账号数据源已经删除，只保留 `/api/account/*` 标准接口。不要重新引入第二套账号库。
- 本地开发使用 `AUTH_REQUIRED=false` 和固定开发身份；云端必须使用 `AUTH_REQUIRED=true`、`IS_CLOUD=true`，账号生命周期统一委托外部 OIDC，当前生产提供方为 ZITADEL。
- 云端采用 HttpOnly BFF 会话，OIDC access/refresh token 只在后端保存，前端不再使用 `localStorage` token。新应用登记 `/api/account/callback`；Tokyo 已登记的 `/auth/callback` 由 Caddy 兼容转发。
- 云端启动会 fail closed 校验认证、OIDC、租户隔离、应用密钥和 Gateway 签名。会话、项目、工作区、工具、终端、浏览器和阅读器均有所有权校验。
- Gateway 已与旧账号服务解耦。`VONISH_GATEWAY_JWT_SECRET` 在 Gateway 与 App 环境中必须一致，但 App 自己的 `SECRET_KEY` 是独立密钥；供应商 API key 只放 Gateway。

### 模型

- Kimi 对外模型 ID 为 `kimi-k3`，上下文窗口 1,048,576，产品名称为 **Kimi K3 Max**。
- 请求固定在顶层发送 `reasoning_effort=max`，工具轮次保留 `reasoning_content`。
- `kimi-k2-7` / `kimi-k2.7-code` 仅保留读取兼容并映射到 K3；模型列表只展示 Kimi K3。

### 前端

- 桌面基线：贴边侧栏、768px 对话列、64px 空态输入框、紧凑工作台标签和设置侧栏；字体、间距、圆角统一。
- 助手消息使用正文流；用户消息、思考、工具、执行、交互和 Todo 使用克制的黑灰实体层级，已去除时间轴、虚线、扫光和重阴影。
- 移动端已覆盖安全区、软键盘、抽屉侧栏、输入区、触控尺寸和横向溢出，并核对桌面、分屏和 390px 手机视口。
- 保留黑灰、暖白和琥珀品牌色，移除移动网格、呼吸光晕、逐字擦写和常驻装饰动画。
- 工作台/设计区按需加载，流式 RAF 追平后停止，生产 sourcemap 关闭；发布主包约从 2.33 MB / gzip 713 KB 降至 1.12 MB / gzip 332 KB。

### 发布与运维

- 发布目标是 xiaowo 的 `tokyo`。平台栈为 `/opt/vonish` 下的 Compose 项目 `vonish`；应用栈为 `/opt/vonish/app` 下的独立项目 `vonishapp`。
- App 的每一条 Compose 命令都必须显式带 `--env-file app.env`，否则 `${APP_DB_*}` 在 Compose 解析阶段无法正确插值。
- 线上已有 `app.env` 和 `gateway/.env` 时绝不重新运行密钥生成脚本、覆盖环境文件或把密钥写进发布包。
- v2026.8.8 发布基线记录：前端生产构建通过、后端 295 项测试通过、Python 全量编译通过、Gateway 编译通过。
- 2026-08-08 通过 xiaowo 对 Tokyo 做了只读运行核对：Gateway、Redis、App Backend、PostgreSQL 均为 `healthy`，8080/8090 loopback 健康接口正常，Gateway 模型列表为 `deepseek-v4-pro`、`kimi-k3`、`glm-5.2`。
- 完整的备份、部署、健康检查和可恢复回滚命令以 [`deploy/DEPLOY.md`](deploy/DEPLOY.md) 为唯一运维入口。

Tokyo 启动/更新命令：

```bash
cd /opt/vonish
docker compose -p vonish -f docker-compose.yml config --quiet
docker compose -p vonish -f docker-compose.yml up -d --build

cd /opt/vonish/app
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml config --quiet
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build
```

## 2026-08-15 Runtime V2 / OpenCode + DSH 注入交接

本轮以 [`research/opencode-dsh-deep-comparison.md`](research/opencode-dsh-deep-comparison.md)
为设计依据，把报告中的 12 个可回滚切片全部建立了实际代码路径。改动尚未提交、尚未发布到 Tokyo。

### 已落地

- **Durable runtime**：会话级 admission、Turn/Step 终态、DB lease、heartbeat、fence、stale takeover、exactly-once end 和 crash repair。副作用工具失联按 `unknown_outcome` 收口，不盲目重试。
- **Request reconstruction**：每次 provider 调用前记录 model/provider、消息与工具边界、Context Epoch、generation 和稳定 hash；不复制 prompt、消息正文、API key 或其他 secret。
- **Tool execution kernel**：不可变 registration generation/identity、热替换隔离、prepare/authorize/guard/around/postprocess/finalize、审批后 monotonic deny guard、正常化错误分类与独立回滚开关。
- **Scheduler**：只读工具有界并发，写入/命令/交互作为 barrier，同 concurrency key 串行，结果始终按模型 call 顺序返回；`TOOL_MAX_PARALLEL=1` 可退回串行。
- **Read model**：同一 durable event 事务内更新 versioned projections；支持 checkpoint + tail、版本变化全量重放、稳定 `as_of_seq`、未知节点 generic fallback。
- **Frontend reattach**：新增 runtime status/events/projections/nodes API 与前端 store/service 接入；刷新后从后端 durable status 恢复，不再仅凭最后一个 SSE 猜运行状态。
- **Live SSE replay**：内存流改为绝对递增 `id` 游标，历史回放与订阅挂载原子化；前端按最后游标自动重连。缓冲区同时按事件数/字节数限界，慢客户端只会被断开后补播，不再反压 Agent；截断会发出显式 `replay_gap`，且 `/status` 不再用 live 事件数覆盖 durable event seq。
- **Presentation/scopes**：Tool presentation envelope、conversation node adapter，以及 Chat/Work/Code typed profile 的 root/turn/invocation scope；子作用域只能收窄权限。
- **Compaction**：pair-aware semantic surface、planned/committed/abandoned 同事务事件、孤儿修复和 shadow projection。当前仍是 **shadow-only**，不会替换真实 256K provider 请求。
- **Execution providers**：Local FS/Shell/Subprocess provider seam、文件 hash CAS 与原子替换、Windows Job Object 子进程树取消、UTF-8/GB18030/CP936 输出兼容。远程容器 provider 是下一实现，当前没有假装已具备云沙箱。
- **Schema safety / tenancy**：Runtime 表增加 tenant 归属；启动时 schema version 高于当前二进制会 fail closed，旧 schema 执行幂等迁移后再发布版本号。

### 开关与回滚

```env
RUNTIME_V2_ENABLED=true
RUNTIME_V2_PROJECTION_READS_ENABLED=true
RUNTIME_V2_NORMALIZED_RESULTS_ENABLED=true
TOOL_PIPELINE_ENABLED=true
TOOL_MAX_PARALLEL=4
COMPACTION_SHADOW_ENABLED=true
```

关闭 `RUNTIME_V2_ENABLED` 可回到旧 runtime；projection、normalized writer、pipeline 和 compaction shadow 均可独立关闭。Scheduler 通过 `TOOL_MAX_PARALLEL=1` 退回严格串行。

### 本轮验证

- `project/backend/.venv/Scripts/python.exe -m compileall -q agent api core db services tools tests`：通过。
- `project/backend/.venv/Scripts/python.exe -m pytest tests -q`：`309 passed`。
- `cd project/frontend && npm.cmd run build`：TypeScript + Vite 生产构建通过，主 JS gzip 约 61.8 kB（维护入口）。
- `git diff --check`：通过；仅有仓库既有 Windows CRLF 转换提示。
- Runtime V2 + live replay 专项 `28 passed`，覆盖 100 路并发 admission、stale fence、schema fail-closed、projection replay、compaction orphan、secret redaction、热注册、pipeline fault、调度/取消、Windows process-tree timeout，以及 SSE 截断游标、订阅竞态和慢客户端隔离。

### 当前产品入口

`project/frontend/src/main.tsx` 仍只渲染 `MaintenancePage`，这是用户要求的封停状态，不要在 Runtime V2 合并时顺手恢复旧 UI。Runtime V2 前端契约已经编译通过，但维护页解除应作为单独产品决策。

本轮结束时本地服务已启动：Backend `127.0.0.1:18481`、Research Core `127.0.0.1:3000`、Browser Runtime `127.0.0.1:18482`。标准前端端口 `18473` 被另一个项目 `F:\Projects\ClaudeWorkBench` 占用，Vonish 前端因此运行在 `127.0.0.1:18474`；没有终止或抢占其他项目进程。

## 2. 启动方式

```bash
# 后端
cd project/backend
.venv\Scripts\activate  # Windows
pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 18481
# 健康检查: http://127.0.0.1:18481/health

# 前端
cd project/frontend
npm install
npm run dev
# UI: http://127.0.0.1:18473

# 构建
npm run build   # dist/ 输出，后端可挂载静态文件

# 测试（v2026.8.8 发布基线：295 passed）
cd project/backend && pytest tests/ -q
```

**注意**：Vite 代理配置在 `vite.config.ts` — `/api` → `http://127.0.0.1:18481`。后端必须以 `127.0.0.1` 启动，不能用 `localhost`。

## 3. 关键文件结构

```
VonishAgent/
  README.md
  HANDOVER.md
  SPEC.md -> project/docs/SPEC.md
  project/
    backend/
      agent/
        agent_loop.py          # Agent 循环、context 构建、SSE 流、pause/resume
        tool_executor.py       # 工具调度 + 所有 handler
        tool_registry.py       # 工具注册（运行时清单为权威）
        model_adapter.py       # DeepSeek/Kimi/GLM 适配器
        interaction_tools.py   # ask_user_question/request_approval/set_todo_list
        tool_handlers/
          search_workspace.py  # grep 工具
      api/
        chat.py                # 聊天流、SSE、暂停/恢复、润色
        conversations.py       # CRUD、搜索、导出
        workspace.py           # 文件列表/读取
        uploads.py             # 文件上传
        tools.py               # 工具配置 API
        prompt.py              # 工具白名单 (_tool_configs) + prompt 预览
        context.py             # Context usage API
      core/
        streaming.py           # SSE_EVENT_TYPES (24 事件) + sse_event()
        config.py              # 配置 (workspace_root 等)
      prompt/
        prompt_blocks.py       # 固定 prompt 块 (FIXED_HEADER, TODO_RULES, BEHAVIOR_RULES...)
        prompt_builder.py      # Prompt 组装
      services/
        upload_service.py      # 上传保存 + metadata
        file_parser.py         # PDF/DOCX/PPTX 解析
        context_tracker.py     # Token 统计
        git_service.py         # Git 操作 (新增)
      tools/
        ipython_runtime/       # IPython kernel, sandbox, artifact
      workspace/
        workspace_manager.py   # Workspace 管理 + 沙箱

    frontend/src/
      components/
        chat/
          WelcomeScreen.tsx    # 克制的静态空状态
          MessageBubble.tsx    # 消息气泡
          MessageStream.tsx    # 消息流 + 空状态
          TodoCard.tsx         # Todo 渲染
          InteractionCard.tsx  # Ask/Approval 卡片 (旧)
        composer/
          Composer.tsx         # 输入框 + 工具栏
          ContextButton.tsx    # 上下文面板按钮 (输入框上方)
          TodoIndicator.tsx    # Todo 指示器 (输入框上方)
          InteractionBar.tsx   # 交互面板 (Ask/Approval，接管输入区)
          AttachmentBar.tsx    # 附件栏
          ModelSelector.tsx    # 模型选择
        layout/
          Sidebar.tsx          # 侧边栏 (会话列表、删除/重命名/导出、文件树)
          TopBar.tsx           # 顶部栏
          StatusBar.tsx        # 底部栏 (Account/Settings/Language)
          MainLayout.tsx       # 布局 + 可拖拽面板
        tools/
          ToolCard.tsx, ToolCategorySection.tsx, AddToolModal.tsx
      i18n/
        dictionaries/          # 6 语言 (zh-CN, en-US, ja-JP, ko-KR, fr-FR, de-DE)
        profiles.ts            # 语言风格 profile
        useI18n.ts             # useI18n() hook
      stores/
        chatStore.ts           # 核心状态 (消息、会话、context、pendingInteraction)
        useToolStore.ts        # 工具状态
        languageStore.ts       # 语言
        uiStore.ts, workspaceStore.ts
```

## 4. 工具清单（以运行时 registry 为准）

| 分类 | 工具 |
|------|------|
| 文件 | `file_read`, `edit_file`, `write_to_file`, `delete_file`, `apply_patch` |
| 工作区 | `list_directory`, `list_workspace_files`, `read_workspace_file`, `get_workspace_summary`, `snapshot`, `search_workspace`, `create_directories` |
| Git | `git_status`, `git_diff`, `git_history` |
| 终端 | `shell_command` |
| Python | `ipython` |
| Web | `web_search`, `web_fetch`, `research_search`, `research_fetch`, `deep_research`, `research_status` |
| 系统 | `set_todo_list`, `ask_user_question`, `request_approval` |

工具白名单在 `api/prompt.py` 的 `_tool_configs`，启动时自动与 `tool_registry.py` 同步。

## 5. 核心数据流

```
用户输入 → Composer → chatStore.sendMessage()
  → POST /api/chat/{id}/stream
  → Agent Loop
    → 构建 Context (历史 + system_prompt + todo 状态 + 上传文件列表)
    → Model API (DeepSeek 原生 function calling)
    → SSE Stream → 前端渲染
    → 工具执行 → 结果反馈 → 下一轮
    → 交互暂停 (ask/approval) → 前端 InteractionBar → 用户响应 → 继续
  → message_end → 持久化到 SQLAlchemy 数据库（本地 SQLite / 云端 PostgreSQL）
```

## 6. SSE 事件 (24 个)

```
message_start, thinking_start/delta/end, text_delta, markdown_delta,
tool_call_start/delta/end, tool_result,
file_created/modified, workspace_snapshot/diff,
context_usage, message_end, error, aborted,
interaction_required, agent_paused, agent_resumed,
todo_updated, approval_requested, ask_requested,
workflow_failure
```

## 7. 已知坑

### 7.1 `<tool_calls>` XML 泄露
- **症状**: 模型输出 `<tool_calls>`/`<invoke>`/`<parameter>` 伪代码到聊天流
- **原因**: `reasoning_effort: "max"` 让 DeepSeek 疯狂自语
- **修复**: `agent_loop.py` text_delta 发出前用正则过滤；system prompt 明确禁止
- **注意**: 用户要求保留 `reasoning_effort: "max"`，不要改成 medium

### 7.2 工具分类不一致
- `ToolsPage.tsx` 用 `CATEGORY_ORDER`，`ContextManagerPanel.tsx` 用 `toolCategoryOrder`
- 两处都要包含全部 6 个分类：`file_ops, workspace, python_ops, web_ops, shell_ops, system`

### 7.3 启动后端用 127.0.0.1 不用 localhost
- Vite 代理用 `127.0.0.1:18481`，不用 `localhost:18481`

### 7.4 `showSaveFilePicker` 兼容性
- 导出功能优先用 `showSaveFilePicker`（Chrome/Edge），fallback 到 `a.click()`

### 7.5 Windows cmd 引号问题
- `git commit -m "message with spaces"` 在 cmd 里会炸
- 用 `echo msg > _cm && git commit -F _cm && del _cm`

## 8. 当前状态

| 检查项 | 状态 |
|--------|------|
| v2026.8.8 后端测试 | ✅ 发布基线 295 passed |
| v2026.8.8 前端生产构建 | ✅ 发布基线通过 |
| Python / Gateway 编译 | ✅ 发布基线通过 |
| 当前工作树 | ⚠️ 交接时必须重新执行 `git status --short`，不要假定干净 |
| Tokyo 服务 | ✅ 2026-08-08 只读核对：四个容器 healthy，8080/8090 health 通过；后续交接仍须重查 |

## 9. 下次交接前的必查项

1. 执行当前工作树的前端生产构建与后端测试；发布基线结果不能替代新改动验证。
2. 在 Tokyo 分别检查 `vonish` 与 `vonishapp`，App 命令始终带 `--env-file app.env`。
3. 用真实 OIDC 用户核对登录、回调、刷新、登出，并确认浏览器存储中没有 access/refresh token。
4. 用两个租户验证会话、项目、工作区、工具、终端、浏览器和阅读器的所有权边界。
5. 发布前备份 App 源码、前端静态文件、Gateway、PostgreSQL 与工作区；保留 `.predeploy-<release-id>` 到冒烟测试完成。

## 10. 关键配置

### backend/.env 或 API 设置面板
```env
DEEPSEEK_API_KEY=sk-xxx
DEEPSEEK_API_BASE=https://api.deepseek.com
```

### 云端外部 OIDC
```env
AUTH_REQUIRED=true
IS_CLOUD=true
SECRET_KEY=use-a-strong-server-side-secret
ALLOW_CLOUD_FULL_ACCESS=false
CLOUD_WORKSPACE_ISOLATION=true
ACCOUNT_OIDC_ISSUER=https://identity.example.com
ACCOUNT_OIDC_CLIENT_ID=...
ACCOUNT_OIDC_AUDIENCE=...
ACCOUNT_OIDC_REDIRECT_URI=https://app.example.com/api/account/callback
ACCOUNT_OIDC_API_CLIENT_ID=...
ACCOUNT_OIDC_API_CLIENT_SECRET=...
OFFICIAL_GATEWAY_ENABLED=true
VONISH_GATEWAY_JWT_SECRET=must-match-the-gateway-environment
```

真实值只存在线上受保护的 `/opt/vonish/app/app.env`。本地无账号开发使用 `AUTH_REQUIRED=false`，不要创建本地密码用户。

### workspace_root
默认 `project/workspaces/`，在 `core/config.py`，按需调整

### 数据库
本地默认 `project/backend/local_agent.db`（SQLite，已 gitignored）；Tokyo 使用 `vonishapp` Compose 内部 PostgreSQL，不能只复制源码代替数据库备份。

## 11. Git 仓库

- **URL**: https://github.com/evo-Vonish/vonish-agent
- **用户名**: evo-Vonish
- **邮箱**: kk13132424@outlook.com
- **凭据**: 使用系统 credential manager；文档、remote URL 和日志中不得出现 token
- **主分支**: `main`

## 12. 快速命令

```bash
# 构建
cd project/frontend && npm run build

# 启动后端
cd project/backend && .venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 18481

# 启动前端
cd project/frontend && npm run dev

# 测试
cd project/backend && .venv\Scripts\python.exe -m pytest tests/ -q

# 查看工具
cd project/backend && .venv\Scripts\python.exe -c "from agent.tool_registry import register_default_tools, ToolRegistry; register_default_tools(); print(sorted(ToolRegistry().list_all()))"

# Tokyo 平台栈
cd /opt/vonish && docker compose -p vonish -f docker-compose.yml up -d --build

# Tokyo App 栈（--env-file app.env 不能省略）
cd /opt/vonish/app && docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml up -d --build

# 提交 (Windows cmd)
echo msg > _cm && git add -A && git commit -F _cm && del _cm && git push
```
