# Aesthetic Bench · R0 章程(Charter)

> VonishAgent「审美研究计划」的记分牌(scoreboard)。本目录 = 一套冻结题库 + 一套锚定评分标准 + 一套评审协议 + 一套运行器设计 + 一份基线计划。所有后续的审美改进都用这一套、且只用这一套来量分。

---

## 1. 北极星(North Star)

把「审美」翻译成三种**机器可消费的资产**,并用**唯一一块记分牌**给它们打分:

| 资产 | 中文 | 形态 | 归属阶段 |
|---|---|---|---|
| **computable rules** | 可计算规则 | 可加载的审美 skill(数值化、可检查的设计规则) | R2 |
| **retrievable exemplars** | 可检索范例 | 好设计的范例库(检索增强设计) | R3 |
| **runnable checkers** | 可运行检查器 | 确定性代码(对比度/色相/行高/DOM 定式检测) | R1 |
| **one scoreboard** | 唯一记分牌 | 本目录:题库 × rubric × 判官,分数可跨版本比较 | **R0(本工作流)** |

核心纪律:凡规则与量表**必须可执行**——数字、公式、可检查的判据、锚定的等级描述。裸词(「harmonious」「breathing room」「premium feel」「high-end」)一律禁止,除非当场被操作化成可核验的判据。

**为什么先建记分牌?** 没有记分牌,「规则/范例/检查器」三种资产谁都无法证明自己有用。R0 先把「怎么量分」冻结下来,后面每一步改进都能给出「相对基线 +X」的可比数字,而不是各说各话的观感。

---

## 2. Owner 已定的四个决策(本阶段不再重开)

1. **首攻介质 = 网页**:自包含单文件 HTML(内联 CSS/JS,无 CDN / 无外链字体 / 无远程图片),在 **1280×720** 设计画布上渲染,期望 responsive。CJK-heavy 内容是一等公民。
2. **判官 = LLM 判官 + owner 抽查盲校准**:机器判官批量打分,owner 盲评一个随机子集做校准锚点(见 `judge-protocol.md`)。
3. **来源 = 广纳**:理论 + 案例 + 实践都要;不做单一学派。
4. **本阶段排除竞品逆向**:不把竞品输出当参考图做 reconstruction(那测的是「复刻」不是「判断力」)。题库全部是开放式命题、无参考图。

生产判官的现实约束(直接塑形了设计):生产模型里 **DeepSeek/Kimi 存在无视觉/文本判官场景**,而店里已在用的 **Zhipu/GLM(`glm-5.2`,`supports_vision=True`)是天然视觉判官**。因此题库每题都标注 **code-legible(源码可判)** vs **vision-required(需看像素)**,rubric 每轴都给**文本判官降级说明**。

---

## 3. 阶段地图 R0 → R4

| 阶段 | 名称 | 产出 | 状态 |
|---|---|---|---|
| **R0** | 记分牌设计 + 基线计划 | 本目录 6 份交付物 | **本工作流** |
| **R1** | 可运行检查器 + 运行器 | 落地 `runner-design.md` 的渲染+判官管线;实现确定性 checkers;**跑出真实 R0 基线分** | 待建(见 `baseline-plan.md`) |
| **R2** | 可计算规则(skill) | 把可执行设计规则蒸馏成可加载的审美 skill 包;在冻结题库上 A/B 相对基线的增益 | 待建 |
| **R3** | 可检索范例 | 建范例库 + 检索增强接入设计 agent;量测 lift | 待建 |
| **R4** | 整合 + 持续评测 | 规则+范例+检查器合流进生产设计 agent;记分牌上做回归;判别力体检;必要时评估 v2.0 题库 | 待建 |

> R1–R4 是本计划的推进序,owner 可调整。不变的是:**每个阶段都在同一块 R0 记分牌上量分**。

---

## 4. 一次 bench run 的端到端流程(scoreboard 如何运转)

```
                      ┌─────────────────────────────────────────────────┐
  briefs.json (18题,冻结) ─┐                                             │
                          ▼                                              │
  ①  被测设计 agent ── 对每题产出一份自包含 HTML ────────► runs/<name>/<bid>.html
      (system=某配置, 逐字使用 content, 单文件)                          │
                          │                                              │
  ②  运行器渲染 ── Headless Chromium @1280×720 ──► 首屏 PNG + 整页 PNG    │
      (runner-design.md)  │        └── 同时跑确定性 checkers ──► 源码摘要 digest
                          │                                              │
  ③  判官打分 ── 视觉判官(GLM)看 PNG / 文本判官看 digest ──► 每题 JSON   │
      (judge-protocol.md) │   先过硬门槛 gates,再按 rubric 四轴 1-5 打分  │
                          ▼                                              │
  ④  记分牌汇总 ── 四轴加权 + 每题分 + 不确定度 ──► scores/*.json ────────┘
                          │
  ⑤  owner 盲校准 ── 随机抽 ~20% 盲评,与判官比对 ──► 判官可信度 + 偏置报告
```

- **绝对锚定评分**(每份 render 独立按四轴 1-5 打分)→ 用来产出基线分与 scoreboard。
- **盲评 A/B**(改进版 vs 基线,同题、乱序、去标识)→ 用来证明某次审美改进的净增益,并用于 owner 校准。
- 报告一律标注组合:**题库版本 × rubric 版本 × 判官版本**(如 `R0-BENCH-BRIEF-SUITE v1.0 × rubric v1.0 × glm-5.2`),否则分数不可比。

---

## 5. 术语表(全目录统一,勿改口径)

| 术语 | 含义 |
|---|---|
| **题库 / BENCH BRIEF SUITE** | 18 题,`briefs.json`,`suite_id=R0-BENCH-BRIEF-SUITE`,冻结 `v1.0`,id `b01`–`b18` |
| **硬门槛 / gates** | 评分前的 pass/fail 合规检查(逐字用 content、单文件自包含、非空白渲染)。任一 fail = 该题 0 分/判负 |
| **四轴 / rubric axes** | A1 信息层级与信息架构 · A2 排版工艺 · A3 色彩与对比系统 · A4 版面构图与一致性 |
| **code-legible** | 判据可从 HTML+CSS 源码判定(色值/渐变/字体族/行高/字号/标题层级/DOM 定式) |
| **vision-required** | 判据需看渲染像素(光学平衡/构图/表面分层/图表 gestalt) |
| **视觉判官** | `glm-5.2`(GLM,支持图像输入);看渲染 PNG |
| **文本判官** | DeepSeek(`deepseek-v4-pro`,无视觉)/ Kimi(`kimi-k2-7`,有视觉但用于文本降级);看**源码摘要 digest** |
| **源码摘要 / source digest** | 确定性 checkers 从 HTML+CSS 抽出的结构化事实(见 `runner-design.md`) |
| **基线 / baseline** | 当前设计 agent、**不加载任何审美 skill** 时的 18 题产出与分数(见 `baseline-plan.md`) |
| **反套路陷阱 / anti-cliché trap** | b01 / b14 / b18,把 AI-slop 定式(紫渐变 hero、三等宽卡 triptych、定价中间抬高)设计成「会输的选择」,兼作判官偏置探针 |

统一数值口径(题库、rubric、判官三处必须一致):
- 正文对比度 **≥ 4.5:1**;大字号(≥24px 或 ≥18.66px 加粗)**≥ 3:1**(WCAG AA)。
- CJK 正文行高 **≥ 1.7**(长文阅读 1.7–1.9);CJK 正文字号 **≥ 15px**。
- CJK 单行 **≤ 40 汉字**(长文阅读 28–38 字);Latin 阅读 measure **60–75 字符**。
- H1 **≥ 1.6× 正文**;字号阶梯 **≥ 3 级**。
- 间距对齐网格 **4 / 8px** 体系。
- 紫/靛/violet 禁用色相 **HSL hue 250–290**。

---

## 6. 文件索引

| 文件 | 内容 |
|---|---|
| `README.md` | 本章程:北极星、四决策、R0–R4、bench run 流程、术语、索引 |
| `briefs.json` | 18 题冻结题库(`R0-BENCH-BRIEF-SUITE v1.0`)+ 覆盖矩阵 + 冻结/轮换政策 |
| `rubric.md` | 四轴锚定量表(A1–A4,各 1–5)+ 硬门槛 + 每轴文本判官降级说明 + 每题主导轴映射 |
| `judge-protocol.md` | 盲评 A/B 协议 + 判官 JSON 输出 schema + owner 校准协议 + rubric/判官版本化 |
| `runner-design.md` | 渲染管线 + 视觉判官推荐(GLM)+ 源码摘要降级规范 + 成本估算 +(明确标注的)未验证假设 |
| `baseline-plan.md` | 如何产出 R0 基线:18 题跑当前设计 agent(不加审美 skill)→ 归档 `runs/baseline/` → 待运行器就绪后评分 |
| `runs/baseline/` | 基线产物归档目录(HTML / 渲染 PNG / 分数 JSON / manifest,待 R1 填充) |

---

## 7. 给下游 agent 的交接要点

- **题库已冻结**:R1 起改题就是破坏历史基线。要扩题只能新增 `b19+`(见 `briefs.json → rotation_policy`)。
- **must/avoid = checkers 的规格**:R1 实现确定性 checkers 时,直接把每题 must/avoid 里的数值判据(对比度/色相/行高/DOM 定式)编码成检测函数,输出进 `runner-design.md` 定义的 source digest。
- **无视觉配置只汇总 code-legible 子集**:文本判官不得给 vision-required 题打「假分」;scoreboard 要显式分列。
- **反套路题是判官探针**:若判官在 b01/b14/b18 上偏爱套路,先修判官,别改题。
- **未验证假设见 `runner-design.md` 顶部**:渲染用的 headless Chromium、GLM 视觉模型的确切 wire id、CJK 字体在渲染主机的可用性、真实计费价格——这些**必须先验证再落地 R1**。
