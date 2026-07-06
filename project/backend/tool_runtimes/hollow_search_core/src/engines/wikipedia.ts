// Wikipedia search engine adapter
// Translated from SearXNG searx/engines/wikipedia.py

import * as cheerio from 'cheerio';
import { EngineAdapter, EngineResponse } from './engine.js';
import { SearchRequest, RawResult, RequestParams, EngineConfig } from '../types.js';

/**
 * Wikipedia engine configuration.
 */
const WIKIPEDIA_CONFIG: EngineConfig = {
  name: 'wikipedia',
  shortcut: 'wp',
  disabled: false,
  weight: 1,
  timeout: 10000,
  categories: ['general'],
};

interface WikiSearchResponse {
  query?: {
    search?: Array<{
      title: string;
      snippet?: string;
      timestamp?: string;
    }>;
  };
  error?: {
    code?: string;
    info?: string;
  };
}

/**
 * Wikipedia search engine adapter.
 *
 * Uses the Wikipedia search API rather than exact-title summary lookup.
 *
 * Request: GET https://{lang}.wikipedia.org/w/api.php?action=query&list=search...
 * Response: JSON
 */
export class WikipediaEngine extends EngineAdapter {
  readonly name = 'wikipedia';
  readonly config: EngineConfig;

  constructor(config: EngineConfig = WIKIPEDIA_CONFIG) {
    super();
    this.config = config;
  }

  buildRequest(query: string, req: SearchRequest): RequestParams {
    const language = req.language && req.language !== 'auto' ? req.language : 'en';
    const params = new URLSearchParams({
      action: 'query',
      list: 'search',
      srsearch: query,
      srlimit: String(req.limit ?? 10),
      format: 'json',
      origin: '*',
    });

    return {
      query,
      pageno: req.pageno ?? 1,
      safesearch: (req.safesearch ?? 0) as 0 | 1 | 2,
      time_range: req.timeRange,
      language,
      headers: {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.0',
        Accept: 'application/json; charset=utf-8;q=0.9, */*;q=0.1',
        'Accept-Language': 'en-US,en;q=0.5',
        'Api-User-Agent': 'Mini-SearXNG/1.0',
        Connection: 'keep-alive',
      },
      cookies: {},
      method: 'GET',
      url: `https://${language}.wikipedia.org/w/api.php?${params.toString()}`,
    };
  }

  async parseResponse(resp: EngineResponse, params: RequestParams): Promise<RawResult[]> {
    // Handle 404 and 400 gracefully -> return empty results
    if (resp.status === 404 || resp.status === 400) {
      return [];
    }

    // Handle non-OK status codes
    if (resp.status < 200 || resp.status >= 300) {
      throw new Error(`Wikipedia API returned status ${resp.status}`);
    }

    const body = await resp.json() as WikiSearchResponse;

    // If the API returned a detail error message
    if (body.error) {
      return [];
    }

    const language = params.language && params.language !== 'auto' ? params.language : 'en';
    const pages = body.query?.search || [];
    return pages
      .map((page, index) => {
        const title = cheerio.load(page.title || '').text();
        const snippet = cheerio.load(page.snippet || '').text();
        return {
          title,
          url: `https://${language}.wikipedia.org/wiki/${encodeURIComponent(title.replace(/\s+/g, '_'))}`,
          content: snippet || undefined,
          publishedDate: page.timestamp,
          position: index + 1,
        };
      })
      .filter((r) => r.title && r.url);
  }
}
