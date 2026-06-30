# Design Document

## 1. Profile Baseline Declaration

- **Profile selection**: `profiles/strategic.md`
- **Selection rationale**: VonishAgent 是一个技术产品展示，需要向技术团队、投资人或合作伙伴展示项目架构、核心能力和技术亮点。Strategic profile 的"宏大视野、清晰叙事、数据说服力、高端克制"原则非常适合技术产品路演。
- **Referenced dimensions**: 设计哲学（清晰叙事、关键要点突出）、信息密度（中高）、文字-视觉比例（平衡偏数据）、字体层级（大标题+大数字）、内容页结构（标题→核心内容→底部注释）、叙事风格（说服驱动）。
- **Deviation notes**: 
  - 不采用融资叙事框架（Problem→Solution→Market），改用技术产品框架（定位→架构→核心模块→数据流→成果）
  - 降低数据密度到中等（因为不是财务报告，而是技术架构展示）
  - 增加架构图和流程图的比重（技术产品核心需求）
  - 不使用 TAM/SAM/SOM 等商业模型（不适用）

## 2. Style Baseline Declaration

- **Style anchor selection**: 
  - **Anchor 1: Apple Keynote 风格** — 参考其极简信息密度、大面积留白、深色/浅色页面对比、大字号数据展示、高对比度的文字与背景关系。参考维度：页面布局、信息密度控制、字体层级对比。
  - **Anchor 2: Stripe 技术文档/产品展示** — 参考其深色背景与亮色点缀的配色方案、代码/技术架构的视觉呈现方式、现代技术感的排版。参考维度：配色方案、技术氛围营造、卡片式信息组织。
- **Referenced dimension explanation**: 
  - 从 Apple Keynote 参考：页面布局的呼吸感、标题与正文的大字号对比（40px+ vs 18px）、数据的大字号展示（48-60px）
  - 从 Stripe 参考：深色背景（深灰/近黑）+ 亮色点缀（高饱和 accent）的配色方案，技术架构的清晰呈现方式
  - 两者融合：深色技术感背景 + 极简信息密度 + 高对比度数据展示

## 3. Style Details

### 3.1 Color Design Principles

- **整体色彩倾向**: striking & bold（技术产品展示需要视觉冲击力，但保持专业克制）
- **色温**: 偏冷，带有矿物质感和数字感
- **主色（Primary）**: `#5B5BD8`（深紫罗兰色）— 不选择常见的蓝/青色，而是选择带有 AI/科技感的不常见紫色，既避免了 AI 典型的蓝紫渐变，又在深色背景上有良好的视觉表现力
- **背景色（Background）**: `#0D0D12`（近黑深蓝灰）— 深色背景营造技术沉浸感，避免使用纯黑（#000000）以增加层次感
- **文字色（Text）**: `#F0F0F5`（冷白）— 深色背景上的主文字色
- **次要色（Secondary）**: `#8B8BA3`（蓝灰）— 用于辅助文字、分割线、次要信息
- **强调色（Accent）**: `#D4A843`（暗金/琥珀色）— 用于关键数据、KPI、重要指标的高亮，传递高端感和价值感，与紫色形成互补对比
- **卡片背景色（Card）**: `#18181F`（深灰）— 内容卡片/容器背景，与页面背景形成微妙层次
- **成功色（Success）**: `#3DB88F`（青绿）— 用于状态指示、成功标记
- **危险色（Danger）**: `#D85B5B`（暗红）— 用于错误/警告指示

### 3.2 Font Usage Principles

- **标题字体**: `Liter, MiSans` — Liter 的现代新怪诞风格提供科技感，MiSans 保证中文的清晰屏显效果。标题使用 Bold 或 SemiBold 权重，大写字母间距加宽（letterSpacing: 2-4）
- **正文字体**: `QuattrocentoSans, MiSans` — 经典优雅的无衬线体，小字号下清晰可读，适合技术文档的说明性文字
- **大数字字体**: `Liter, MiSans` — 大字号时 Liter 的简洁现代感配合 MiSans 的规整，适合 KPI/数据展示
- **字体层级**:
  - 封面标题: 48-56px
  - 页面标题: 32-36px
  - 副标题/章节标题: 24-28px
  - 正文: 18-20px
  - 辅助文字/注释: 14-16px
  - 大数字: 48-60px

### 3.3 Text Box and Container Styles

- **内容分隔方式**: 优先使用留白和字号差异建立层级；其次使用细线（1px，secondary 色）分隔
- **卡片样式**: 使用直角矩形（sharp corners），深色背景（card 色），无阴影或极淡阴影，传达技术严谨感
- **装饰元素策略**:
  - 使用细线（1-2px，primary 或 secondary 色）作为标题下方的装饰线
  - 使用小色块（accent 色）作为标题前的标记条（3x24px 竖条）
  - 使用低透明度几何形状（圆形、矩形）作为背景装饰元素，opacity 0.05-0.1
  - 避免渐变、圆角、大阴影等装饰

### 3.4 Image Style

- **Icons**: 使用 solid 风格（fas），primary 色填充，克制使用——仅在需要视觉锚点或分类标识时使用
- **Tables**: 极简风格，深色背景，header 使用 primary 色背景+白色文字，数据行使用 card 色和背景色交替，无竖向边框，仅有横向细线分隔
- **Charts**: 极简风格，深色背景，系列色使用 primary、accent、success 等同色系，网格线使用极低对比度（secondary 色的 30% 透明度），无图例边框
- **Illustrations**: 追求技术感和现代感，以抽象几何、代码风格、数据可视化为主，避免使用具象人物插图。图片色调以冷色调为主，与整体配色协调

## 4. Layout System

### 4.1 Global Layout Characteristics

- **画布尺寸**: 1280 x 720 (16:9)
- **页面边距**: 左右 60px，上下 50px
- **统一页面元素**:
  - 底部右侧：页码或项目名称（14px，secondary 色）
  - 内容页左上角：标题前的小色块标记（accent 色，3x24px 竖条）
  - 无固定导航栏/侧边栏
- **网格对齐**: 所有元素严格遵循网格对齐，左右布局时两侧底部对齐，上下布局时内容横向居中

### 4.2 Special Page Layouts

- **封面（Cover）**: Hero 设计 —— 全尺寸深色背景 + 居中大型标题（48-56px）+ 副标题（18px）+ 底部装饰细线（accent 色）。标题使用字间距加宽（letterSpacing: 4），营造高端科技感
- **目录（TOC）**: 网格布局 —— 4 个章节以等宽网格排列，每个章节包含大号数字（accent 色，40px）+ 章节名（24px）+ 简短描述（16px），使用细线分隔
- **章节过渡页（Chapter）**: Hero 设计 —— 大号章节编号（primary 色，80px，半透明）作为背景装饰 + 章节标题（36px）+ 章节描述（18px），使用深色背景与内容页形成对比
- **结尾页（Final）**: 居中布局 —— 核心标语（36px）+ 关键数据/行动号召（18px）+ GitHub 链接（14px），使用 accent 色作为视觉焦点

### 4.3 Content Page Layout Patterns

- **模式 A — 左图右文/左文右图**: 左右分栏（比例 1:1 或 4:6），一侧放置架构图/流程图/截图，另一侧放置文字说明。适合架构展示、数据流说明
- **模式 B — 三/四列卡片**: 等宽卡片横向排列，每个卡片包含 icon + 标题 + 描述。适合工具列表、功能分类、核心指标展示
- **模式 C — 大数字 + 说明**: 页面顶部大数字（48-60px）+ 下方说明文字 + 辅助图表。适合 KPI、项目统计、里程碑展示
- **模式 D — 全宽表格/图表**: 标题 + 占据页面主体宽度的表格或图表 + 底部注释。适合技术参数对比、事件列表、数据展示
- **模式 E — 上下分栏**: 上方标题区 + 下方内容区（2-3 列），适合分层信息展示（如 Context OS 六层架构）
- **鼓励的高级布局**: 多层重叠（图像+遮罩+文字）、F 型阅读流、杂志式布局、对角线分隔线、重叠形状

## 5. Style Usage Rules

- **textStyle "title"**: 用于页面主标题（32-36px），primary 色，Liter + MiSans，字间距加宽
- **textStyle "subtitle"**: 用于副标题、章节描述（20-24px），secondary 色
- **textStyle "body"**: 用于正文内容（18px），text 色，行高 1.6，QuattrocentoSans + MiSans
- **textStyle "heading"**: 用于卡片标题、列表项标题（20-22px），text 色，加粗
- **textStyle "caption"**: 用于辅助文字、注释、页码（14px），secondary 色
- **textStyle "big_number"**: 用于大数字展示（48-56px），accent 色，Liter + MiSans
- **textStyle "chapter_number"**: 用于章节编号装饰（80px），primary 色，极低透明度（0.15），Liter
- **color "$primary"**: 用于标题、装饰线、章节编号、icon 填充、图表主系列色
- **color "$accent"**: 用于关键数据、KPI、重要标记、标题前色块、图表强调系列色
- **color "$secondary"**: 用于辅助文字、分隔线、次要信息、图表次要元素
- **color "$background"**: 用于页面背景
- **color "$text"**: 用于正文文字
- **color "$card"**: 用于卡片/容器背景
- **tableStyle "default"**: 深色表格，header 使用 primary 背景+白色文字，body 使用 card/background 交替，横向细线边框

## 6. Risk Prohibitions

- [ ] **禁止蓝/青色为主色**：AI/技术主题极易落入蓝/青色的窠臼，必须坚持使用紫罗兰（#5B5BD8）+ 暗金（#D4A843）的配色方案
- [ ] **禁止渐变背景/紫色渐变**：避免 AI 典型的蓝紫渐变，背景使用纯色深色（#0D0D12）
- [ ] **禁止圆角矩形**：保持技术产品的严谨感，卡片和容器使用直角（sharp corners）
- [ ] **禁止低质量阴影**：不使用大阴影或发光效果，保持极简克制
- [ ] **禁止正文字号低于 18px**：技术展示需要保证可读性，正文最小 18px，辅助文字最小 14px
- [ ] **禁止标题字号低于 28px**：页面标题最小 28px，封面标题最小 48px
- [ ] **禁止大数字字号低于 44px**：KPI/数据展示最小 44px
- [ ] **禁止内容页只有标题+几行文字**：每页必须有图表、架构图、数据、卡片等视觉支撑，信息密度至少为中等
- [ ] **禁止左右布局高度不对齐**：左右布局时两侧内容底部必须对齐，避免一侧到底另一侧空半页
- [ ] **禁止内容集中在顶部底部留白过多**：内容稀疏时确保内容区域在页面主体区域内垂直居中
- [ ] **禁止红绿黄橙等饱和色组合**：不使用交通灯配色，accent 色仅使用暗金一个
- [ ] **禁止长段落文字**：技术内容必须提炼为 bullet points、卡片、图表

## 7. Theme Definition

```yaml
theme:
  colors:
    primary: "#5B5BD8"
    secondary: "#8B8BA3"
    accent: "#D4A843"
    background: "#0D0D12"
    text: "#F0F0F5"
    card: "#18181F"
    success: "#3DB88F"
    danger: "#D85B5B"
  textStyles:
    title:
      fontSize: 36
      color: "$text"
      fontFamily: "Liter, MiSans"
      letterSpacing: 2
    subtitle:
      fontSize: 22
      color: "$secondary"
      fontFamily: "Liter, MiSans"
    body:
      fontSize: 18
      color: "$text"
      fontFamily: "QuattrocentoSans, MiSans"
      lineHeight: 1.6
    heading:
      fontSize: 20
      color: "$text"
      fontFamily: "Liter, MiSans"
    caption:
      fontSize: 14
      color: "$secondary"
      fontFamily: "QuattrocentoSans, MiSans"
    big_number:
      fontSize: 52
      color: "$accent"
      fontFamily: "Liter, MiSans"
      letterSpacing: 1
    chapter_number:
      fontSize: 80
      color: "$primary"
      fontFamily: "Liter, MiSans"
  tableStyles:
    default:
      fontSize: 16
      fontFamily: "QuattrocentoSans, MiSans"
      headerFill: "$primary"
      headerColor: "#FFFFFF"
      headerBold: true
      bodyFill: ["$card", "$background"]
      bodyColor: "$text"
      firstColumnBold: true
      border:
        style: solid
        width: 1
        color: "#2A2A35"
```
