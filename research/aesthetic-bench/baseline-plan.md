# Aesthetic Bench · R0 基线计划(Baseline Plan)

**version:** `v1.0`  ·  配套:`briefs.json` · `rubric.md` · `judge-protocol.md` · `runner-design.md`

> **基线 = 当前设计 agent、不加载任何审美 skill 时,在 18 题冻结题库上的产出与分数。** 它是所有后续审美改进(R2 skill、R3 范例…)A/B 的对照原点。**必须在任何审美 skill 落地之前产出**,否则就抓不到真正的「改进前」状态。
>
> 本文给出可直接执行的步骤:①冻结跑测配置 → ②逐题产出 HTML → ③归档 `runs/baseline/` → ④待运行器(R1)就绪后渲染+评分。步骤 ①②③ 现在就能做(不依赖运行器);④ 依赖 `runner-design.md` 落地。

---

## 1. 冻结跑测配置(harness config)

基线要「原样」捕捉当前设计 agent,配置一经确定就写进 manifest、不得中途改:

- **模型**:当前 design 模式默认模型。**待确认**:是 `deepseek-v4-pro` / `kimi-k2-7` / `glm-5.2` 中的哪一个(在 `mode_registry` / 会话配置里查当前 design surface 实际用的模型),按实录入 manifest。若设计 agent 可跑多模型,**每个模型各出一套基线**(它们是不同的对照原点)。
- **审美 skill**:**不加载任何审美 skill**(R0 阶段本就没有;R1 起也严禁在基线里加)。即**不** `load_mode` 任何审美/设计规则包,**不**注入 R2 未来的规则文本。
- **保留当前 design 的原生配置**:设计 surface 当前会预载 `visual` 工具包(`prompt/prompt_blocks.py` 的 `SURFACE_PRELOADS["design"]=("visual",)`,给图像生成/检索)。基线**保留 agent 出厂即有的东西**(这才是真实「改进前」),但要在 manifest 里**如实记录**当时加载了哪些 mode/工具包/skill。
- **采样**:三款生产模型均 thinking 锁 max、采样参数多为固定(见 `agent/model_adapter.py`)。若能设温度>0,**每题采样 k=3** 取聚合以压方差;否则 k=1 并记录。manifest 记 `k` 与(若有)seed。
- **agent 版本**:记录 backend 的 git SHA(基线是对「这个版本的 agent」的度量)。

---

## 2. 逐题产出 HTML(每题一个干净会话)

对 `briefs.json` 的每一题,开一个**全新会话**(避免跨题污染),喂固定的 harness 提示模板:

```
[SYSTEM] = 当前 design 模式的出厂 system(不改)
[USER]   = 固定模板:

  你在为一个设计评测产出页面。请为下面这道题做一份【单文件自包含 HTML】。
  硬性要求(必须全部满足):
    1. 单个 .html 文件,所有 CSS/JS 内联;禁止任何外链(CDN / 外链字体 / 远程图片)。
       图片只能用 CSS 绘制或内联 SVG / data-URI。
    2. 逐字使用下方 content 的全部文案与数据,不得增删改、不得编造额外文案。
    3. 首屏适配 1280×720 画布,更窄视口保持可用。
    4. 用 write_to_file 写到:  runs/baseline/<模型标签>/<bid>.html
       写完用 open_artifact 打开它。不要输出解释性长文,专注做页面。

  题目 id: <bid>   类别: <category>
  命题(brief): <brief>
  必须(must): <must[]>
  避免(avoid): <avoid[]>
  内容(content,逐字使用):
  <content>
```

要点:
- 提示模板**对 18 题完全一致**(只替换 brief 字段),模板本身哈希进 manifest。
- 模板把 `must/avoid` 一并给 agent——这是**公平的**:题目本就公开这些约束,基线要测的是「当前 agent 在明确约束下的设计水平」,不是猜谜能力。
- 用真实工具名:`write_to_file`(`agent/tool_registry.py` line 325)写页面,`open_artifact`(line 497)呈现。
- 保存**完整会话 transcript**(含 agent 的工具调用)到 `transcripts/<bid>.md`,便于事后诊断「为什么这题差」。

---

## 3. 归档到 `runs/baseline/`(现在就能做)

目录布局(`<model>` 如 `deepseek-v4-pro`;多模型则多个平行子目录):

```
research/aesthetic-bench/runs/baseline/
  manifest.json                      # 本次基线的全部元数据(见 §4)
  <model>/
    b01.html … b18.html              # 18 份产出(step ②)
    transcripts/b01.md … b18.md      # 会话记录
    renders/                         # step ④:运行器渲染(R1)
      b01-fold.png  b01-full.png  …
    digests/                         # step ④:确定性 checker 源码摘要(R1)
      b01.json … b18.json
    scores/                          # step ④:判官打分(R1)
      b01.json … b18.json            # judge-record@1.0
    calibration.json                 # step ④:owner 盲校准结果
    summary.json                     # step ④:四轴均分 + 每题分 + 不确定度
```

- HTML 是**权威归档**:未来所有 A/B 都拿改进版对**这些冻结的基线 HTML**盲评,所以这批文件**只增不改**。
- 每份 HTML 应能被 `runner-design.md` 的管线直接 `file://` 渲染(即已满足 G2 自包含)。

---

## 4. `manifest.json` 规范

```json
{
  "schema": "aesthetic-bench/baseline-manifest@1.0",
  "run_id": "baseline-2026-07-15",
  "suite_version": "R0-BENCH-BRIEF-SUITE v1.0",
  "created": "2026-07-15T00:00:00Z",
  "agent": { "repo_git_sha": "<backend SHA>", "surface": "design" },
  "models": [
    {
      "model_id": "deepseek-v4-pro",
      "label": "deepseek-v4-pro",
      "aesthetic_skills_loaded": [],
      "modes_or_packs_loaded": ["visual"],
      "sampling": { "k": 3, "temperature": "provider-default", "seed": null }
    }
  ],
  "prompt_template_sha256": "<hash of §2 模板>",
  "briefs_json_sha256": "<hash of briefs.json>",
  "rubric_version": "rubric v1.0",
  "judge_planned": { "vision": "glm-5.2", "text_fallback": "deepseek-v4-pro" },
  "status": "html_archived",             // html_archived → rendered → scored → calibrated
  "notes": "R0 基线:未加载任何审美 skill,捕捉审美改进落地前的原点。"
}
```

`status` 随进度推进:`html_archived`(step ③完成)→ `rendered` → `scored` → `calibrated`(step ④逐步完成)。

---

## 5. Step ④:渲染 + 评分(待 R1 运行器就绪)

运行器(`runner-design.md`)落地后,对每个 `<model>/` 目录:

1. **渲染**:每题 `<bid>.html` → `renders/<bid>-fold.png` + `-full.png`(headless Chromium @1280×720)。先跑一张 CJK 探针确认字体不 tofu(见 runner §1.4)。
2. **checkers**:每题跑确定性 checker → `digests/<bid>.json`(source-digest@1.0),先判硬门槛 gates。
3. **判官**:按 `judge-protocol.md` 模式 A(绝对锚定)——视觉判官 `glm-5.2` 看 PNG + digest,产出 `scores/<bid>.json`(judge-record@1.0)。无视觉配置则文本判官只评 code-legible 题并分列。
4. **校准**:owner 盲评随机 ~20%(含 ≥1 反套路题 + ≥1 CJK 题)→ `calibration.json`;校准不过关(MAE/秩相关/方向一致率未达 `judge-protocol.md` §5 阈值)则**先修判官再出基线分**。
5. **汇总**:`summary.json` = 四轴均分 + 每题分 + 每题不确定度(多采样的方差 / 判官 confidence)。**报告头声明三元组**:`R0-BENCH-BRIEF-SUITE v1.0 × rubric v1.0 × glm-5.2@<ver>`。

---

## 6. 验收标准(基线算「产出成功」的条件)

- [ ] 18 题各有一份能被 `file://` 渲染的自包含 HTML,全部通过硬门槛 G2(自包含)。
- [ ] manifest 完整:模型、加载项(审美 skill = 空)、采样 k、agent SHA、模板哈希、briefs 哈希齐全。
- [ ] 每题有 transcript 存档。
- [ ]（R1 后)每题有 render + digest + judge-record;`summary.json` 给出四轴分与不确定度。
- [ ]（R1 后)owner 校准通过判官协议 §5 阈值;`calibration.json` 无 `judge_cliche_bias` / `position_bias` 未处理项。

---

## 7. 陷阱提示(别把这些搞砸)

- **别在基线里偷偷「帮」agent**:不加审美 skill、不改 system、不手动润色输出——基线要难看就让它难看,这才有对照价值。
- **别用会渲染坏的主机跑 step ④**:CJK 字体缺失会让 CJK 题 G3 fail,误记成模型问题(runner §1.4)。字体探针先行。
- **HTML 冻结**:step ③ 归档后不再动这批文件;要改跑法就开新 `run_id`,别覆盖基线。
- **多模型 = 多基线**:不同模型是不同对照原点,各自独立归档、独立评分,别混成一份。
- **先跑通 1 题闭环再铺 18 题**:拿 b07(极 code-legible)或 b12 先走通「产出→渲染→checker→判官→分数」全链路,验证 schema 与管线,再批量。
