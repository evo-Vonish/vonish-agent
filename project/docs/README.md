# VonishAgent 研究技能体系文档

## 目录说明

本目录包含三个升级后的 Kimi Skill，构成了 VonishAgent 的核心研究、写作和决策能力框架。这些文件从 Kimi 的托管 Skill 目录复制并经过系统性升级，以支持专业 Research AI 系统的开发。

---

## 文件结构

```
docs/
├── README.md                          # 本说明文档
├── deep-research-swarm/
│   └── SKILL.md                       # 多智能体深度研究编排技能（已升级）
├── report-writing/
│   ├── SKILL.md                       # 报告写作主技能（已升级）
│   ├── outline.md                     # 大纲设计参考
│   ├── content.md                     # 内容写作参考（已升级：新增风格矩阵）
│   ├── review.md                      # 审校流水线参考（已升级：新增质量评分表）
│   ├── citation.md                    # 引用管理参考
│   ├── docx-format.md                 # [新增] DOCX 专业文档格式规范
│   └── styles/
│       ├── _template.md               # 风格模板
│       ├── consulting.md              # 咨询报告风格
│       ├── industry-research.md       # 行业研究报告风格
│       ├── policy-brief.md            # 政策简报风格
│       ├── technical.md               # 技术报告风格
│       ├── popular.md                 # [新增] 通俗/大众版风格
│       ├── academic.md              # [新增] 学术报告风格
│       └── task-brief.md              # [新增] 任务书/实施计划风格
└── research-advisor/
    ├── SKILL.md                       # 科研决策顾问技能（已升级：新增 Research AI 桥接）
    ├── LICENSE.txt                    # Apache-2.0 许可证
    └── references/
        ├── 01-intuition-pumps.md       # 技能1：直觉泵
        ├── 02-risk-assessment.md       # 技能2：风险评估
        ├── 03-optimization-function.md # 技能3：优化函数
        ├── 04-parameter-strategy.md    # 技能4：参数策略
        ├── 05-decision-tree.md         # 技能5：决策树
        ├── 06-adversity-planning.md    # 技能6：逆境应对
        ├── 07-problem-inversion.md     # 技能7：问题反转
        ├── 08-integration-synthesis.md # 技能8：整合综合
        └── 09-meta-framework.md        # 技能9：元框架
```

---

## 三个 Skill 的职责分工

### 1. deep-research-swarm — 深度研究编排

**作用**：将用户查询转化为多维度、多智能体、证据驱动的深度研究流程。

**核心流程**：
- Phase 0：意图路由（4 条路线：宽域搜索、聚焦搜索、纯文件、文件增强）
- Phase F：文件摄入与深度分析（多模态理解：文本、图片、表格、结构化数据）
- Phase 1-1W：全景扫描 → 多智能体宽域探索
- Phase 2：维度分解（≥10 个维度，确保覆盖全面）
- Phase 3：并行深度研究（每维度 ≥20 次搜索，分层证据压缩）
- Phase 4：交叉验证（四级置信度 + 冲突区域 + 缺口类型学）
- Phase 5：定向验证（解决冲突，补搜缺口）
- Phase 6：洞察提取（跨维度综合，最少 5 个洞察）
- Phase 7：移交写作技能（传递风格参数）

**本次升级新增能力**：
| 能力 | 说明 | 解决的用户问题 |
|------|------|------------|
| 任务复杂度评估 | 多信号评分模型（7 个信号，加权计分） | 如何判断任务复杂度？ |
| 搜索计划展示策略 | 根据复杂度决定是否展示、展示多详细 | 搜索计划何时展示？ |
| 模糊问题扩维 | 将单句查询自动扩展为 3-5 个研究维度 | 如何处理模糊输入？ |
| 收敛检测 | 四种停止条件（信息收敛、覆盖阈值、需求覆盖、安全上限） | 搜索量如何自适应？ |
| 双层阶段性总结 | 内部研究状态 + 用户可见进度汇报 | 有效的阶段性总结？ |
| 分层证据压缩 | 原始网页 → 结构化摘要 → 证据卡 → 发现卡 | 搜索结果怎么压缩不丢信息？ |
| 缺口类型学 | 7 种缺口分类（维度、证据、时间、来源、数据、验证、用户需求） | 如何发现研究缺口？ |
| 冲突分级处理 | 5 级冲突类型 × 对应解决协议 | 如何处理来源冲突？ |
| 风格参数传递 | audience / depth / tone / format 传递至写作阶段 | 报告风格如何控制？ |

---

### 2. report-writing — 报告写作流水线

**作用**：将研究产物（维度文件、交叉验证、洞察）组装为专业报告。

**核心流程**：
- Stage 1：大纲设计（需求分析 → 结构设计 → 研究产物分析 → 内容规划）
- Stage 2：内容创作（按章节并行写作，风格内联，证据驱动）
- Stage 3：审校流水线（章节编辑 → 跨章过渡 → 首尾审校）
- Stage 4：组装交付（合并 → 去重引用 → 格式转换 → DOCX 输出）

**本次升级新增能力**：
| 能力 | 说明 | 解决的用户问题 |
|------|------|------------|
| 7 种写作风格 | 行业研究 / 咨询 / 政策简报 / 技术 / 通俗 / 学术 / 任务书 | 报告风格如何控制？ |
| 风格选择矩阵 | 用户请求 → 风格文件映射表 | 自动匹配风格 |
| DOCX 格式规范 | 完整文档排版标准：字体、字号、行距、页边距、表格、图表 | DOCX 专业标准？ |
| 质量评分检查表 | 内容/格式/风格三维度 20 项检查 | 如何判断报告质量？ |

---

### 3. research-advisor — 科研决策顾问

**作用**：为科研人员（或研究系统设计者）提供系统化的选题、风险评估和决策支持。

**核心框架（9 项技能）**：
1. 直觉泵 — 产生高质量研究想法
2. 风险评估 — 识别和管理项目风险
3. 优化函数 — 定义成功指标
4. 参数策略 — 固定 vs 浮动决策
5. 决策树导航 — 执行与战略切换
6. 逆境应对 — 将危机转化为机遇
7. 问题反转 — 绕过障碍的策略
8. 整合综合 — 项目计划与沟通材料
9. 元框架 — 完整工作流编排

**本次升级新增能力**：
| 能力 | 说明 | 应用场景 |
|------|------|--------|
| Research AI 桥接表 | 将 9 项技能映射到 deep-research-swarm 和 report-writing 的对应模块 | 评估或设计研究型 AI 系统 |
| 跨技能引用表 | 用户场景 → 推荐技能 → 触发关键词 | 引导用户至正确的专业工具 |

---

## 使用关系图

```
┌─────────────────────────────────────────────────────────────┐
│                     用户输入                                  │
│  (一句话 / 任务书 / 附件 / 复杂查询)                           │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              deep-research-swarm (Phase 0)                  │
│         任务复杂度评估 → 路由选择 → 计划展示决策              │
└───────────────────────┬─────────────────────────────────────┘
                        │
        ┌───────────────┼───────────────┐
        ▼               ▼               ▼
   ┌─────────┐    ┌─────────┐    ┌─────────┐
   │ Route A │    │ Route B │    │Route C/D│
   │ 宽域搜索 │    │ 聚焦搜索 │    │ 文件研究 │
   └────┬────┘    └────┬────┘    └────┬────┘
        │               │               │
        ▼               ▼               ▼
   多智能体探索      维度深度研究      文件分析+补搜
   (Phase 1W)       (Phase 3)        (Phase 3-F)
        │               │               │
        └───────────────┼───────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│         交叉验证 + 缺口检测 + 冲突解决 (Phase 4-5)          │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              洞察提取 (Phase 6)                             │
│         跨维度综合 → 非显性洞察 → 战略机会                   │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              report-writing (Stage 1-4)                     │
│    大纲设计 → 内容创作 → 审校 → 组装 → DOCX 输出            │
│    (风格选择矩阵 + DOCX 格式规范 + 质量评分表)               │
└─────────────────────────────────────────────────────────────┘
```

---

## 与 VonishAgent 项目的对应关系

| VonishAgent 模块 | 对应 Skill | 对应文件 |
|------------------|-----------|---------|
| 搜索计划生成器 | deep-research-swarm Phase 0 | `deep-research-swarm/SKILL.md` |
| 附件理解器 | deep-research-swarm Phase F | `deep-research-swarm/SKILL.md` |
| 模糊问题扩维器 | deep-research-swarm Phase 1 | `deep-research-swarm/SKILL.md` |
| 搜索量控制器 | deep-research-swarm Inter-Phase | `deep-research-swarm/SKILL.md` |
| 证据压缩引擎 | deep-research-swarm Phase 3 | `deep-research-swarm/SKILL.md` |
| 缺口检测器 | deep-research-swarm Phase 4 | `deep-research-swarm/SKILL.md` |
| 冲突解决器 | deep-research-swarm Phase 4-5 | `deep-research-swarm/SKILL.md` |
| 报告大纲生成器 | report-writing Stage 1 | `report-writing/outline.md` |
| 章节写作器 | report-writing Stage 2 | `report-writing/content.md` |
| 审校引擎 | report-writing Stage 3 | `report-writing/review.md` |
| DOCX 生成器 | report-writing Stage 4 | `report-writing/docx-format.md` |
| 风格控制器 | report-writing content.md + styles/ | `report-writing/styles/*.md` |
| 质量评估器 | report-writing review.md | `report-writing/review.md` |
| 研究系统评估框架 | research-advisor 桥接表 | `research-advisor/SKILL.md` |

---

## 来源与许可证

- **来源**：这些文件从 `C:\Users\19808\AppData\Roaming\kimi-desktop\daimon-share\daimon\skills\` 复制并升级
- **原始许可证**：`research-advisor` 基于 Apache-2.0（原始来源：Anthropics knowledge-work-plugins）
- `deep-research-swarm` 和 `report-writing` 为 Kimi 官方内置技能
- **修改记录**：所有升级内容已在本次对话中说明，通过 Edit/Write 工具写入原文件后再复制到本目录

---

## 维护建议

1. **本目录是参考文档**：这些文件是 Skill 的规范文档，不是可执行代码。VonishAgent 的系统 prompt 和模块设计应基于这些规范。
2. **升级同步**：如果 Kimi 官方更新这些 Skill，应重新读取并比对差异，决定是否合并。
3. **自定义扩展**：可以在 `report-writing/styles/` 下新增风格文件，或在 `deep-research-swarm` 中增加新的路由或 Phase。
4. **版本标记**：建议在修改时添加版本注释，例如 `<!-- VonishAgent v1.1: added XXX -->`。

---

*文档生成时间：2026-06-28*
