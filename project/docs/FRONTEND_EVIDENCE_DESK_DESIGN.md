# VonishAgent Frontend Redesign — Evidence Desk

## 目标

本次前端重构不是换一层颜色，而是统一所有界面元素的视觉语法。产品模式分为 `Chat / Work / Code` 三个入口，但共用同一套 Evidence Desk 设计系统：暗色证据桌、纸面文本、局部掌灯青、低装饰、小圆角、低噪音动效。

必须保留现有功能：多会话运行、项目/会话管理、工具卡片、处理区间、Workbench 文件预览、引用、导出、Settings、Workspace、模型/API/工具管理。

## 视觉原则

1. 背景不使用霓虹流动、动态光幕、装饰网格。
2. 主背景是静态炭黑，内容区靠边界、层级和留白区分。
3. 圆角上限 8px。大面板 8px，按钮 4-6px，列表项 6px。
4. 掌灯青只用于焦点、激活、本地确认、引用定位、运行状态，不大面积铺色。
5. 页面不能堆卡片。卡片只用于可重复项目、工具结果、文件、对话条目、弹窗。
6. 所有 hover 只改变边框、背景透明度和图标色，不做大光晕。
7. 动效不弹、不漂、不游戏化。按钮 120ms，面板 180ms，消息进入 420-560ms。

## 布局

### App Shell

- 顶部全局栏高度 40px，只放全局开关：侧栏、Workbench、导航/状态。
- 左侧栏宽度默认 296px，可拖拽，最小 224px，最大 420px。
- 中间主聊天区最大文本宽度 940px，消息流居中。
- 右侧 Workbench 默认 520px，可拖拽，最小 360px。
- 移动端：侧栏变抽屉，Workbench 默认隐藏。

### 三模式

Chat:
- 无 Project 概念。
- 首页：对话/问答/总结/研究入口。
- 侧栏只显示新对话、历史、搜索、最近对话。

Work:
- 有 Project / Workspace / Artifacts。
- 首页：任务式入口，推荐办公、研究、报告、PPT、表格。
- 侧栏显示 Projects 与 Work recents。

Code:
- 有 Project / Workspace / Git / Code sessions。
- 首页：选择目录、仓库状态、开发任务入口。
- 侧栏显示 Projects 与 Code sessions。

## 组件规范

### 按钮

Icon Button:
- 尺寸 28-32px。
- 背景透明，hover 为 `rgba(255,255,255,.06)`。
- 激活时 `background: var(--v-accent-08)`，图标使用 `var(--v-accent)`。

Text Button:
- 高度 32-36px。
- padding `8px 10px`。
- 仅在主动作中使用文字，不用大胶囊按钮。

Primary Button:
- 只用于确认、发送、保存、创建。
- 背景掌灯青，文字炭黑。
- hover 稍亮，禁用时灰化。

Danger Button:
- 用低饱和红，不满屏红。
- 错误卡片默认折叠，展开才显示细节。

### 输入区

Composer 是一个“工作托盘”，不是大卡片：
- 宽度 900px。
- 背景为 raised panel。
- 输入框内按钮保持 28px。
- 文件/引用卡片和输入框视觉连接，上边是 context shelf，下边是 input tray。
- 正在生成时输入框禁用，底部状态条显示当前工作状态。

### 侧边栏

侧边栏采用 Claude/Codex 风格的扁平列表：
- 顶部品牌小字和三模式 segmented control。
- 主导航行高度 34px。
- 搜索框高度 34px，紧贴导航组。
- Projects / Recents 为同级 section，使用折叠箭头。
- 对话行高度 38-54px，标题一行，元信息一行。
- 操作按钮只在 hover 显示，不常驻占空间。

### 消息流

用户消息:
- 右对齐，小尺寸气泡，最大宽度 58%。
- 无头像。
- 发送时从输入区上浮落定，减速停止。

助手消息:
- 左侧无头像。
- 正文不包大气泡，直接纸面文本。
- 段落之间留 12-18px。
- 工具和处理区间通过左侧 rail 连接。

Thinking:
- 不展示原始思考内容。
- 仅通过底部状态条短语显示，如“正在梳理证据”、“正在调用工具”。

Tool / Execution:
- 全部挂在同一条 workflow rail 上。
- 默认折叠，用户手动展开。
- 工具失败不全屏红，聚合为同尺寸工具卡片。
- 工具卡片只显示工具名、状态、关键 subject、耗时，展开后显示参数/结果。

### Workbench

Workbench 是右侧文件/网页/Office 预览区：
- Tab strip 高度 38-40px。
- Workspace、Settings、文件、Browser 都是同级 tab。
- 右侧操作按钮统一 icon button。
- 文件预览器内部使用 editor chrome：toolbar、source/preview toggle、body。
- Browser 运行时以 tab/pill 显示，不弹出可见外部浏览器窗口。

### Settings

Settings 不再拆 Runtime/Connect/State：
- Settings 内部左侧分类：General、Models & API、Tools、Context、Appearance、Workbench、Capabilities。
- Workspace 是和 Settings 同级的 Workbench tab。
- 每个设置组使用列表行，不用大块卡片套卡片。
- 每行包含标题、说明、控件，控件右侧或下一行。

### 导出与管理弹窗

弹窗使用统一 panel：
- overlay 黑色 60% + 轻 blur。
- 面板 720-1180px，根据任务大小。
- 顶部标题区 56px。
- 内容区按左右两栏或列表。
- 底部 action bar 固定。

## 动效

1. Hover: `background-color / border-color / color` 120ms。
2. 面板展开: `opacity + translateY(4px)` 180ms。
3. 消息发送: `translateY(64px) -> 10px -> 0` 560ms。
4. 工具展开: 高度折叠 180-240ms，不使用 blur 大效果。
5. 状态条: 不循环删除重打同一句。只在新句子到来时继续打字；无新内容则停在当前句。

## 落地顺序

1. 全局 token + 原语类：按钮、panel、sidebar row、modal、input tray。
2. Shell / Sidebar / TopBar / Composer。
3. Settings 与 Workspace 面板。
4. MessageStream / ToolCard / ExecutionSegmentCard 的视觉收敛。
5. WelcomeScreen 三模式首页。
6. 弹窗：导出、历史管理、创建项目。
7. 移动端密度和性能复查。
