# Scrapling × VonishAgent 集成研究

> 研究对象:Scrapling v0.4.9(BSD-3-Clause,Python 3.10+),已 clone 到 `F:/Projects/VonishAgent/external/Scrapling`。
> 本报告由 9 个并行子代理(5 个读 Scrapling 源码 + 3 个映射 VonishAgent 接入点 + 1 个汇总)产出。代码符号、文件路径、API 名保留英文原文以保证精确。

---

## 1. Scrapling 是什么

Scrapling 是一个"自适应"网页抓取框架,有四个真正独立的子系统:

1. **自适应重定位(adaptive relocation)** — 它的 `Selector`/`Adaptor` 解析器(lxml 封装)能把一个选中的元素做"指纹":标签、清洗后的属性、直接文本、祖先路径元组、父/兄弟/子标签(`_StorageTools.element_to_dict`,在 `core/utils/_utils.py`),存进 SQLite。当原选择器之后失效(返回空)时,它重新扫描页面,用 difflib 的 `SequenceMatcher` 打分,返回结构最相似的元素(`Selector.relocate`,在 `parser.py`)。
2. **三档隐身抓取器**(都返回统一的 `Response`/`Selector` 类型):
   - `Fetcher` — 基于 curl_cffi 的 TLS/JA3 指纹伪装,**不开浏览器**;
   - `DynamicFetcher` — 普通 Playwright Chromium;
   - `StealthyFetcher` — Patchright 隐身分支 + 约 70 个 Chromium flag + 一个坐标点击式的 Cloudflare Turnstile 破解器(`solve_cloudflare=True`)。
3. **类 Scrapy 的异步爬虫框架**(`scrapling.spiders`)— 多会话升级、断点续爬、robots.txt、流式。
4. **官方 MCP server**(`scrapling mcp`,11 个工具)+ **官方 Claude agent-skill**(`agent-skill/Scrapling-Skill/`)。

**对"刷新技术天花板"的诚实评价**:两个招牌说法是真的,但被夸大了。
- "自愈式抓取"本质是**模糊最佳匹配,不是正确性保证**——`relocate()` 只要超过默认 `percentage=40` 的平均相似度就返回,低置信度勉强过线也不告警;如果目标元素被删了,它会返回一个貌似合理但错误的元素。
- "无法被检测(undetectable)"其实只是 pyproject 里的一个关键词;机制是常规的(Patchright + flags + 请求头伪装 + 一个靠匹配英文字面量如 `'Just a moment...'` 的启发式 Turnstile 点击器),所以**打不过企业级行为 WAF / DataDome / Akamai**,且会随检测方升级而失效。
- **重要更正**:此版本**不用 camoufox 也不用 Firefox**——两档浏览器都驱动 Chromium;唯一的 "firefox" 字样来自 curl_cffi 的 TLS 字符串和 browserforge 的请求头生成。

---

## 2. 和 VonishAgent 的契合度

VonishAgent 现在已经有**三套** web 栈,都作为模型工具暴露,但注册形式是 `ToolDefinition` 记录(不是 `BaseTool` 子类),由 `agent/tool_executor.py` 里写死的 `_handle_*` 方法分派:

- **研究/抓取/搜索**(`web_search`、`web_fetch`、`research`、`deep_research`)→ `tools/research_runtime_client.py:HollowSearchCoreClient` → 一个 **Node.js** "hollow-search-core" 边车(HTTP 抓取 + Readability 提纯)。返回提纯正文 + `content_ref` 召回句柄;**没有 CSS/XPath 抽取**,且把 `HTTP 0`/403 反爬失败当成不可重试的噪声(`_normalize_fetch_error`)。
- **交互式浏览器**(`browser_open/snapshot/action/close`)→ `tools/browser_runtime_client.py` → **第二个 Node.js** Playwright 边车(`BrowserSessionManager.ts`)。用于点击/表单/视觉验证——**无隐身**(没补 `navigator.webdriver`、没关 `AutomationControlled`、不处理 Cloudflare)。
- 一条**已死的** legacy 抓取路径(`_handle_legacy_web_fetch`)——不可达,目录已不存在。

**Scrapling 能补的、现在没有的能力:**
1. **基于选择器的结构化抽取** — "把这个页面的 `.price` 和 `h1` 抓出来"。现有两条路都做不到;`web_fetch` 只给提纯正文。这是**最干净、最不重叠**的收益。
2. **反爬 / Cloudflare 绕过** — `StealthyFetcher.async_fetch(solve_cloudflare=True)` 正对 Node 抓取报成噪声的 `HTTP 0`/403,以及无隐身 Playwright 撑不住的场景。
3. **纯 Python 进程内抓取兜底** — 现有两套都依赖一个已构建/健康的 Node 子进程;Scrapling 的 `Fetcher`/`AsyncFetcher`(curl_cffi,无浏览器)**完全不需要 Node**。

**诚实的重叠**:Scrapling 不会是 VonishAgent 的第一个浏览器,也不是第一个抓取器。它的 `DynamicFetcher` 和现有 Playwright `browser_runtime` 重叠;它的普通 HTTP 抓取和 hollow-search-core 的 Ultra Crawler 重叠。整套搬 spider 框架或 Playwright 档会重复造轮子并让浏览器二进制体积翻倍。**不重叠的价值很窄很具体:选择器抽取 + 隐身/Cloudflare 升级 + 一档 HTTP 指纹伪装**。spider 框架(`scrapling.spiders`)很强但不适配——纯异步、无法和包的其余部分干净拆分、且和研究子系统重叠;MVP 阶段不纳入。

---

## 3. 接入方案(已排序)

### 方案 A — 把 Scrapling 的 MCP server 当外部 MCP 工具源接入
启动 `scrapling mcp`(stdio),消费它的 11 个工具(`get`/`bulk_get`、`fetch`、`stealthy_fetch`、`open_session`、`screenshot` 等),自带 markdown 抽取、`main_content_only` 防注入清洗、广告拦截。

- **拦路虎**:VonishAgent 的 Python 后端**完全没有 MCP 客户端**——requirements 里没有 `mcp` 包,`core/config.py` 里没有 MCP 配置;唯一的 "mcp" 字样来自 Node 的传递依赖。要从零搭一个通用 MCP 客户端桥(一个 `ToolExecutor` 处理器代理到配置的 MCP server + 自动把它们的 schema 导入 `ToolRegistry`)。
- **工作量**:高(全新子系统)。**体积**:仍需为 server 准备 `scrapling[ai]` + Playwright Chromium,外加 MCP SDK 依赖和一个托管子进程。
- **解锁**:桥建好后 11 个工具"白嫖",外加一个任何未来 MCP server 都能插的复用子系统(长期杠杆高)。**但作为第一步不对**——为了一个库搭这么多脚手架不值。

### 方案 B — 原生 `web_scrape` / `web_extract` 工具,直接 import `scrapling` 包 ✅ 推荐
加一个小而附加的工具族,和 `visual_asset_*` 平行——纯 Python、可选、无 Node。Scrapling 已 vendored,且抓取器是惰性 import,所以 `import scrapling` 很轻。

要改的文件(已被验证多次的 3~4 处编辑套路):
1. **`agent/tool_registry.py`** — 在 `register_default_tools()` 里、紧挨 `── Web / Research` 块(约 715–841 行),加 `registry.register(ToolDefinition(name="web_scrape", description=..., parameters={JSON schema: url, selector, render_js/stealth}, category="web_ops", requires_confirmation=False))`。`parameters` 这个 dict **就是**发给模型的 JSON Schema。
2. **`agent/tool_executor.py`** —
   (a) 在 `_get_default_handler()` 的 dict(约 302–352 行,挨着 web 处理器)加 `"web_scrape": self._handle_web_scrape,`;
   (b) 实现 `async def _handle_web_scrape(self, url, selector="", stealth=False, **_)`。
   **该调哪个 Scrapling API**:便宜的 HTTP 档用 `AsyncFetcher.get(url)`,被挡/重 JS 时升级到 `StealthyFetcher.async_fetch(url, solve_cloudflare=True, network_idle=True)`,然后用 `Selector(resp.body).css(selector)` / `.xpath()` / `.get_all_text()` 抽取。Scrapling 的同步抓取器是阻塞的——用 `asyncio.to_thread` 包(参照 `tool_executor.py:736` 的 `generate_presentation`),能用 `async_fetch` 就优先用。返回 `{"success": bool, ...}` 形状,**绝不抛异常**。全文结果复用 `tools/research_runtime_client.py:get_research_result_store().put(...)`,让输出拿到 `content_ref`/`content_hash`,和 `web_fetch` 一样走截断/召回机制。若开 `solve_cloudflare`,在 `_timeout_for_tool`(约 355 行)给 `web_scrape` 设 ~180–240s(它会强制把超时抬到 ≥60s)。
3. **`prompt/tool_prompt_registry.py`** — 给 `TOOL_PROMPTS` 加一条 `"web_scrape": {"intro": "## Tool: web_scrape\\n..."}`,写清升级策略(HTTP → 隐身)以及何时用选择器 vs 用 `web_fetch`。
4. **启用**:自动——`api/prompt.py:_sync_tool_configs_from_registry()` 会自动启用任何新注册的工具。**依赖**:在 `project/backend/requirements.txt` 加 `scrapling[fetchers]`;在 `core/config.py` 加 `scrapling_enabled` / `scrapling_solve_cloudflare`(pydantic-Settings + `alias=`)和 `project/backend/.env.example`。

- **工作量**:低~中(一个模块 + 这 3 处编辑;是反复用过的成熟套路)。**体积**:Playwright `==1.60.0` + Patchright `==1.60.1` 死锁版本(隔离到独立 venv,见风险);单 curl_cffi HTTP 档**不需要浏览器**,所以 `stealth=False` 的 MVP 很轻。
- **解锁**:正好补那三个空白——选择器抽取、Cloudflare/反爬升级、无 Node 抓取兜底——且不动两个 Node runtime,完整复用召回 store。

### 方案 C — 把 Scrapling 的 agent-skill 吸收进技能系统
把 `agent-skill/Scrapling-Skill/SKILL.md`(+ references)作为第 4 个研究技能放到 `project/docs/scrapling-scraping/`。

- **工作量**:低。改 `services/artifact_skill_service.py` 的 `RESEARCH_SKILLS`(base path、`default_files`、`allowed_files`、`summary`),扩 `agent/tool_registry.py` 里 `read_artifact_skill` 的 `skill` enum,可选加一个 prompt block。无自动发现——全靠手写/硬编码。
- **体积**:零运行时依赖。**但**:技能是**只读指导**,不注册任何可执行能力。单独一个 Scrapling SKILL.md 只告诉模型"怎么抓",真正的抓取还得路由到一个真工具。所以**只在配合 B 时有用**。

**推荐:方案 B**,范围限定在不重叠的价值(选择器抽取 + 隐身/Cloudflare 升级 + HTTP 指纹伪装兜底)。它是填补真实空白的最低成本路径,走的是 VonishAgent 已执行多次的套路,纯附加,且复用召回 store。**跳过 spider 框架和 Playwright 档**(和 `browser_runtime` 重叠)。方案 A 是好的长期方向——*如果* VonishAgent 决定要做通用 MCP 客户端支持——但那是另一个更大的工程,不是接入单个库的方式。方案 C 是 B 落地**之后**的廉价补充(一个 SKILL.md 教模型何时该用新工具)。

---

## 4. 风险与注意事项

- **重型/死锁的原生依赖**:`scrapling[fetchers]` 死锁 `playwright==1.60.0` 和 `patchright==1.60.1`(精确 `==`)加上编译 wheel(lxml、orjson、curl_cffi)。如果 VonishAgent 别处锁了不同 Playwright 版本,**会冲突**——隔离到独立 venv。**curl_cffi HTTP 档不需要浏览器**,所以限定在 `Fetcher`/`Selector` 的 MVP 能避开大部分坑。
- **浏览器供给(Windows)**:浏览器**不是** pip 装的——必须另外跑 `scrapling install`(= `playwright install chromium` + `install-deps`,几百 MB)。`playwright install-deps` 偏 Linux/apt,在 Windows 上基本是空操作;Chromium 下载仍可用,但**隐身/Cloudflare 行为必须在 Windows 上实测**(VonishAgent 的平台),不能想当然。
- **异步/阻塞**:处理器是 `async def` 跑在 `asyncio.wait_for` 下;Scrapling 同步抓取器阻塞——必须用 `asyncio.to_thread` 或 `async_fetch`/`AsyncFetcher` 变体。spider 框架纯异步且不可干净拆分(更印证跳过它)。
- **"无法被检测"是军备竞赛**:Turnstile 破解器靠匹配英文字面量 + 在算出的坐标点击,有固定尝试上限;这条路大部分是 `# pragma: no cover`。它只解 Turnstile/Interstitial——**不解** 图形验证码/hCaptcha。当成尽力而为,预期会随检测方和锁死的 Playwright/Patchright 版本漂移而坏,预留重试/回退到 `web_fetch`。
- **自适应重定位的坑**:默认 `percentage=40` 会静默接受松散匹配;多匹配选择时只对**第一个**元素做指纹保存;SQLite DB 默认落在**安装包目录内**(`scrapling/core/elements_storage.db`)——若启用自适应要覆写 `storage_args.storage_file`,否则可能只读/意外共享。MVP 阶段**关掉自适应**。
- **许可**:BSD-3-Clause(Copyright 2024 Karim Shoair)——宽松,带署名 + 保留 license 文本即可 vendoring/再分发。但 Patchright 和 curl_cffi 是独立项目,各有许可,打包前需核对。Scrapling 自身免责声明定位为教育/研究;`solve_cloudflare`/隐身涉及目标站 **ToS** 考量——这是 VonishAgent 的政策决定,不是技术阻碍。
- **成熟度**:pre-1.0(v0.4.9),在活跃但谨慎地开发,测试套件可观。API 仍可能变动——锁死 vendored 版本,升级时复审。

---

## 5. 落地清单(MVP)

1. **定范围**:MVP = 仅 HTTP 指纹伪装 + 选择器抽取(`Fetcher`/`AsyncFetcher` + `Selector`),`stealth=False` 默认。浏览器/Cloudflare 档藏在 `stealth=True` 开关后,由 `scrapling_solve_cloudflare` 控制。
2. **加依赖**(独立 venv):`project/backend/requirements.txt` 加 `scrapling[fetchers]`;确认无 Playwright 版本冲突。
3. **仅在要发隐身档时供给浏览器**:跑 `scrapling install`,并在 **Windows 11 上实测** `StealthyFetcher.async_fetch(solve_cloudflare=True)` 打一个已知受 Cloudflare 保护的 URL,再暴露这个开关。
4. **写 `tools/scrapling_client.py`**:一个薄异步封装,暴露 `fetch(url, stealth=False)` 和 `extract(url, selector, stealth=False)`——`AsyncFetcher.get` / `StealthyFetcher.async_fetch` + `Selector(...).css/.xpath/.get_all_text`;阻塞调用用 `asyncio.to_thread` 包。
5. **注册工具**(套路):`agent/tool_registry.py` 加 `ToolDefinition` → `agent/tool_executor.py` 加 `_get_default_handler` 条目 + `_handle_web_scrape`(全文走 `get_research_result_store().put(...)`)→ `prompt/tool_prompt_registry.py` 加 `TOOL_PROMPTS` 块;开隐身就加 `_timeout_for_tool` 条目。
6. **配置**:`core/config.py` 和 `project/backend/.env.example` 加 `scrapling_enabled` / `scrapling_solve_cloudflare`。
7. **端到端冒烟**:先一个静态页 + CSS 选择器(HTTP 档),再一个 JS/Cloudflare 页(隐身档)——确认 `{success, url, content, content_ref}` 形状和 `web_fetch` 一样走召回/截断机制。
8. **(后续可选)** 把 Scrapling 的 `SKILL.md` 作为研究族技能加入(方案 C),让模型知道何时该用 `web_scrape` vs `web_fetch`。
