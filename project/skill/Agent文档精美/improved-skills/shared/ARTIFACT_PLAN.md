# Artifact Plan 规范

## 设计哲学

用户说"给我一套报告+PPT+表格"时，三份东西不能各唱各的调。

Artifact Plan 是一个跨格式的**统一元模型**，在动手创建任何文件之前，先生成这个计划，
然后各格式的Skill只负责把计划翻译成各自的格式。

---

## 1. Artifact Plan 结构

```yaml
artifact_plan:
  version: "1.0"
  
  # === 项目元信息 ===
  project:
    title: "项目标题"
    description: "一句话描述"
    language: "zh"  # zh / en / mixed
    audience: "business"  # business / academic / investor / student / general
    
  # === 输出格式清单 ===
  outputs:
    - format: "docx"
      purpose: "详细报告全文"
      priority: "primary"  # primary / secondary / optional
      required: true
      
    - format: "pptx"
      purpose: "路演演示"
      priority: "primary"
      required: true
      
    - format: "xlsx"
      purpose: "数据表格与图表"
      priority: "secondary"
      required: false
      
  # === 内容大纲 ===
  content:
    title: "报告主标题"
    subtitle: "副标题"
    
    sections:
      - id: "executive_summary"
        title: "执行摘要"
        formats: ["docx", "pptx"]
        key_points: 3
        
      - id: "market_analysis"
        title: "市场分析"
        formats: ["docx", "pptx", "xlsx"]
        key_points: 5
        data_sources: ["行业报告", "公司财报"]
        
      - id: "financial_forecast"
        title: "财务预测"
        formats: ["docx", "pptx", "xlsx"]
        key_points: 4
        charts_required: ["bar", "line"]
        
  # === 视觉规范 ===
  visual:
    density: "medium"  # low / medium / high
    visual_system: "professional editorial system"  # describe, do not name a canned palette
    cover_style: "hero_photo_or_line_shape_system"  # hero_photo / generated_visual / line_shape_system
    background_policy: "no_plain_solid_backgrounds"
    font_policy: "designed"  # designed/plain/default_if_requested
    image_direction: "generated hero visuals first; real photos when factual context matters"
    line_shape_language: "frames, dividers, masks, connectors, grid rhythm"
    bookends:
      required: true
      opening: "cover"
      closing: "closing_summary"
      coordination: "same visual system, different composition"
    visual_assets:
      prefer_generated: true
      use_search_when: "real-world/licensed photo is required"
    
  # === 验证要求 ===
  validation:
    require_sources: true
    require_charts: true
    require_visual_review: true
    formula_audit: true  # xlsx特有
    
  # === 召回检查点 ===
  recall_checkpoints:
    - stage: "before_writing"
      items: ["user_requirements", "research_data", "outline"]
      
    - stage: "before_chart_generation"
      items: ["raw_data", "units", "chart_type_preferences"]
      
    - stage: "before_delivery"
      items: ["original_request", "artifact_plan", "validation_results"]
```

---

## 2. Artifact Plan 生成流程

```
用户请求
  → 解析需求（格式、受众、场景）
    → 定义visual system（字体气质 + 图片方向 + 线条/形状语言 + density + cover_style）
      → 定义content sections（每section标注输出格式）
        → 生成完整Artifact Plan YAML
          → 用户确认（可选）
            → 各格式Skill按Plan执行
```

---

## 3. Format Skill 如何读取 Artifact Plan

每个格式的Skill在执行前必须：

1. **读取Artifact Plan**（如果存在）
2. **筛选自己的sections** — 只处理 `formats` 包含自己格式的section
3. **遵循visual规范** — 使用plan中定义的视觉系统、cover_style、图片方向、线条/形状语言
4. **在validation gate中检查** — 验证plan中require_xxx为true的项

### 读取示例（DOCX）

```
1. 读取 artifact_plan.yaml
2. 筛选 sections where formats contains "docx"
   → executive_summary, market_analysis, financial_forecast
3. 使用 visual.visual_system 组织字体层级、图片方向和线条/形状语言
4. 使用 visual.cover_style 设计封面
5. 为 market_analysis 和 financial_forecast 插入图表
6. 验证: require_sources=true → 确保有来源引用
7. 验证: require_charts=true → 确保图表已生成
```

### 读取示例（PPTX）

```
1. 读取 artifact_plan.yaml
2. 筛选 sections where formats contains "pptx"
   → executive_summary, market_analysis, financial_forecast
3. 使用 visual.density="medium" 控制信息密度
4. 每页一个section，图表/照片/线条形状优先于纯文字
5. 验证: require_visual_review=true → 截图检查，确认无纯色平板背景
```

### 读取示例（XLSX）

```
1. 读取 artifact_plan.yaml
2. 筛选 sections where formats contains "xlsx"
   → market_analysis, financial_forecast
3. 创建对应数据表
4. 生成 charts_required: ["bar", "line"]
5. 验证: formula_audit=true → 运行recheck
6. 验证: require_sources=true → Sources工作表
```

---

## 4. 单格式任务的Artifact Plan

即使只生成一个格式，也建议生成简化的Artifact Plan：

```yaml
artifact_plan:
  version: "1.0"
  project:
    title: "月度销售报告"
    language: "zh"
    audience: "business"
  outputs:
    - format: "xlsx"
      purpose: "销售数据分析"
      priority: "primary"
      required: true
  content:
    title: "2025年6月销售报告"
    sections:
      - id: "sales_overview"
        title: "销售概览"
        formats: ["xlsx"]
        key_points: 3
  visual:
    density: "medium"
    visual_system: "professional report system with designed typography and restrained visual structure"
  validation:
    require_sources: false
    require_charts: true
    formula_audit: true
```

---

## 5. 跨格式一致性保障

当多个格式从同一个Artifact Plan生成时，确保一致性：

| 维度 | 一致性检查 |
|------|------------|
| 视觉系统 | 所有格式使用同一视觉语言，而不是机械套同一配色名 |
| 字体 | 所有格式使用明确设计字体栈，不使用默认字体，除非用户要求 |
| 首尾页 | DOCX/PPTX都有协调的起始页和末尾页 |
| 标题 | DOCX/PPT/PDF标题完全一致 |
| 数据 | XLSX中的数据与DOCX/PPTX中的数据一致 |
| 来源 | 所有格式引用相同的来源 |
| 图表 | 同一数据在不同格式中图表类型一致 |

---

## 6. 快速生成模板

### 场景1: 融资路演套装

```yaml
project:
  title: "A轮融资路演"
  audience: "investor"
outputs:
  - { format: "pptx", priority: "primary", required: true }
  - { format: "xlsx", priority: "primary", required: true }
  - { format: "docx", priority: "secondary", required: false }
visual:
  density: "medium"
  visual_system: "investor-grade editorial deck/report system with strong cover visual"
  cover_style: "hero"
validation:
  require_sources: true
  require_charts: true
  require_visual_review: true
```

### 场景2: 学术研究套装

```yaml
project:
  title: "论文研究报告"
  audience: "academic"
outputs:
  - { format: "docx", priority: "primary", required: true }
  - { format: "pdf", priority: "primary", required: true }
  - { format: "xlsx", priority: "secondary", required: false }
visual:
  density: "high"
  visual_system: "academic but deliberately typeset, with diagrams or evidence figures where useful"
  cover_style: "line_shape_system"
validation:
  require_sources: true
  require_charts: false
  require_visual_review: false
```

### 场景3: 企业年度总结

```yaml
project:
  title: "2025年度总结报告"
  audience: "business"
outputs:
  - { format: "docx", priority: "primary", required: true }
  - { format: "pptx", priority: "primary", required: true }
  - { format: "xlsx", priority: "primary", required: true }
visual:
  density: "medium"
  visual_system: "annual-review editorial system with photo/diagram moments and clear data hierarchy"
  cover_style: "hero_photo_or_line_shape_system"
validation:
  require_sources: true
  require_charts: true
  require_visual_review: true
```
