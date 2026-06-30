# Presentation Outline

## Page 1 [cover]
- **Title**: VonishAgent
- **Content**: AI Agent 工作台系统 — 多模型 · 多工具 · 流式交互 · 智能上下文

## Page 2 [table_of_contents]
- **Title**: 目录
- **Content**: 1. 项目概述; 2. Agent 引擎; 3. 前端架构; 4. 项目成果

## Page 3 [chapter]
- **Title**: 01 项目概述
- **Content**: 产品定位与系统全景

## Page 4 [content]
- **Title**: 产品定位：下一代 AI Agent 工作台
- **Content**: 基于 SPEC.md 和 HANDOVER.md，VonishAgent 是一个面向开发者和专业用户的 AI Agent 工作台系统。核心定位：支持多模型（DeepSeek V4 Pro / Kimi K2 系列）的 Agent 交互平台；具备多工具调用、流式 SSE 输出、Workspace 文件隔离、人机交互暂停/恢复等核心能力；面向复杂任务场景，提供上下文智能管理、记忆系统和长期持久化。关键数据：16 个内置工具，24 种 SSE 事件类型，支持 6 种语言国际化，后端 16,000+ 行 Python 代码，前端 2,000+ 行 TypeScript 代码。

## Page 5 [content]
- **Title**: 系统架构：前后端分离的全栈架构
- **Content**: 基于 architecture.md 和 SPEC.md。系统采用前后端分离架构：后端为 FastAPI + SQLAlchemy + PostgreSQL/SQLite，核心模块包括 Agent 引擎（Loop/Tool/Model Adapter）、Context OS（Builder/Profile/Compression）、Workspace 系统（Manager/Storage/Diff）、Services 层（Upload/Parse/Embed/Search/Crawl）；前端为 React 19 + Vite + TypeScript + Tailwind CSS + Zustand，包含 Layout、Chat、Composer、Context Manager 四大组件域。数据流：前端 HTTP/SSE → 后端 API → Agent Loop → 模型 API / 工具执行 → SSE 流式返回 → 前端渲染。

## Page 6 [chapter]
- **Title**: 02 Agent 引擎
- **Content**: 智能循环、工具生态与上下文管理

## Page 7 [content]
- **Title**: Agent 引擎：Think → Act → Observe 循环
- **Content**: 基于 SPEC.md 中 agent_loop.py 和 agent 模块描述。Agent Loop 是系统核心，负责模型交互、工具调用和多轮循环控制。关键组件：Agent Loop 主循环控制器，管理 think → act → observe 循环；Model Adapter 统一 DeepSeek 和 Kimi 的调用接口，支持能力适配（上下文窗口、思维链、JSON 模式、缓存等）；Tool Registry 白名单工具注册与发现，支持 16 个工具；Tool Parser 解析模型输出的 JSON 工具调用；Tool Lifecycle 管理工具调用的完整生命周期（pending → running → completed → failed）。模型能力：DeepSeek V4 Pro 支持 1M 上下文、thinking 模式、context cache；Kimi K2 支持 256K 上下文、vision 多模态。

## Page 8 [content]
- **Title**: 工具系统：16 个内置工具，覆盖 6 大类别
- **Content**: 基于 HANDOVER.md 工具清单。系统内置 16 个工具，分为 6 大类别：文件操作（file_read、edit_file、write_to_file、delete_file、apply_patch）—— 支持 Workspace 内文件 CRUD；工作区管理（list_directory、snapshot、search_workspace、create_directories）—— 文件列表、快照、搜索、目录创建；终端（shell_command）—— 命令行执行；Python 执行（ipython）—— IPython 内核 + 沙箱 + Artifact 生成；Web 工具（web_search、web_fetch）—— 联网搜索与网页抓取；系统交互（set_todo_list、ask_user_question、request_approval）—— Todo 管理、人机问答、审批流程。工具白名单在 api/prompt.py 的 _tool_configs 中配置，启动时自动与 tool_registry.py 同步。

## Page 9 [content]
- **Title**: Context OS：六层上下文架构与智能压缩
- **Content**: 基于 SPEC.md 中 Context OS 描述。Context OS 负责上下文的智能组装、预算管理和压缩。核心组件：Context Builder（六层上下文组装）—— System Prompt → Task Definition → Recent Turns → Memory Recall → Workspace Context → Tool Definitions；Context Profile（四档预算配置）—— Cheap（32K/6轮）、Balanced（96K/16轮）、Max（256K/50轮）、Custom；Token Budget（渐进式压缩阈值）—— 超过阈值时自动触发压缩策略；Memory Selector（向量召回 + RRF 融合检索）—— 从 ChromaDB 召回用户记忆和会话记忆；Compression Engine（智能压缩算法）—— aggressive / balanced / minimal 三档策略。上下文构建记录持久化到 context_builds 表，Token 使用记录到 token_usage 表。

## Page 10 [content]
- **Title**: Workspace 系统：会话级文件隔离与版本追踪
- **Content**: 基于 SPEC.md 中 Workspace 模块描述。Workspace 提供会话级的文件管理和安全沙箱。核心功能：会话级文件隔离 —— 每个对话拥有独立 Workspace；路径沙箱 —— 所有文件操作限制在 /workspaces/{user_id}/{conversation_id}/ 内，禁止 ../ 遍历；双存储模式 —— Server Provider + Local Provider，支持本地缓存兜底；快照管理 —— 自动记录文件变更前后的 file_manifest；Diff 生成 —— 对比 Workspace 变更，展示文件增删改；文件索引 —— 自动解析上传文件（PDF/DOCX/PPTX）并建立向量索引。安全机制：路径归一化、符号链接检测、文件大小限制（50MB）、MIME 类型白名单。

## Page 11 [chapter]
- **Title**: 03 前端架构
- **Content**: React 19 + 流式渲染 + 国际化

## Page 12 [content]
- **Title**: 前端设计：现代化交互界面与流式体验
- **Content**: 基于 SPEC.md 和 HANDOVER.md 前端部分。前端采用 React 19 + Vite + TypeScript + Tailwind CSS + Zustand 技术栈。界面布局：TopBar（品牌名 + 窗口控制）、Sidebar（可拖拽/可收起，含会话列表、文件树、Skills、Search）、StatusBar（语言/账户/设置）、Main Content（Message Stream + Composer）。核心组件：MessageStream —— 消息流式渲染，支持 ThinkingCard（可折叠思考卡片）、ToolCard（可展开工具卡片）、MarkdownRenderer；Composer —— 输入框 + 附件铺排 + 上传按钮 + 模型切换；ContextManagerPanel —— 上下文管理抽屉，支持 Cheap/Balanced/Max 档位切换；InteractionBar —— 人机交互面板（Ask/Approval）。状态管理：6 个 Zustand Store（chatStore、useToolStore、languageStore、uiStore、workspaceStore）。国际化：6 种语言（zh-CN, en-US, ja-JP, ko-KR, fr-FR, de-DE）。

## Page 13 [content]
- **Title**: SSE 事件流：24 种事件驱动实时交互
- **Content**: 基于 HANDOVER.md 和 SPEC.md 中 SSE 事件定义。系统定义了 24 种 SSE 事件类型，覆盖完整交互生命周期：消息生命周期（message_start, text_delta, markdown_delta, message_end）；思考过程（thinking_start, thinking_delta, thinking_end）；工具调用（tool_call_start, tool_call_delta, tool_call_end, tool_result）；文件变更（file_created, file_modified, workspace_snapshot, workspace_diff）；上下文管理（context_usage）；交互控制（interaction_required, ask_requested, approval_requested, agent_paused, agent_resumed）；流程控制（error, aborted, workflow_failure, todo_updated）。前端通过 EventSource API 消费 SSE 流，实时渲染各阶段内容，支持用户中断（aborted）和 Agent 暂停/恢复。

## Page 14 [content]
- **Title**: 项目统计与里程碑
- **Content**: 基于 project-map.md 和 HANDOVER.md 中的项目数据。核心指标：后端 Python 文件 60 个，代码行数 ~16,000 行；前端 TS/TSX 文件 26 个，代码行数 ~2,000 行；Prompt 模板 16 个；API 端点 25+；SSE 事件类型 24 个；数据库表 15 个；内置工具 16 个；支持语言 6 种；GitHub 仓库 46 个 commit。里程碑：后端测试通过 16 项；前端构建成功；支持 DeepSeek/Kimi 双模型；Docker Compose 一键部署；支持批量文件上传（50 文件）；支持 Markdown 渲染与数学公式（KaTeX）。

## Page 15 [final]
- **Title**: 持续进化，构建更智能的 Agent 工作台
- **Content**: 核心洞察：VonishAgent 通过多模型适配、工具生态、Context OS 和 Workspace 系统，构建了完整的 AI Agent 工作流平台。下一步：前端 Toast 系统完善、DOCX 导出支持、文件预览页面、write_to_file 工具启用、更多模型接入。GitHub: github.com/evo-Vonish/vonish-agent
