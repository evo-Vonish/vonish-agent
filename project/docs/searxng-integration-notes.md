# SearXNG Integration Notes

## Local Source

- Upstream: `https://github.com/searxng/searxng.git`
- Local Git object store: `external/searxng`
- Exported Windows-readable research subset: `external/searxng-src`
- Commit: `747cec4`

SearXNG contains a few deployment template paths with `:` in the filename. Git for Windows cannot check those paths out to NTFS. The local copy therefore keeps the upstream repository as a no-checkout Git object store and exports only the source/documentation subset needed for research.

## What SearXNG Is

SearXNG is a Python AGPL-3.0-or-later metasearch engine. Its value for VonishAgent is the search architecture and engine knowledge:

- 247 Python engine adapter files in `searx/engines`
- 341 configured engine entries in `searx/settings.yml`
- Query model in `searx/search/models.py`
- Online processor contract in `searx/search/processors/online.py`
- Result de-duplication, scoring, grouping, and unresponsive engine tracking in `searx/results.py`
- URL tracker cleanup and result filters in `searx/plugins`

## License Boundary

SearXNG is AGPL. Do not copy large chunks of implementation directly into proprietary or differently licensed code unless we intentionally accept AGPL obligations. Safer paths:

1. Use SearXNG as a separate optional local service.
2. Reimplement selected engine behavior in TypeScript using SearXNG as behavioral research, not copied code.
3. Keep any directly derived adapter file clearly attributed and isolated.

## Fit With Current Runtime

Current VonishAgent search runtime lives at:

`project/backend/tool_runtimes/hollow_search_core`

It already has the right skeleton:

- `src/engines/engine.ts`: TypeScript engine adapter contract.
- `src/search/orchestrator.ts`: parallel engine execution and per-engine failure isolation.
- `src/search/merger.ts`: merge and de-duplicate.
- `src/search/result-ranker.ts`: quality ranking.
- `src/search/url-normalizer.ts`: tracking parameter cleanup.
- `src/crawler`: fetch and extraction.
- `src/evidence`: evidence pack construction.

This means we should not port the SearXNG web app. We should expand our existing runtime with SearXNG-inspired engine adapters and ranking/filter rules.

## Do Not Port

- Flask web app and UI
- Docker and install scripts
- Valkey/Redis deployment setup
- Rate limiter/admin service
- HTML templates and static assets
- Browser-facing preferences UI
- Offline database engines unless later needed

## First Engines To Port

General/search:

- `brave`
- `duckduckgo`
- `bing`
- `google`
- `wikipedia`
- `qwant`
- `startpage`
- `yahoo`

China/media:

- `baidu`
- `sogou`
- `bilibili`
- `acfun`

Academic/dev:

- `arxiv`
- `pubmed`
- `semantic_scholar`
- `openalex`
- `github`
- `github_code`
- `gitlab`
- `stackexchange`

## Suggested Implementation Plan

1. Add a SearXNG-inspired engine registry file in TypeScript.
2. Add engine capability metadata: category, paging, time range, safe search, locale, timeout, reliability.
3. Port 5-8 low-risk engines first and keep the existing adapter interface.
4. Add SearXNG-style result metadata: positions, engines, unresponsive engines, suggestions, corrections.
5. Improve merger scoring using repeated-engine hits and source position.
6. Move tracker cleanup rules into `url-normalizer.ts`.
7. Add per-engine failure budget so one bad source does not create red-card spam.
8. Expose engine/category preferences in the tool management panel.
9. Add smoke tests for each engine with stable parser fixtures.
10. Only after stability, wire these engines into `research_search` and `deep_research`.

## Practical Conclusion

SearXNG is not a drop-in replacement for our current search runtime. It is best treated as an engine knowledge base. The fastest high-quality path is to keep VonishAgent's TypeScript runtime and progressively add SearXNG-derived adapters, engine metadata, result scoring, and privacy filters.
