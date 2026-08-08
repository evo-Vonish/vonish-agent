# 更新日志 · VonishAgent

> 本项目此前无版本记录。这份日志由 **git 历史回溯整理**而成(91 次提交,始于 2026-05-30),
> 之后随每次上云持续维护。版本号采用 **CalVer**(`v年.月.日`);精确到提交由 git 追溯。

---

## v2026.8.8 — 外部身份、多租户边界、前端重构与 Kimi K3

**账号与云端隔离**
- 删除本地账号服务、密码登录和本地账号数据源，只保留标准身份接口；云端统一委托外部 OIDC（当前为 ZITADEL）处理注册、登录、MFA、找回和封禁
- 后端改为 HttpOnly BFF 会话，补齐 OIDC 回调、刷新、登出及旧会话兼容迁移；前端不再持有 localStorage token
- 兼容 Tokyo 已登记的 `/auth/callback`：Caddy 转发到 BFF 回调，一次性 OIDC cookie 使用短时根路径，避免回调被 SPA 吞掉
- 云端启动时强制校验认证、租户隔离、密钥和 Gateway 配置；会话、项目、工作区、工具、终端、浏览器与阅读器均执行所有权校验
- Gateway 与旧账号服务彻底解耦，继续使用独立服务签名、Redis 配额和供应商密钥隔离

**前端与移动端**
- 桌面布局按参考产品重新标定：贴边侧栏、768px 对话列、64px 空态输入框、紧凑工作台标签、设置侧栏以及统一的字体、间距与圆角
- 助手消息恢复正文流；用户气泡、工具过程、思考、执行、交互和 Todo 卡片统一为克制的黑灰实体层级，删除多余时间轴、虚线、扫光和重阴影
- 完成手机安全区、软键盘、抽屉侧栏、输入区、触控尺寸与横向溢出适配；桌面/分屏/390px 手机均已逐项核对
- 保留黑灰、暖白和琥珀品牌色，移除移动网格、呼吸光晕、逐字擦写和多余常驻装饰动画

**性能与稳定性**
- 工作台和设计区按需加载，流式打字 RAF 在追平后停止，移除 resize 空写；生产 sourcemap 默认关闭
- 前端主包由约 2.33 MB / gzip 713 KB 降至约 1.12 MB / gzip 332 KB（最终发布构建以部署记录为准）
- 补齐 URL 安全、交互队列、确认闸门、外部身份边界及多租户相关测试；加强工具执行、终端、文档和 PPT 预览边界
- 生产镜像同步 PyJWT、cryptography 与 fonttools 依赖；App Compose 命令显式使用现有 `app.env` 完成变量插值，不重新生成线上密钥

**模型**
- 用 `kimi-k3` 完整替换 Kimi K2.7 Code；模型固定发送顶层 `reasoning_effort=max`，并保留工具轮次的 `reasoning_content`
- Kimi 上下文窗口更新为 1,048,576；前端、后端、Gateway、示例环境和文档使用同一模型 ID
- 适配器保留旧 `kimi-k2-7` 调用到 K3 的读边界兼容，但模型列表只展示 Kimi K3

**发布**
- 2026-08-08 已发布至 xiaowo / Tokyo：应用源码、前端静态文件、Gateway 与运行说明均完成版本切换
- 发布前验证：前端生产构建通过，后端 295 项测试通过，Python 全量编译与 Gateway 编译通过
- 发布后验证：Gateway、Redis、App Backend、PostgreSQL 全部 healthy；数据库身份/会话表就绪，受保护 API 返回 401，统一登录跳转与兼容回调链通过，桌面与 390px 手机页面无横向溢出
- Gateway 在线模型确认为 `deepseek-v4-pro,kimi-k3,glm-5.2`，Kimi/DeepSeek/GLM 三家供应商均已配置，Redis 计量正常
- 回滚快照：`/opt/vonish/backups/20260808T190454Z`（源码/配置/前端归档与 PostgreSQL custom-format dump）；旧源码目录和旧前端目录保留一个回滚窗口

---

## v2026.7.15 — 稳定性、交付体验与 docx 引擎

**修复**
- 复杂任务首轮崩溃 `'dict' object has no attribute 'role'` 根治(消息装配三层加固:来源改回 MessageBlock、adapter 与 sanitizer 双兜底)
- `AGENT_LOOP_ERROR` 现在记录完整堆栈(`exc_info`),不再无从排查
- 账号切换时会话串扰、会话未加载完就露出可输入界面等前端问题

**新增 / 改进**
- 交付卡片(交付 · deliver)重做:渐变、悬停辉光、图标缩略、状态药丸
- 工作台新增「**导出**」按钮 —— 任意文件一键下载到本机(云端「用 Office 打开」无效时的补位)
- 助手正名为「**澈**」(此前误用了品牌名)
- Chat/Build 焊入 `ask_user_question` / `set_todo_list` 使用习惯(工具描述 + 提示反射 + 终检 + 尾注结构兜底)
- **docx 交付引擎大改**:补丁、预览、版本快照/回滚、评审、页面设计
- 全量工作树同步上云(223 单测绿)

## v2026.7.14 — 管理员控制台

- 管理台**首启设密码 + 密码登录**(Argon2id 存库),取代注册框暗号
- 去盐化:控制台改到 `/admin`(密码即门,移除首启代码)
- 修复控制台数据空白(Python 三引号吞掉了 JS 的 `\t \n` 转义)

## v2026.7.8 — 云端加固

- 跨平台终端(Linux 走 ptyprocess+bash,修「process exited -1」)+ 服务器 git 就绪
- 爬取**层层递进回退**(HTTP→render→stealth,爬空/HTTP0 自动升档)
- 搜索**分档**:web_search/research_search→普通档,research/deep_research→Pro 档
- `/admin` 角色跳转门;账号切换状态重置

## v2026.7.7 — 云端多租户里程碑

- 账号系统上线;生成 / 搜索 / 浏览器 / Shell 全部跑通云端
- amber 前端全量替换;应用上线 `app.vonish.dev`

## v2026.6.28 — 搜索可靠性与导出

- 摘掉垃圾搜索引擎 + 加相关性闸门,根治离题结果
- 删除零引用死服务;dev-query 改整词匹配消除误判
- 合并重复文件工具,修搜索/浏览器失败,加进度播报节奏
- 导出:每条助手回复只发一次(此前重复 3–4 次)

## v2026.6.14 — PPT 交付引擎(PPT Artifact Engine)

- 确定性生成管线(一期落地)
- 元素级 Patch 闭环(工作台选中 → 局部重渲染)
- L2 视觉 QA + 版本快照/回滚 + 渲染图选中闭环
- Phase3 SVG 实验 + L3 设计评审 + 参考 deck 学习 + 完整 E2E
- 上下文记忆 + git 时间线 + 工作台/聊天 UI 迭代

## v2026.6.7 — Agent IDE 工作台

- Agent IDE Workbench + 上下文智能(Context Intelligence)+ 工具重设计
- 输入框极简化重构 + Codex 风格设置面板
- 导出工具内容提取 + 欢迎语轮播修复

## v2026.5.31 — 基础奠定

- **人类交互工具**:`set_todo_list` / `ask_user_question` / `request_approval`(暂停-恢复状态机 + 前端卡片)
- **6 语言 i18n** 语言人格系统(热切换 + 本地持久化)
- 会话 + 消息**持久化到 SQLite**(此前仅内存)
- Tool-Aware 提示构建器 + 工具配置 API + 前端开关同步
- `search_workspace`(正则/glob/上下文预览)、文件工具集(read/patch/delete/list)、`shell_command` cwd
- 流式 XML tool_call 泄漏过滤;工作区清理;润色按钮;上下文面板抽出
- 启动脚本(bat / vbs 静默 / 托盘图标)

---

*更早的提交为初始化与项目结构清理(2026-05-30 起)。完整历史见 `git log`。*
