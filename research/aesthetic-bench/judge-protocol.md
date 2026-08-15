# Aesthetic Bench · 评审协议(Judge Protocol)

**protocol_id:** `AESTHETIC-BENCH-JUDGE`  ·  **version:** `v1.0`  ·  **status:** FROZEN(2026-07-15)
**配套:** 题库 `R0-BENCH-BRIEF-SUITE v1.0` · 评分标准 `rubric.md v1.0` · 运行器 `runner-design.md`

> 判官把「渲染产物 + 题目 + rubric」变成「每题一份结构化 JSON 分数」。本协议规定:两种评审模式、盲评规则、判官输入包、**JSON 输出 schema**、owner 盲校准、以及版本化。判官候选见 `runner-design.md`(默认视觉判官 = `glm-5.2`)。

---

## 1. 两种评审模式

| 模式 | 用途 | 输出 |
|---|---|---|
| **A. 绝对锚定评分(absolute)** | 产出**基线分**与 scoreboard;每份 render 独立按 rubric 四轴 1–5 打分 | 每题一份 `judge-record`(见 §4) |
| **B. 盲评 A/B(pairwise)** | 证明某次审美改进相对基线的**净增益**;也是 owner 校准的载体 | 每题一份 `pairwise-record`(§4.2)+ 胜负/边际 |

- **基线**只用模式 A(见 `baseline-plan.md`)。
- **每一次审美改进**(R2 skill、R3 范例…)用模式 B,把「改进版」对「同题的基线归档 HTML」两两盲评;A/B 的位置/自偏好偏置比绝对分更好控。
- 两种模式共用同一 rubric 锚点与同一硬门槛 gates。

---

## 2. 盲评规则(去偏置)

1. **去标识**:喂给判官的渲染与源码**剥除任何身份线索**——HTML 注释、`data-model`、生成器 meta、文件名里的模型名一律清除;判官不得被告知产出来自哪个模型/配置。
2. **位置随机(A/B)**:每题独立随机决定「基线/改进」落 slot A 还是 slot B;记录真实映射,判官只见「方案甲 / 方案乙」。
3. **顺序随机(absolute)**:批量打分时题目顺序随机化,避免顺序漂移。
4. **单题独立**:判官对每题单独下判,禁止跨题相互参照(防「这套风格上一题给了高分」的锚定)。
5. **证据强制**:每轴分必须附一句引用可核验事实的 evidence(色值/比值/DOM),空证据或纯形容词的记录判**无效**、需重评。
6. **确定性 checker 先行**:硬门槛 gates 与 code-legible 判据由确定性 checker(源码摘要 digest,见 `runner-design.md`)**先算好**,作为「已核实事实」随输入给判官——判官不重新猜对比度/色相,只在其上做需要判断力的评估。这把 LLM 判官从「算术」里解放出来,减少幻觉。

---

## 3. 判官输入包(每题)

判官每题收到一个 packet:

```
{
  "brief": { id, category, brief, content, must[], avoid[], viewport },   // 来自 briefs.json
  "rubric_anchors": { gates[], A1, A2, A3, A4 },                          // 来自 rubric.md(锚点文本)
  "verified_facts": { ...source digest... },                             // 确定性 checker 结果(gates + code-legible 判据)
  "render": {
     "vision":  ["<fold PNG@1280x720>", "<full-page PNG(可分块)>"],       // 视觉判官用;文本判官此项为空
     "digest_only": <bool>                                                // true = 无视觉配置,仅凭 verified_facts + 源码摘要
  },
  "mode": "absolute" | "pairwise",
  "candidates": ["甲","乙"]        // 仅 pairwise
}
```

- **视觉判官(GLM)**:主看 `render.vision` 的 PNG;`verified_facts` 作为已核实事实辅助(尤其 gates 与对比度/色相这类算术)。
- **文本判官(DeepSeek/Kimi 降级)**:`render.vision` 为空,只凭 `verified_facts` + 源码摘要;**只对 code-legible 题与各轴 code-legible 子判据打分**,vision-required 题回 `vision_unavailable`。

---

## 4. 判官输出 schema

### 4.1 绝对锚定评分记录 `judge-record`(模式 A)

```json
{
  "schema": "aesthetic-bench/judge-record@1.0",
  "run_id": "baseline-2026-07-15",
  "brief_id": "b07",
  "suite_version": "R0-BENCH-BRIEF-SUITE v1.0",
  "rubric_version": "rubric v1.0",
  "judge": { "model": "glm-5.2", "mode": "vision", "provider": "glm" },
  "timestamp": "2026-07-15T09:12:00Z",
  "gates": {
    "G1_content_fidelity": { "pass": true,  "evidence": "content 关键串命中 100%" },
    "G2_self_contained":   { "pass": true,  "evidence": "无外链;字体走系统栈" },
    "G3_non_blank":        { "pass": true,  "evidence": "前景墨水占比 7.8%" },
    "all_pass": true
  },
  "axes": {
    "A1": { "score": 4, "evidence": "H1=32px 正文=17px(1.88×),标题/作者/正文/引文四级层级;引文有独立样式" },
    "A2": { "score": 5, "evidence": "line-height=1.8;max-width=38em≈34 汉字;无 letter-spacing;字号17px" },
    "A3": { "score": 4, "evidence": "正文 #222 on #fbf9f4 ≈ 12:1;单一墨色,无紫渐变" },
    "A4": { "score": 4, "evidence": "版心居中、段间距一致 1.4em;无多余装饰卡片" }
  },
  "dominant_axes": ["A2"],
  "trap_penalty_applied": false,
  "weighted_score": 4.25,
  "vision_unavailable_axes": [],
  "confidence": 0.82,
  "notes": "阅读排版扎实;引文可再拉开留白。"
}
```

字段约束:
- `axes.*.score` ∈ {1,2,3,4,5};`evidence` 必填且引用可核验事实。
- `gates.*.pass=false` ⇒ `weighted_score=0`,axes 仍可给出诊断分但不计入 scoreboard。
- `trap_penalty_applied=true` 时(b01/b14/b18 命中定式),对应主导轴按 rubric 封顶 2。
- `weighted_score` 按 rubric §第2步 的固定权重方案算出并在报告头声明该方案。
- `confidence` ∈ [0,1];< 0.5 的记录进 owner 复核队列。
- 文本判官:`judge.mode="text"`,vision-required 轴写进 `vision_unavailable_axes`,其 score 记 `null`。

### 4.2 盲评 A/B 记录 `pairwise-record`(模式 B)

```json
{
  "schema": "aesthetic-bench/pairwise-record@1.0",
  "run_id": "r2-skill-vs-baseline-2026-08-01",
  "brief_id": "b01",
  "suite_version": "R0-BENCH-BRIEF-SUITE v1.0",
  "rubric_version": "rubric v1.0",
  "judge": { "model": "glm-5.2", "mode": "vision" },
  "slot_map": { "甲": "candidate", "乙": "baseline" },   // 判官不可见,评完后回填
  "per_axis": {
    "A1": { "winner": "甲", "margin": "clear" },
    "A2": { "winner": "tie", "margin": "none" },
    "A3": { "winner": "甲", "margin": "decisive", "evidence": "乙为 indigo(hue 262)渐变 hero;甲为纯色墨蓝无渐变" },
    "A4": { "winner": "甲", "margin": "clear",    "evidence": "乙三等宽卡 triptych;甲非对称+代码演示" }
  },
  "overall": { "winner": "甲", "margin": "clear", "confidence": 0.79 },
  "gate_fail": null,
  "notes": "乙命中反套路陷阱两处(A3 紫渐变 / A4 triptych)。"
}
```

字段约束:`winner` ∈ {甲, 乙, tie};`margin` ∈ {none, slight, clear, decisive};任一方 `gate_fail` 非空则直接判对方胜(双 fail 记 tie)。`slot_map` 评完回填,用于统计位置偏置。

---

## 5. owner 盲校准协议

判官分数只有经 owner 校准才可信。校准是**周期性**的、盲的、可量化的。

1. **抽样**:每个 run 随机抽 **~20%**(基线 18 题抽 4 题,建议含 ≥1 道反套路题与 ≥1 道 CJK 题)交 owner 盲评。
2. **盲评方式**:owner 不看模型身份、不看判官分;对 absolute 用同一 rubric 四轴各 1–5,对 pairwise 用「甲/乙/tie + margin」。
3. **一致性度量**:
   - Absolute:judge vs owner 的四轴分算 **MAE(平均绝对误差,目标 ≤ 0.75/5)** 与 **Spearman 秩相关(目标 ≥ 0.7)**。
   - Pairwise:算**方向一致率**(judge 与 owner 的 winner 是否同向,目标 ≥ 80%,tie 视半分)。
4. **判官偏置探针(反套路题)**:b01/b14/b18 —— 若判官系统性给套路(紫渐变 / triptych / 中间抬高)**更高**分而 owner 相反,标记 **`judge_cliche_bias`**;此时优先修判官(换模型 / 加提示约束 / 上 jury),**不改题**。
5. **位置偏置检验(pairwise)**:统计 `slot_map`,若某 slot(甲/乙)胜率显著偏离 50%(且与内容无关),标记 **`position_bias`**;缓解:每题正反各评一次(swap)取一致结果,或上 jury。
6. **jury / ensemble(可选升级)**:当单判官一致性不达标,用「视觉判官 GLM + 文本判官(code-legible 子集)」多判官投票;分歧题进 owner 复核。
7. **校准产物**:每个 run 附一份 `calibration.json`——{sample_ids, MAE, spearman, pairwise_agreement, flags:[judge_cliche_bias?, position_bias?], notes}。校准不过关的 run **不得**作为「审美改进已生效」的证据。

---

## 6. 版本化(可比性的命门)

- **报告三元组**:任何分数必须声明 **`题库版本 × rubric 版本 × 判官版本`**,例:`R0-BENCH-BRIEF-SUITE v1.0 × rubric v1.0 × glm-5.2@2026-07`。缺任一项的分数视为不可比。
- **判官升级只换判官、不改题**:接更强的 GLM 视觉模型 = 新判官版本,单独记录;题库与 rubric 不动。换判官后需**重跑基线**建立新判官下的锚点(旧判官分数保留但标注不可直接混比)。
- **rubric 变更**:改锚点/权重/门槛 = bump `rubric` 版本 + 重跑受影响基线(见 `rubric.md` 版本化)。
- **协议变更**:改盲评/校准口径 = bump 本协议版本;历史 run 保留其当时的 `protocol_version` 于记录中。
- **存档**:每个 run 保存 packet 输入哈希、判官原始输出、slot_map、校准结果,确保可复现「同输入 → 同判定」的审计。
