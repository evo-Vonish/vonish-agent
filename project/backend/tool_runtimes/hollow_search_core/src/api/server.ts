// ─── hollow-search-core 统一 API 服务器 ───
// 组合 mini-searxng 搜索执行 + HOLLOW 搜索策略 + Ultra Crawler + content-purifier + Evidence Pack

import Fastify from "fastify";
import cors from "@fastify/cors";
import { EngineOrchestrator } from "../search/orchestrator.js";
import { ResultMerger } from "../search/merger.js";
import { CrawlManager } from "../crawler/crawl-manager.js";
import { purifyHtml } from "../purifier/index.js";
import { buildEvidencePack } from "../evidence/build-evidence-pack.js";
import { createDefaultEngines } from "../engines/index.js";
import {
  inferSearchMode,
  getIntentConfig,
  type IntentConfig,
} from "../search/intent-router.js";
import {
  rankResults,
  relevanceScore,
} from "../search/result-ranker.js";
import {
  runSupplementSearch,
} from "../search/supplement.js";
import {
  cleanUrl,
  isValidUrl,
} from "../search/url-normalizer.js";

// 查询是否像代码/开发类 —— 决定是否启用 GitHub 仓库补充搜索（避免时政/通用查询被仓库污染）。
// ASCII 关键词按"整词"匹配（避免 'api' 误命中 'rapid'/'therapist'）；中文关键词按子串匹配。
const DEV_KEYWORDS_ASCII = [
  "api", "sdk", "cli", "npm", "pip", "pypi", "github", "gitlab", "stackoverflow",
  "framework", "library", "package", "module", "compile", "build", "deploy",
  "docker", "kubernetes", "react", "vue", "angular", "python", "javascript",
  "typescript", "golang", "rust", "sql", "regex",
];
const DEV_KEYWORDS_CJK = [
  "代码", "源码", "仓库", "开源", "编程", "报错", "安装", "配置", "调试", "部署", "算法", "函数",
];
const DEV_ASCII_RE = new RegExp(`(?:^|[^a-z0-9])(?:${DEV_KEYWORDS_ASCII.join("|")})(?:[^a-z0-9]|$)`, "i");
function isDevQuery(query: string): boolean {
  const q = (query || "").toLowerCase();
  if (DEV_ASCII_RE.test(q)) return true;
  return DEV_KEYWORDS_CJK.some((k) => q.includes(k));
}

import type {
  SearchRequest,
  SearchResponse,
  SearchMode,
  RawSearchResult,
  SearchResult,
  CrawlRequest,
  CrawlResponse,
  CrawledPage,
  PurifyMode,
  ResearchRequest,
  ResearchResponse,
  EvidenceRequest,
  EvidencePack,
  HealthResponse,
} from "../types/index.js";

// ─── 初始化 ───

const PORT = parseInt(process.env.PORT || "3000", 10);
const VERSION = "1.0.0";
const startTime = Date.now();

const engines = createDefaultEngines();
const orchestrator = new EngineOrchestrator(engines);
const merger = new ResultMerger();
const crawlManager = new CrawlManager();

function sendRuntimeError(
  reply: any,
  status: number,
  code: string,
  message: string,
  detail: Record<string, unknown> = {},
  retryable = true,
) {
  return reply.status(status).send({
    success: false,
    error: {
      code,
      message,
      source: "hollow_search_core",
      retryable,
      detail,
    },
  });
}

const app = Fastify({
  logger: {
    level: process.env.LOG_LEVEL || "info",
    transport: process.env.NODE_ENV === "development"
      ? { target: "pino-pretty" }
      : undefined,
  },
});

await app.register(cors, { origin: true });

const FALLBACK_STOPWORDS = new Set([
  "a", "an", "the", "and", "or", "of", "to", "for", "in", "on", "with", "by", "from",
  "what", "how", "why", "are", "is", "be", "can", "best", "practical", "techniques",
  "apps", "app", "long", "more", "using", "use", "about", "into", "over",
]);

const GENERIC_SIGNAL_TERMS = new Set([
  "chat", "message", "messages", "list", "lists", "performance", "best", "practice",
  "practices", "official", "documentation", "documents", "docs", "latest", "recent",
  "guide", "tutorial", "overview", "comparison",
]);

function simplifySearchQuery(query: string): string {
  const ascii = (query.match(/[a-z0-9][a-z0-9+#._-]*/gi) || [])
    .map((word) => word.toLowerCase())
    .filter((word) => word.length >= 2 && !FALLBACK_STOPWORDS.has(word));
  const cjk = query.match(/[\u3400-\u9fff]{2,}/g) || [];
  const terms = [...new Set([...ascii, ...cjk])];
  if (terms.length <= 2) return query.trim();
  return terms.slice(0, 8).join(" ");
}

function querySignalTerms(query: string): string[] {
  return simplifySearchQuery(query)
    .split(/\s+/)
    .map((term) => term.trim().toLowerCase())
    .filter(Boolean);
}

function queryCoreTerms(query: string): string[] {
  return querySignalTerms(query)
    .map(normalizeCoreTerm)
    .filter((term) => term.length >= 4 && !GENERIC_SIGNAL_TERMS.has(term));
}

function normalizeCoreTerm(term: string): string {
  if (term.startsWith("virtual")) return "virtual";
  if (term.startsWith("document")) return "doc";
  if (term === "docs") return "doc";
  if (term === "taskgroup") return "task group";
  return term;
}

function termAppears(haystack: string, term: string): boolean {
  if (term === "task group") {
    return haystack.includes("taskgroup") || haystack.includes("task group");
  }
  return haystack.includes(term);
}

function countQueryHits(result: RawSearchResult, query: string): {
  termCount: number;
  titleHits: number;
  totalHits: number;
} {
  const terms = querySignalTerms(query);
  const title = (result.title || "").toLowerCase();
  const haystack = `${result.title || ""} ${result.content || ""}`.toLowerCase();
  let titleHits = 0;
  let totalHits = 0;
  for (const term of terms) {
    if (title.includes(term)) titleHits += 1;
    if (haystack.includes(term)) totalHits += 1;
  }
  return { termCount: terms.length, titleHits, totalHits };
}

function coreHitCount(result: RawSearchResult, query: string): number {
  return coreHitCountInText(`${result.title || ""} ${result.content || ""}`, query);
}

function coreHitCountInText(text: string, query: string): number {
  const terms = queryCoreTerms(query);
  if (terms.length === 0) return 0;
  const haystack = text.toLowerCase();
  let hits = 0;
  for (const term of new Set(terms)) {
    if (termAppears(haystack, term)) hits += 1;
  }
  return hits;
}

function hasCoreOverlap(result: RawSearchResult, query: string): boolean {
  const terms = [...new Set(queryCoreTerms(query))];
  if (terms.length < 2) return true;
  return coreHitCount(result, query) >= Math.min(2, terms.length);
}

function filterRelevantSupplements(query: string, results: RawSearchResult[]): RawSearchResult[] {
  const hasCjk = /[\u3400-\u9fff]/.test(query);
  const minScore = hasCjk ? 0.08 : 0.34;
  return results.filter((result) => {
    const rel = relevanceScore(result, query);
    const titleRel = relevanceScore({ ...result, content: "" }, query);
    const { termCount, titleHits, totalHits } = countQueryHits(result, query);
    const coreTerms = [...new Set(queryCoreTerms(query))];
    const titleCoreHits = coreHitCountInText(result.title || "", query);
    if (!hasCoreOverlap(result, query)) return false;
    if ((result.engine === "wikipedia" || result.engine === "wikipedia-api") && coreTerms.length >= 2 && titleCoreHits < 2) {
      return false;
    }
    if (termCount >= 4 && totalHits < 2) return false;
    if (result.engine === "github" && termCount >= 2 && titleHits === 0) return false;
    return rel >= minScore || titleRel >= minScore || (termCount > 0 && totalHits >= Math.min(3, termCount));
  });
}

function filterWeakRankedResults(query: string, results: SearchResult[]): SearchResult[] {
  const termCount = querySignalTerms(query).length;
  if (termCount < 4) return results;
  return results.filter((result) => {
    const { titleHits, totalHits } = countQueryHits(result, query);
    const coreTerms = [...new Set(queryCoreTerms(query))];
    const titleCoreHits = coreHitCountInText(result.title || "", query);
    if (!hasCoreOverlap(result, query)) return false;
    if ((result.engine === "wikipedia" || result.engine === "wikipedia-api") && coreTerms.length >= 2 && titleCoreHits < 2) {
      return false;
    }
    if (totalHits >= 2) return true;
    if (titleHits >= 1 && result.domainAuthority >= 0.5 && termCount <= 4) return true;
    return false;
  });
}

function shouldUseSupplements(query: string, supplement: boolean, intent: IntentConfig, rankedBaseCount: number): boolean {
  if (!supplement || !intent.supplement) return false;
  const termCount = querySignalTerms(query).length;
  return rankedBaseCount > 0 || termCount <= 3;
}

async function runRankedSearchPipeline(options: {
  query: string;
  intent: IntentConfig;
  limit: number;
  language: string;
  supplement: boolean;
}): Promise<{
  results: SearchResult[];
  engineResultsCount: number;
  rankedBase: SearchResult[];
}> {
  const { query, intent, limit, language, supplement } = options;
  const engineResults = await orchestrator.execute({
    query,
    engines: intent.engines,
    timeout: intent.timeoutMs,
    language,
    limit,
  });
  const merged = merger.merge(engineResults);
  const rawForRank: RawSearchResult[] = merged.map((r) => ({
    title: r.title,
    url: r.url,
    content: r.content || "",
    engine: r.engine,
    score: r.score,
    publishedDate: r.publishedDate,
    thumbnail: r.thumbnail,
  }));
  const rankedBase = filterWeakRankedResults(query, rankResults(rawForRank, {
    preferFresh: intent.freshOnly,
    queryLanguage: language,
    preferAcademic: intent.preferAcademic,
    preferOfficial: intent.preferOfficial,
    preferRepos: intent.preferRepos,
    query,
  }));

  let results = rankedBase;
  if (shouldUseSupplements(query, supplement, intent, rankedBase.length)) {
    const supplements = await runSupplementSearch({
      query,
      language,
      includeWikipedia: rankedBase.length > 0 || querySignalTerms(query).length <= 3,
      includeGitHub: rankedBase.length > 0 && intent.preferRepos && isDevQuery(query),
      includeArXiv: intent.preferAcademic,
      limit: 5,
    });
    const relevantSupplements = filterRelevantSupplements(query, supplements);
    const suppRanked = filterWeakRankedResults(query, rankResults(relevantSupplements, {
      preferAcademic: intent.preferAcademic,
      preferRepos: intent.preferRepos,
      query,
    }));
    results = dedupeByCleanUrl([...rankedBase, ...suppRanked])
      .sort((a, b) => (b.score || 0) - (a.score || 0));
  }

  return {
    results,
    engineResultsCount: engineResults.reduce((sum, group) => sum + group.results.length, 0),
    rankedBase,
  };
}

// ─── 健康检查 ───

app.get("/health", async (_req, reply) => {
  const health: HealthResponse = {
    status: "ok",
    version: VERSION,
    uptime: Math.floor((Date.now() - startTime) / 1000),
    engines: engines.map((e) => e.name),
    modes: ["overview", "scholar", "dev", "live", "media", "deep_dive"],
    presets: ["fast", "balanced", "deep", "ultra", "maximum", "unlimited"],
    purifyModes: ["conservative", "balanced", "aggressive"],
  };
  return reply.send(health);
});

// ─── 搜索端点 ───

app.post<{ Body: SearchRequest }>("/api/search", async (req, reply) => {
  const t0 = Date.now();
  const { query, mode: explicitMode, limit = 10, language } = req.body;

  if (!query || query.trim().length === 0) {
    return sendRuntimeError(reply, 400, "INVALID_QUERY", "query is required", {}, false);
  }

  try {
    // Step 1: 推断搜索意图
    const intent = inferSearchMode(query, explicitMode);

    // Step 2-5: 搜索、合并、排序、补充源过滤
    let activeRun = await runRankedSearchPipeline({
      query,
      intent,
      limit,
      language: language || "auto",
      supplement: intent.supplement,
    });
    let fallbackQuery = "";
    if (activeRun.rankedBase.length === 0 || activeRun.results.length === 0) {
      const simplified = simplifySearchQuery(query);
      if (simplified && simplified !== query.trim()) {
        const fallbackRun = await runRankedSearchPipeline({
          query: simplified,
          intent,
          limit,
          language: language || "auto",
          supplement: intent.supplement,
        });
        if (
          fallbackRun.rankedBase.length > activeRun.rankedBase.length ||
          fallbackRun.results.length > activeRun.results.length
        ) {
          activeRun = fallbackRun;
          fallbackQuery = simplified;
        }
      }
    }

    const final = activeRun.results.slice(0, intent.limit);

    // 统计
    const adsFiltered = activeRun.rankedBase.filter((r) => r.isAd).length;
    const seoFiltered = activeRun.rankedBase.filter((r) => r.isSeoSpam).length;
    const engineBreakdown: Record<string, number> = {};
    for (const r of final) {
      engineBreakdown[r.engine] = (engineBreakdown[r.engine] || 0) + 1;
    }

    const response: SearchResponse = {
      query,
      mode: intent.mode,
      results: final,
      stats: {
        totalResults: final.length,
        engineBreakdown,
        adsFiltered,
        seoFiltered,
        duplicatesRemoved: activeRun.engineResultsCount - activeRun.rankedBase.length,
      },
      tookMs: Date.now() - t0,
    };
    if (fallbackQuery) {
      (response as any).fallbackQuery = fallbackQuery;
    }

    return reply.send(response);
  } catch (err: any) {
    app.log.error({ err }, "search failed");
    return sendRuntimeError(reply, 500, "SEARCH_FAILED", err.message, { stage: "search" });
  }
});

// ─── 抓取端点 ───

app.post<{ Body: CrawlRequest }>("/api/fetch", async (req, reply) => {
  const t0 = Date.now();
  const {
    urls,
    preset = "balanced",
    extraction = "hybrid",
    maxCharsPerPage = 100000,
    purify = true,
    purifyMode = "balanced",
  } = req.body;

  if (!urls || urls.length === 0) {
    return sendRuntimeError(reply, 400, "INVALID_URLS", "urls array is required", {}, false);
  }

  // 验证 URL
  const validUrls = urls.filter(isValidUrl).map(cleanUrl);
  if (validUrls.length === 0) {
    return sendRuntimeError(reply, 400, "INVALID_URLS", "no valid URLs provided", {}, false);
  }

  try {
    // Step 1: 爬取 (crawler 已内置 Readability 提取)
    const crawlResult = await crawlManager.crawl({
      urls: validUrls,
      preset,
      maxTextCharsPerPage: maxCharsPerPage,
    });

    // Step 2: 构建页面结果
    const pages: CrawledPage[] = [];
    for (const article of crawlResult.articles) {
      const isSuccess = article.status === "success";
      const isFailed = article.status === "failed" || article.status === "timeout" || article.status === "unreachable";

      const page: CrawledPage = {
        url: article.url,
        title: article.title || "",
        text: article.text || "",
        extractionMode: extraction,
        status: isSuccess ? "success" : isFailed ? "failed" : "partial",
        error: article.error,
        charCount: (article.text || "").length,
        fetchMs: article.durationMs || 0,
      };

      // Step 3: 净化 (仅当有 HTML 时可用；crawler 当前不返回 HTML，净化跳过)
      // 注意：mini-searxng crawler 已将 Readability 提取的文本作为 article.text；
      //       如需更深度净化（双阶段+Markdown），需要原始 HTML。
      //       未来可通过扩展 CrawlResult 添加 html 字段来实现。

      pages.push(page);
    }

    const totalCharsVal = pages.reduce((s, p) => s + p.charCount, 0);

    // stats 必须与上面构建的 pages 状态一致（crawl-manager 桶的 failed 不含 timeout，会自相矛盾）
    const succeededPages = pages.filter((p) => p.status === "success").length;
    const failedPages = pages.filter((p) => p.status === "failed").length;

    const response: CrawlResponse = {
      pages,
      stats: {
        total: crawlResult.stats.totalUrls,
        succeeded: succeededPages,
        failed: failedPages,
        partial: pages.length - succeededPages - failedPages,
        totalBytes: 0,
        totalChars: totalCharsVal,
        totalMs: Date.now() - t0,
      },
    };

    return reply.send(response);
  } catch (err: any) {
    app.log.error({ err }, "fetch failed");
    return sendRuntimeError(reply, 500, "FETCH_FAILED", err.message, { stage: "crawl" });
  }
});

// ─── 研究端点 (完整管道) ───

app.post<{ Body: ResearchRequest }>("/api/research", async (req, reply) => {
  const t0 = Date.now();
  const {
    query,
    mode: explicitMode,
    searchLimit = 10,
    crawlPreset = "balanced",
    extraction = "hybrid",
    purifyMode = "balanced",
    maxEvidencePassages = 30,
    supplement = true,
  } = req.body;

  if (!query || query.trim().length === 0) {
    return sendRuntimeError(reply, 400, "INVALID_QUERY", "query is required", {}, false);
  }

  try {
    // Stage 1: 搜索
    const s0 = Date.now();
    const intent = inferSearchMode(query, explicitMode);
    let searchRun = await runRankedSearchPipeline({
      query,
      intent,
      limit: searchLimit,
      language: "auto",
      supplement: supplement && intent.supplement,
    });
    let allSearchResults = searchRun.results;
    let fallbackQuery = "";
    if (searchRun.rankedBase.length === 0 || allSearchResults.length === 0) {
      const simplified = simplifySearchQuery(query);
      if (simplified && simplified !== query.trim()) {
        const fallbackRun = await runRankedSearchPipeline({
          query: simplified,
          intent,
          limit: searchLimit,
          language: "auto",
          supplement: supplement && intent.supplement,
        });
        if (
          fallbackRun.rankedBase.length > searchRun.rankedBase.length ||
          fallbackRun.results.length > allSearchResults.length
        ) {
          searchRun = fallbackRun;
          allSearchResults = fallbackRun.results;
          fallbackQuery = simplified;
        }
      }
    }
    const searchMs = Date.now() - s0;

    // Stage 2: 爬取
    const c0 = Date.now();
    const urls = allSearchResults.slice(0, Math.min(searchLimit, allSearchResults.length)).map((r) => r.cleanUrl);
    const crawlResult = await crawlManager.crawl({
      urls,
      preset: crawlPreset,
      maxTextCharsPerPage: 100000,
    });
    const crawlMs = Date.now() - c0;

    // Stage 3: 构建页面 (crawler 已内置 Readability，无需额外净化)
    const p0 = Date.now();
    const pages: CrawledPage[] = [];
    for (const article of crawlResult.articles) {
      const isSuccess = article.status === "success";
      const isFailed = article.status === "failed" || article.status === "timeout" || article.status === "unreachable";

      pages.push({
        url: article.url,
        title: article.title || "",
        text: article.text || "",
        extractionMode: extraction,
        status: isSuccess ? "success" : isFailed ? "failed" : "partial",
        error: article.error,
        charCount: (article.text || "").length,
        fetchMs: article.durationMs || 0,
      });
    }
    const purifyMs = Date.now() - p0;

    // Stage 4: Evidence Pack
    const e0 = Date.now();
    const successfulPages = pages.filter((p) => p.status === "success" && p.text.length > 200);
    let evidence: EvidencePack | undefined;
    if (successfulPages.length > 0) {
      const evidenceSources = successfulPages.map((p) => ({
        url: p.url,
        title: p.title,
        text: p.text,
      }));
      const evidenceResult = buildEvidencePack(
        query,
        evidenceSources as any,
        { maxPassages: maxEvidencePassages },
      );
      const pack = evidenceResult.pack;
      const estats = evidenceResult.stats;
      evidence = {
        query,
        passages: (pack.passages || []).map((ps) => ({
          text: ps.text,
          sourceUrl: "",
          sourceTitle: "",
          score: ps.score,
          charCount: ps.text.length,
        })),
        claims: (pack.claims || []).map((c) => ({
          text: c.claim,
          sourceUrl: "",
          confidence: c.confidence,
        })),
        gaps: (pack.gaps || []).map((g) => ({
          description: g,
          severity: "minor" as const,
          category: "coverage" as const,
        })),
        nextQueries: pack.nextQueries || [],
        sources: (pack.sources || []).map((s) => ({
          url: s.url,
          title: s.title,
          domain: s.domain,
          passageCount: 0,
          averageScore: 0,
        })),
        stats: {
          totalChunks: estats.totalChunks,
          scoredChunks: 0,
          exactDeduped: estats.exactDuplicatesRemoved,
          nearDeduped: estats.nearDuplicatesRemoved,
          selectedPassages: pack.passages.length,
          claimsFound: pack.claims.length,
          gapsIdentified: pack.gaps?.length || 0,
          totalSources: pack.sources.length,
          processingMs: estats.processingTimeMs,
        },
      };
    }
    const evidenceMs = Date.now() - e0;

    const totalMs = Date.now() - t0;
    const totalBytes = pages.reduce((s, p) => s + (p.charCount || 0), 0);

    const response: ResearchResponse = {
      query,
      mode: intent.mode,
      search: {
        results: allSearchResults.slice(0, searchLimit),
        tookMs: searchMs,
      },
      crawl: {
        pages,
        stats: {
          total: crawlResult.stats.totalUrls,
          succeeded: crawlResult.stats.success,
          failed: crawlResult.stats.failed,
          partial: crawlResult.stats.timeout + crawlResult.stats.skipped,
          totalBytes: 0,
          totalChars: pages.reduce((s, p) => s + p.charCount, 0),
          totalMs: crawlMs,
        },
      },
      evidence,
      totalMs,
      totalBytes,
    };
    if (fallbackQuery) {
      (response.search as any).fallbackQuery = fallbackQuery;
    }

    app.log.info({
      query,
      mode: intent.mode,
      pages: pages.length,
      evidencePassages: evidence?.passages?.length || 0,
      totalMs,
      totalBytes,
    }, "research completed");

    return reply.send(response);
  } catch (err: any) {
    app.log.error({ err }, "research failed");
    return sendRuntimeError(reply, 500, "RESEARCH_FAILED", err.message, { stage: "research" });
  }
});

// ─── Evidence Pack 端点 ───

app.post<{ Body: EvidenceRequest }>("/api/evidence", async (req, reply) => {
  const { query, texts, maxPassages = 30, minScore = 0, dedupSimilarity = 0.85 } = req.body;

  if (!query || !texts || texts.length === 0) {
    return sendRuntimeError(reply, 400, "INVALID_EVIDENCE_INPUT", "query and texts array are required", {}, false);
  }

  try {
    const result = buildEvidencePack(query, texts as any, {
      maxPassages,
    });

    const p = result.pack;
    const s = result.stats;
    const pack: EvidencePack = {
      query,
      passages: (p.passages || []).map((ps) => ({
        text: ps.text,
        sourceUrl: "",
        sourceTitle: "",
        score: ps.score,
        charCount: ps.text.length,
      })),
      claims: (p.claims || []).map((c) => ({
        text: c.claim,
        sourceUrl: "",
        confidence: c.confidence,
      })),
      gaps: (p.gaps || []).map((g) => ({
        description: g,
        severity: "minor" as const,
        category: "coverage" as const,
      })),
      nextQueries: p.nextQueries || [],
      sources: (p.sources || []).map((src) => ({
        url: src.url,
        title: src.title,
        domain: src.domain,
        passageCount: 0,
        averageScore: 0,
      })),
      stats: {
        totalChunks: s.totalChunks,
        scoredChunks: 0,
        exactDeduped: s.exactDuplicatesRemoved,
        nearDeduped: s.nearDuplicatesRemoved,
        selectedPassages: s.finalPassages,
        claimsFound: p.claims.length,
        gapsIdentified: p.gaps?.length || 0,
        totalSources: p.sources.length,
        processingMs: s.processingTimeMs,
      },
    };

    return reply.send(pack);
  } catch (err: any) {
    app.log.error({ err }, "evidence failed");
    return sendRuntimeError(reply, 500, "EVIDENCE_FAILED", err.message, { stage: "evidence" });
  }
});

// ─── 辅助函数 ───

function setCleanUrls(results: any[]) {
  for (const r of results) {
    if (r.url && !r.cleanUrl) {
      r.cleanUrl = cleanUrl(r.url);
    }
  }
}

function dedupeByCleanUrl<T extends { url?: string; cleanUrl?: string; score?: number }>(results: T[]): T[] {
  setCleanUrls(results);
  const byUrl = new Map<string, T>();
  for (const result of results) {
    const key = result.cleanUrl || result.url || "";
    if (!key) continue;
    const existing = byUrl.get(key);
    if (!existing || (result.score || 0) > (existing.score || 0)) {
      byUrl.set(key, result);
    }
  }
  return [...byUrl.values()];
}

// ─── 启动 ───

try {
  await app.listen({ port: PORT, host: "127.0.0.1" });
  console.log(`🐋 hollow-search-core v${VERSION} running on http://127.0.0.1:${PORT}`);
  console.log(`   Endpoints: /health /api/search /api/fetch /api/research /api/evidence`);
} catch (err) {
  app.log.error(err);
  process.exit(1);
}

// 优雅退出
process.on("SIGINT", async () => {
  await app.close();
  process.exit(0);
});

process.on("SIGTERM", async () => {
  await app.close();
  process.exit(0);
});

export default app;
