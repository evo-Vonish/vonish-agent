# VonishAgent 搜索服务接入契约(给 Hollow 侧)

> 本文档描述 **VonishAgent 后端作为调用方**,对本地搜索服务的完整 HTTP 契约。
> Hollow 搜索 API 只要满足本契约(至少 P0 部分),把端口对上即可直接顶替现役
> hollow-search-core,驱动 `web_search` / `research_search` / `web_fetch` /
> `research` / `deep_research` 全部工具链。
>
> 权威依据:`project/backend/tools/research_runtime_client.py`(调用方唯一入口)。

---

## 0. 端口与开关(两边怎么对上)

调用方通过环境变量定位服务,**任意本地端口都行**:

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `HOLLOW_SEARCH_CORE_URL` | `http://127.0.0.1:3000` | 服务 base URL。Hollow 起在哪个端口,这里就填哪个 |
| `HOLLOW_SEARCH_CORE_ENABLED` | `true` | 总开关 |
| `HOLLOW_SEARCH_CORE_AUTO_START` | `true` | ⚠️ 见下 |
| `HOLLOW_SEARCH_CORE_TIMEOUT` | `120`(秒) | 常规请求超时;`/api/research` 单独放宽到 ≥180s |

⚠️ **接 Hollow 时必须设 `HOLLOW_SEARCH_CORE_AUTO_START=false`**:
默认情况下,健康检查失败时调用方会自动 spawn 内置的 node 运行时(`node dist/index.js`)。
Hollow 作为独立进程接入时,自启必须关掉,否则 Hollow 一挂,我们这边会拉起一个
内置服务抢同一个端口。

**降级链**(Hollow 不可用时不会雪崩):搜索自动回退智谱 web_search
(`search_std`/`search_pro` 分档),抓取回退 Scrapling 三档爬取。所以联调期间
Hollow 随便重启,不影响主应用。

---

## 1. 【P0】GET `/health` — 就绪门(必须精确满足)

调用方在**每次**搜索/抓取前调 `ensure_ready()`,判定逻辑是硬编码的:

```python
health.get("status") == "ok" and "engines" in health   # 两条缺一不可
```

- `status` 不是 `"ok"` → 视为未就绪
- 响应里**没有 `engines` 键** → 判定「端口上跑的不是搜索服务」(RESEARCH_PORT_CONFLICT),**不可重试**

**最小合法响应**:

```json
{
  "status": "ok",
  "engines": ["hollow"]
}
```

现役服务的完整响应(供参考,多余字段无害):

```json
{
  "status": "ok",
  "version": "1.x",
  "uptime": 1234,
  "engines": ["bing", "duckduckgo", "..."],
  "modes": ["overview", "scholar", "dev", "live", "media", "deep_dive"],
  "presets": ["fast", "balanced", "deep", "ultra"],
  "purifyModes": ["conservative", "balanced", "aggressive"]
}
```

超时:8 秒。

---

## 2. 【P0】POST `/api/search` — 搜索(核心)

驱动 `web_search` / `research_search`,以及 research/deep_research 的搜索腿。

### 请求

```json
{
  "query": "搜索词",
  "mode": "overview",
  "limit": 20,
  "language": "auto"
}
```

| 字段 | 类型 | 约束 |
|---|---|---|
| `query` | string | 必填,非空。无长度上限(调用方不截断) |
| `mode` | string | `overview` \| `scholar` \| `dev` \| `live` \| `media` \| `deep_dive`。**可忽略语义**,但要能接收该字段不报错 |
| `limit` | int | 1–50,调用方已 clamp |
| `language` | string | `"auto"` 或语言码。可忽略语义 |

### 响应(调用方实际消费的字段)

```json
{
  "query": "原样返回",
  "mode": "overview",
  "results": [
    {
      "title": "标题",
      "url": "https://...",
      "cleanUrl": "https://...(可选,优先于 url 被读取)",
      "content": "摘要片段(被截到 600 字用作 snippet)",
      "engine": "来源引擎名(自由字符串)",
      "score": 12.3,
      "domain": "example.com"
    }
  ],
  "stats": { "duplicatesRemoved": 0 },
  "tookMs": 123
}
```

**逐字段消费方式**(`research_runtime_client.py:search()`):

| 字段 | 必需性 | 调用方行为 |
|---|---|---|
| `results[].title` | 建议 | 缺省空串 |
| `results[].cleanUrl` → `url` | **必需**(二选一) | `cleanUrl or url` |
| `results[].content`(或 `snippet`) | 建议 | `(content or snippet)[:600]` |
| `results[].engine` | 建议 | 用于结果标注与引擎去重统计 |
| `results[].score` | 建议 | 排序参考,缺省 0 |
| `results[].domain` | 可选 | 缺省空串 |
| `stats.duplicatesRemoved` | 可选 | 展示用,缺省 0 |
| `tookMs` | 可选 | 展示用,缺省 0 |

> 其余字段(`isAd`/`isSeoSpam`/`publishedDate`/`thumbnail`…)一概忽略,加了无害。

---

## 3. 【P1】POST `/api/fetch` — 批量抓取+正文抽取

驱动 `web_fetch`(批量)和 research 的抓取腿。**如果 Hollow 只做搜索不做抓取,
此端点可以不实现**——我们保留现役运行时/Scrapling 做抓取,只把 `/api/search`
指向 Hollow(混合接法,见 §6)。

### 请求

```json
{
  "urls": ["https://a.com", "https://b.com"],
  "preset": "balanced",
  "maxCharsPerPage": 8000,
  "purify": true
}
```

- `urls`:1–12 个
- `preset`:`fast` | `balanced` | `deep` | `ultra`(强度档,可忽略语义)
- `maxCharsPerPage`:500–100000

### 响应

```json
{
  "pages": [
    {
      "url": "https://a.com",
      "title": "页面标题",
      "status": "success",
      "text": "抽取后的正文(或提供 markdown 字段)",
      "charCount": 5432,
      "error": null
    }
  ],
  "stats": {}
}
```

**消费规则**:
- 正文读 `text or markdown`
- `status == "success"` 且正文非空 → 成功
- `status == "partial"` 且正文 ≥200 字 → 仍按可用内容收下(标 partial)
- 失败页给 `error` 字符串;`"HTTP 0"` / 含 `timeout` / 含 `empty` 会被归类为可重试错误码

---

## 4. 【P2】POST `/api/research` 与 `/api/evidence`(可选)

`deep_research` 的一体化端点。**Hollow 可以不实现**:调用方已有组合降级
(search + fetch + 智谱兜底拼装)。若实现,契约如下:

`/api/research` 请求:
```json
{
  "query": "...", "mode": "deep_dive", "searchLimit": 15,
  "crawlPreset": "balanced", "maxEvidencePassages": 30, "supplement": true
}
```
响应消费:`search.results[]`(同 §2 字段)、`crawl.pages[]`(同 §3 字段)、
`evidence.passages[]/claims[]/gaps[]/nextQueries[]`、`totalMs`。

`/api/evidence` 请求:`{ "query": "...", "texts": ["..."], "maxPassages": 30 }`,响应原样透传。

---

## 5. 错误契约(所有端点统一)

失败时:HTTP ≥400,**或** 200 但带 `success:false` / `ok:false`,响应体:

```json
{
  "success": false,
  "error": {
    "code": "SEARCH_FAILED",
    "message": "人类可读的错误信息",
    "retryable": true,
    "detail": {}
  }
}
```

- `error.code` / `error.message` 会透传给 Agent
- `retryable` 缺省按 `true` 处理
- 返回非 JSON → 调用方报 `RESEARCH_BAD_JSON` / `RESEARCH_HTTP_<status>`

---

## 6. 接入方式(联调步骤)

**方式 A:全量顶替**(Hollow 实现 P0+P1)
1. Hollow 起在任意本地端口,如 `127.0.0.1:8055`
2. 我方 `.env`:`HOLLOW_SEARCH_CORE_URL=http://127.0.0.1:8055` + `HOLLOW_SEARCH_CORE_AUTO_START=false`
3. 跑验收清单(§7)

**方式 B:混合接法**(Hollow 只做 `/api/search`)
我方加一层薄适配:搜索走 Hollow,抓取仍走现役运行时。**Hollow 的接口文档发我,
适配层我这边写**,契约不合的字段在适配层翻译,Hollow 侧零改动。

---

## 7. 验收清单(curl 自测)

```bash
# 1. 就绪门:必须同时有 status=ok 和 engines
curl -s http://127.0.0.1:<PORT>/health | jq '{status, engines}'

# 2. 搜索:results 数组 + 每条至少有 title/url/content
curl -s -X POST http://127.0.0.1:<PORT>/api/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"OpenAI Codex","mode":"overview","limit":5,"language":"auto"}' \
  | jq '{n: (.results|length), first: .results[0]}'

# 3. (P1)抓取:pages[0] 有 status=success + 非空 text
curl -s -X POST http://127.0.0.1:<PORT>/api/fetch \
  -H 'Content-Type: application/json' \
  -d '{"urls":["https://example.com/"],"preset":"fast","maxCharsPerPage":2000,"purify":true}' \
  | jq '{status: .pages[0].status, chars: .pages[0].charCount}'

# 4. 空 query 必须返回错误契约(而不是 200 空结果)
curl -s -X POST http://127.0.0.1:<PORT>/api/search \
  -H 'Content-Type: application/json' -d '{"query":""}' | jq
```

我方侧一键体检:后端起来后调 `pipeline_health()`(依次验 health → search → fetch),
三绿即接通。
