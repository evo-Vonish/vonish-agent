// Reader service — calls the backend /api/reader endpoint to fetch a clean,
// ad-stripped reader view of a URL (Scrapling-backed). Powers the in-app
// "click a link, read it here instead of navigating away" experience.

export interface ReaderImage {
  src: string;
  alt: string;
}

export interface ReaderLink {
  href: string;
  text: string;
  external: boolean;
}

export interface ReaderView {
  success: boolean;
  url: string;
  final_url?: string;
  status?: number | null;
  tier_used?: string;
  title?: string | null;
  byline?: string | null;
  site_name?: string | null;
  lang?: string | null;
  excerpt?: string | null;
  word_count?: number;
  removed_ads?: number;
  images?: ReaderImage[];
  links?: ReaderLink[];
  blocks?: unknown[];
  markdown?: string;
  error?: string;
}

export interface ReaderOptions {
  render?: boolean;   // render JS (SPA / dynamic pages) via a real browser
  stealth?: boolean;  // anti-bot / Cloudflare escalation
  maxChars?: number;
}

export async function fetchReaderView(url: string, opts: ReaderOptions = {}): Promise<ReaderView> {
  try {
    const response = await fetch('/api/reader', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        url,
        render: opts.render ?? false,
        stealth: opts.stealth ?? false,
        max_chars: opts.maxChars ?? 20000,
      }),
    });
    if (!response.ok) {
      const detail = await response.text().catch(() => '');
      return { success: false, url, error: detail?.slice(0, 500) || `Reader failed: HTTP ${response.status}` };
    }
    return (await response.json()) as ReaderView;
  } catch (e) {
    return { success: false, url, error: e instanceof Error ? e.message : String(e) };
  }
}
