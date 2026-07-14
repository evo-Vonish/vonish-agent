# 更新日志 · VonishAgent

> 本项目此前无版本记录。这份日志由 **git 历史回溯整理**而成(91 次提交,始于 2026-05-30),
> 之后随每次上云持续维护。版本号采用 **CalVer**(`v年.月.日`);精确到提交由 git 追溯。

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
