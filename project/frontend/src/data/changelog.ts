// Update log shown in-app (VersionBadge → 更新日志 modal).
// Curated from CHANGELOG.md; keep the newest release first and bump APP_VERSION
// to the top entry's version on each release.

export const APP_VERSION = 'v2026.7.15';

export interface ChangelogRelease {
  version: string;
  date: string; // YYYY-MM-DD
  title: string;
  added?: string[];
  improved?: string[];
  fixed?: string[];
}

export const CHANGELOG: ChangelogRelease[] = [
  {
    version: 'v2026.7.15',
    date: '2026-07-15',
    title: '稳定性、交付体验与 docx 引擎',
    added: [
      '工作台新增「导出」按钮 —— 任意文件一键下载到本机',
      'docx 交付引擎大改：补丁、预览、版本快照/回滚、评审、页面设计',
      '助手正式定名「澈」，行为由统一的 Che 系统宪法统辖',
    ],
    improved: [
      '交付卡片重做：渐变、悬停辉光、图标缩略、状态药丸',
      'Chat/Build 焊入 ask_user_question / set_todo_list 使用习惯',
    ],
    fixed: [
      '复杂任务首轮崩溃「dict object has no attribute role」根治（三层加固）',
      '账号切换会话串扰、会话未加载完就露出输入界面',
      'AGENT_LOOP_ERROR 现在记录完整堆栈，便于定位',
    ],
  },
  {
    version: 'v2026.7.14',
    date: '2026-07-14',
    title: '管理员控制台',
    added: [
      '管理台首启设密码 + 密码登录（Argon2id 存库）',
    ],
    improved: [
      '控制台改到 /admin（密码即门，移除首启代码）',
    ],
    fixed: [
      '控制台数据空白（Python 吞掉了 JS 转义）',
    ],
  },
  {
    version: 'v2026.7.8',
    date: '2026-07-08',
    title: '云端加固',
    added: [
      '爬取层层递进回退（HTTP→render→stealth，爬空自动升档）',
      '搜索分档：普通档 / Pro 档',
    ],
    fixed: [
      '跨平台终端（Linux）+ 服务器 git 就绪',
      '账号切换状态重置；/admin 角色跳转门',
    ],
  },
  {
    version: 'v2026.7.7',
    date: '2026-07-07',
    title: '云端多租户里程碑',
    added: [
      '账号系统上线；生成 / 搜索 / 浏览器 / Shell 全部跑通云端',
      'amber 前端全量替换；应用上线 app.vonish.dev',
    ],
  },
  {
    version: 'v2026.6.28',
    date: '2026-06-28',
    title: '搜索可靠性与导出',
    improved: [
      '摘掉垃圾搜索引擎 + 相关性闸门，根治离题结果',
      '合并重复文件工具，加进度播报节奏',
    ],
    fixed: [
      '导出：每条助手回复只发一次（此前重复 3–4 次）',
    ],
  },
  {
    version: 'v2026.6.14',
    date: '2026-06-14',
    title: 'PPT 交付引擎',
    added: [
      '确定性生成管线；元素级 Patch 闭环（选中→局部重渲染）',
      'L2 视觉 QA + 版本快照/回滚；L3 设计评审 + 参考 deck 学习',
      '上下文记忆 + git 时间线',
    ],
  },
  {
    version: 'v2026.6.7',
    date: '2026-06-07',
    title: 'Agent IDE 工作台',
    added: [
      'Agent IDE Workbench + 上下文智能 + 工具重设计',
      'Codex 风格设置面板',
    ],
  },
  {
    version: 'v2026.5.31',
    date: '2026-05-31',
    title: '基础奠定',
    added: [
      '人类交互工具：set_todo_list / ask_user_question / request_approval',
      '6 语言 i18n 语言人格系统（热切换 + 持久化）',
      '会话 + 消息持久化到 SQLite；search_workspace、文件工具集',
    ],
  },
];
