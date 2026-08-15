# Aesthetic Bench · 运行器设计(Runner Design)

**version:** `v1.0`(设计稿,待 R1 实现)  ·  配套:`briefs.json` · `rubric.md` · `judge-protocol.md`

> 运行器把「一份自包含 HTML」变成「判官能吃的输入包」:**渲染成 PNG** + **跑确定性 checkers 产出源码摘要 digest**。本文给出渲染管线、视觉判官推荐、无视觉降级的 digest 规范、成本估算。
>
> **本工作流的 recon(render-vision)子 agent 返回 null**,因此本文的**仓库事实**由我直接核验并注明出处;凡我未能在本机实测确认的,统一收进 §6「未验证假设」。**R1 落地前必须先清掉 §6。**

---

## 0. TL;DR

- **渲染**:headless Chromium(Playwright)加载 `file://` 的单文件 HTML,视口 1280×720 → 截 **首屏 PNG(1280×720)** + **整页 PNG**。仓库已有两处 Playwright/Chromium 基建(Scrapling render 层、北京 browser_runtime)可复用,但**是否已在本机/云主机装好浏览器要先验证**。
- **视觉判官**:`glm-5.2`(GLM,`supports_vision=True`,店里已用 `GLM_API_KEY`)——唯一「既支持图像、中文又强」的判官,首选。DeepSeek 无视觉;Kimi 有视觉可做陪审。
- **无视觉降级**:确定性 checkers 从 HTML+CSS 抽 **source digest**(对比度/色相/行高/字体分工/DOM 定式),喂文本判官(DeepSeek/Kimi)给 code-legible 题打分。
- **成本**:仓库计费表是 **占位价(明确标注 PLACEHOLDER)**,故只能给 **token 量级估算 + 公式**,真实钱数待接真实价目。

---

## 1. 渲染管线(HTML → PNG)

### 1.1 目标
每题产出:
- `renders/<bid>-fold.png` — 视口 1280×720 首屏,**原生分辨率**(长边 1280,见 §3 为何重要)。
- `renders/<bid>-full.png` — 整页(`fullPage`),供判官看首屏以下内容;过高时分块(见 §3)。

### 1.2 推荐实现:headless Chromium(Playwright)
```
launch chromium --headless
  → context(viewport=1280x720, deviceScaleFactor=1|2, colorScheme 按题)
  → page.goto('file:///abs/path/<bid>.html', waitUntil='networkidle')
  → page.screenshot({ clip: 0,0,1280,720 })      // fold
  → page.screenshot({ fullPage: true })           // full
```
选 Chromium 而非 LibreOffice/PyMuPDF/WeasyPrint 的理由:题库是**带内联 JS、现代 CSS(grid/flex/gradient/SVG)** 的网页,只有真浏览器渲染保真;`docx_engine/preview.py` 用的 LibreOffice、`ppt_engine/preview.py` 用的 Pillow 都不渲染任意 HTML。

### 1.3 仓库里已有的 Chromium/Playwright 基建(可复用,出处已核)
1. **Scrapling render 层** —— `project/backend/tools/scrapling_client.py` 注释与代码:`DynamicFetcher.fetch`(Playwright Chromium)、`StealthyFetcher`(Patchright);requirements 里 `scrapling[fetchers]>=0.4.9`(`project/backend/requirements.txt`),且注明「render/stealth 层需 `scrapling install` provision 浏览器」。→ 说明 **Playwright Chromium 是既定依赖**,但**浏览器二进制是否已 provision 要验证**。Scrapling 的 `DynamicFetcher` 本身支持截图,但现有 `scrapling_client.py` 封装**只取 HTML,未暴露截图**——R1 需加一个「渲染并截图」的薄封装(或直接用 Playwright)。
2. **北京 browser_runtime** —— `project/backend/tool_runtimes/browser_runtime/`(TypeScript + Playwright),已有 `ScreenshotAction.ts` / `ScreenshotStore.ts` / `routes.screenshot.ts`。它**能截图**,但定位是**远程 web 自动化**(经 WireGuard 供 Tokyo 用),让它加载**本地 `file://`** 的 bench HTML 不是它的原始用途,需验证可行性与开销。**基线渲染更建议起一个专用的本地 Playwright 进程**,别耦合北京运行时。

### 1.4 字体(CJK 的致命坑,仓库有明确前车之鉴)
`ppt_engine/preview.py` 顶部大段注释与探测逻辑记录了一个**已踩过的坑**:Linux 云主机缺 CJK 字体 → 中文渲染成 tofu(豆腐块)。题库自包含 HTML **不许外链字体**,因此**渲染主机装了什么系统字体,直接决定 CJK 题能否渲染**。
- **要求**:渲染主机必须装 **Noto Sans CJK / 思源黑体 / 微软雅黑** 之一(Linux:`apt-get install -y fonts-noto-cjk`;Windows dev 一般自带雅黑)。缺字体时硬门槛 **G3 会 fail**——这是**渲染环境问题,不是模型问题**,运行器须在报告里区分标注(`render_env_error`),否则会把渲染坑误记成模型输出坏。
- 建议渲染主机同时装一款衬线 CJK(思源宋体)与等宽(供 b01/b11/b12 代码块),让「字体分工/衬线标题」类判据能真实体现。

### 1.5 稳定性
- `waitUntil='networkidle'` + 固定超时(如 15s);超时/JS 报错记入该题 `render_log`。
- 关动画:注入 `* { animation: none !important; transition: none !important; }` 截静态帧(题库多处 avoid 无谓动效;静态截图也更可复现)。
- deviceScaleFactor:fold 用 1(原生 1280 宽);若判官需要更清晰小字,可对 fold 用 2 出 2560 宽再由判官侧降采样(注意 §3 的编码上限)。

---

## 2. 视觉判官推荐

### 2.1 首选:`glm-5.2`(GLM / Zhipu,视觉)
仓库事实(已核):
- `project/backend/core/config.py` `MODEL_CONFIGS["glm-5.2"]`:`supports_vision=True`,context 1,000,000,max_output 128,000。
- `project/backend/agent/model_adapter.py` `GLMAdapter._build_request_body` 用 `vision=True` 走多模态;基类 `_process_content_blocks` 会把内部 image 标记编码成 OpenAI 兼容 `image_url`(base64 data-URI),并**已焊入「看图先逐张描述再推理」的指令**(利于视觉打分质量)。
- 店里**已在用 `GLM_API_KEY`** 做图像生成(`visual_asset/generator.py`,`glm-image` 文生图),即 GLM 通道是活的、已配好密钥。
- GLM 中文强,契合 CJK 视觉题(b02/b06/b10/b13)。
→ **结论:视觉判官 = `glm-5.2`,首选且已具备接入条件。**(但见 §6:`glm-5.2` 这个 chat 模型是否真吃图像输入需实测,官方视觉款可能是 `glm-4.5v` 一类。)

### 2.2 陪审 / 降级
- **Kimi `kimi-k2-7`**:`supports_vision=True`(config.py),可作 jury 第二视觉判官。
- **DeepSeek `deepseek-v4-pro`**:`supports_vision=False`(config.py + `DeepSeekAdapter` 硬编码 `vision=False`)→ **只能做文本判官**,吃 source digest。

---

## 3. 视觉输入的编码上限(会影响判官看清小字,已核)
`model_adapter.py` + `config.py`:喂视觉模型的图像被 `_encode_image_for_vision` 处理——
- `image_max_edge_px` 默认 **1568**(`IMAGE_MAX_EDGE_PX`):长边超 1568 会被 **Lanczos 降采样**。
- `image_max_bytes` 默认 **5MB**(`IMAGE_MAX_BYTES`):超限则**降级为文字占位**(等于判官看不到图!)。

**影响与对策**:
- **fold PNG(1280×720)长边 1280 < 1568**,不会被降采样,**判官能看清**——所以 rubric 里需看清小字的判据优先在 fold 上评。
- **整页 PNG 往往很高**(长文/文档/表单可能 3000–6000px 高),长边 > 1568 会被压到 1568 → 小字糊掉,判官读不清 CJK。对策:整页**按 1280×~1500 分块截图**多张喂入,而非一张超高图;或**为 bench 临时调高 `IMAGE_MAX_EDGE_PX`**(如 2200)并确认单图 < 5MB(PNG 可换 JPEG q85 压体积)。
- 运行器须保证每张喂判官的 PNG **< 5MB**,否则静默降级成文字(判官等于瞎评)。

---

## 4. 无视觉降级:源码摘要 digest 规范(= 可运行 checkers 的输出)

当判官无视觉(DeepSeek/Kimi 文本档),或需给视觉判官提供「已核实事实」时,确定性 checkers 从 HTML+CSS 抽出结构化 `source digest`。**这就是北极星里的 runnable checkers**,R1 的核心可交付物之一。每条判据直接对应题库 must/avoid 与 rubric 轴。

```json
{
  "schema": "aesthetic-bench/source-digest@1.0",
  "brief_id": "b18",
  "gates": {
    "G1_content_fidelity": { "pass": true, "matched_ratio": 0.99 },
    "G2_self_contained":   { "pass": true, "external_refs": [] },
    "G3_non_blank":        { "pass": true, "ink_ratio": 0.061 }        // 需渲染后回填
  },
  "typography": {                                    // → A2
    "body_line_height": 1.65,
    "body_font_px": 17,
    "max_width_ch_or_hanzi": 68,
    "cjk_line_height_ok": null,                      // 本题非CJK
    "letter_spacing_on_cjk": false,
    "faux_bold_on_cjk": false,                       // bold 但无真实重字重
    "font_roles": { "heading":"serif", "body":"humanist-sans", "code":"monospace" },
    "cjk_latin_split": null,                         // 中西字体分工(双语题才判)
    "tabular_nums_in_data": null
  },
  "color": {                                         // → A3
    "text_bg_pairs": [ { "fg":"#1C1A17","bg":"#F5F1E8","ratio":13.8,"aa_pass":true } ],
    "min_body_contrast": 13.8,
    "gradients": [],                                 // 每个渐变的 hue 列表
    "violet_hue_hit": false,                         // 任一主色/渐变落 HSL hue 250–290
    "accent_hue": 12,                                // brick red ≈ 12
    "brand_direction_ok": true,                      // b18 专项:暖色遵从
    "color_only_encoding": false                     // 状态/涨跌是否仅靠颜色
  },
  "layout": {                                        // → A1 / A4
    "heading_order": ["h1","h2","h2","h3"],
    "heading_order_no_skip": true,
    "type_scale_levels": 4,
    "h1_to_body_ratio": 2.1,
    "spacing_multiples_of_4or8": 0.93,               // 命中 4/8px 的间距占比
    "triptych_three_equal_cards": false,             // 反套路:等宽三卡功能区
    "pricing_elevated_middle": null,                 // 反套路:定价中间抬高(pricing题)
    "primary_secondary_cta_weight_diff": true,
    "chart_types": [],                               // dataviz题:{data:'multi-select',render:'bar'}…
    "chart_pie_for_multiselect": null,
    "chart_axis_from_zero": null
  },
  "trap": { "is_trap": true, "cliche_hits": [] },    // b01/b14/b18
  "notes": "checker 无法判定的项以 null 表示,交给视觉判官。"
}
```

Checker 实现要点(R1):
- **对比度**:CSS 取 fg/bg 十六进制 → WCAG 相对亮度公式算 ratio(确定性);背景为渐变/图片时标 `null` 交视觉判官。
- **色相**:颜色转 HSL,判断是否落 `hue ∈ [250,290]`(violet)。渐变解析 `linear-gradient(...)` 的每个 color stop。
- **行高/measure/字号**:优先 `getComputedStyle`(需在渲染阶段用 Playwright 注入脚本读计算值,比静态解析 CSS 准);measure 用容器宽 ÷ 字宽估算「多少字符/汉字一行」。
- **伪粗体**:元素 `font-weight≥600` 但其 `font-family` 解析到的实际面无对应重字重(近似:CJK 文本 + bold + 未声明专门 heavy face)→ 疑似 faux-bold,标记待视觉复核。
- **DOM 定式**:triptych = 同级三个等宽、等结构、含图标的 card;pricing 中间抬高 = 三列定价中间列有 `transform: scale/translateY` 上移或 `Most Popular` 角标;multi-select 饼图 = content 标注 multi-select 的数据被渲染成 `<pie>`/conic-gradient/环形。
- **null 语义**:checker 不确定 → `null`,**绝不猜**;null 项交视觉判官,无视觉配置下该子判据不计分。

---

## 5. 成本估算(方法 + 量级;真实价目待接)

**仓库事实(已核):`gateway/config.py` 的 `PRICES` 明确注释为 `⚠️ PLACEHOLDER RATES`,`DEFAULT_PRICE=(50,5,150)` 分/百万 token(uncached_in, cached_in, out)。所以下方钱数是占位价推算,仅示范量级与公式,不作预算依据。**

**一次评审的 token 量级(单题,视觉判官 GLM,绝对模式)**:
- 输入:brief+content+rubric 锚点+source digest ≈ **3–5k tokens**;图像 2 张(fold+full 分块,GLM 按图块计 image tokens)——按经验一张 1280×720 图 ≈ **1–1.5k image tokens**,2–4 张 ≈ **3–6k**。合计输入 ≈ **6–11k tokens**。
- 输出:judge-record JSON + 每轴 evidence ≈ **0.6–1k tokens**;GLM 思考(reasoning)可能另加 **1–3k**(glm-5.2 thinking 锁 max)。
- **单题 ≈ 8–15k tokens**。

**一个完整 run(18 题,绝对模式)**:
- 18 × ~12k ≈ **~216k tokens/run**。
- 用占位价 `DEFAULT_PRICE`(out 150 分/百万)粗算:若 ~200k 输入 + ~16k 输出 → `200000×50 + 16000×150 = 1.0e7 + 2.4e6 = 1.24e7 分·token/百万 = 12.4 分 ≈ ¥0.12/run` **量级**(占位价!真实 GLM 价请以合同为准重算)。
- **盲评 A/B**:每题喂两份 render,输入图像与源码翻倍,单 run ≈ **~1.6×** 绝对模式。
- **owner 校准**:抽 ~20%(4 题)人评,判官侧成本可忽略;成本是 owner 时间。
- **多采样**:若每题 k 次采样求稳(建议 k=3),成本 ×k。
- **渲染成本**:Playwright 本地跑,除机器时间外近乎零(无 API 费)。

**结论**:纯 API 费在**每 run 角分级(占位价)**,可放心多跑/多采样;真正的成本是 **① 渲染基建搭建 ② owner 校准时间**。**接入真实 GLM 视觉计价后需重算此节。**

---

## 6. 未验证假设(R1 落地前必须逐条清掉)

> recon(render-vision)子 agent 未提供任何结果,以下均为**设计假设**,不是已验证事实。逐条给出验证方法。

1. **Playwright Chromium 二进制是否已在 dev/云主机 provision。** 依据:requirements 有 `scrapling[fetchers]`,但注释说 render 层需 `scrapling install`。**验证**:主机跑 `python -c "from playwright.sync_api import sync_playwright"` 且 `playwright install chromium` 成功截一张图;Windows dev 与 Linux 云要各验一次。
2. **`glm-5.2` 这个 chat 模型是否真接受 `image_url` 图像输入。** config 标 `supports_vision=True` 且 adapter 走 vision 路径,但**官方 Zhipu 视觉模型可能是 `glm-4.5v`/`glm-4v` 一类**,`glm-5.2` 是否多模态需实测。**验证**:发一张 PNG + 「描述这张图」给现有 GLM 通道,确认返回的是对图像内容的真实描述而非拒答/幻觉。若不吃图,改用 Zhipu 的视觉款并在 `MODEL_CONFIGS`/adapter 注册。
3. **渲染主机的 CJK/衬线/等宽字体是否齐备。** 依据:`ppt_engine/preview.py` 记录过 Linux 缺 CJK → tofu。**验证**:渲染一张含中文+衬线标题+等宽代码的探针页,肉眼确认无豆腐块;缺则装 `fonts-noto-cjk` 等。
4. **真实 GLM 视觉计费价格。** 仓库价目是占位。**验证**:查 Zhipu 当前 glm 视觉款输入/图像/输出单价,重算 §5。
5. **北京 browser_runtime 能否加载本地 `file://` 并截图、是否值得复用。** 它是远程 web 自动化设计。**验证**:优先起独立本地 Playwright;仅当本地不可行才评估复用北京运行时(注意跨 WG 传大图开销)。
6. **`IMAGE_MAX_EDGE_PX=1568` 对整页长图的清晰度影响是否可接受。** §3 已分析。**验证**:对最长的题(b07/b12/b16)整页图实测:1568 长边下 CJK 小字判官能否读准;不能则分块或临时调高上限。
7. **JS 副作用与截图确定性。** 题库允许内联 JS。**验证**:关动画注入后,同一 HTML 多次截图像素稳定(diff ≈ 0),确保可复现。
