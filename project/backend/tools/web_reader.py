"""Reader-view builder — the "去广告 / 排版" brain for in-app browsing.

Given a page's raw HTML, produce AI-layout-ready reading content: title, byline,
cleaned main text, ordered reading blocks, de-duplicated absolute image and link
lists, with ads / nav / boilerplate stripped. Pure functions over Scrapling's
``Selector`` (lxml under the hood) — never raise; on failure return a minimal dict.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin, urlparse

from core.logging import get_logger

logger = get_logger(__name__)

# class/id substrings that mark non-content chrome (ads, nav, social, etc.)
_AD_PATTERN = re.compile(
    r"(?:^|[-_ ])(ads?|advert|advertisement|banner|promo|sponsor|sponsored|cookie|"
    r"consent|subscribe|newsletter|signup|popup|modal|overlay|share|social|related|"
    r"recommend|recirc|comment|disqus|sidebar|breadcrumb|menu|masthead|pager|"
    r"pagination|widget|cta)(?:$|[-_ \d])",
    re.I,
)
_STRIP_TAGS = {
    "script", "style", "noscript", "nav", "aside", "footer", "header",
    "form", "iframe", "svg", "button", "input", "select", "template",
}
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_CONTAINER_TAGS = {"div", "section", "main", "article", "figure", "figcaption", "span"}
_TINY_IMG = re.compile(r"(?:^|[/_-])(1x1|pixel|spacer|blank|tracking|beacon)\b", re.I)
_MAX_DEPTH = 25


def _first_text(page: Any, selectors: list[str]) -> str:
    """Return the first non-empty match across a list of CSS selectors."""
    for sel in selectors:
        try:
            hits = page.css(sel)
        except Exception:
            continue
        for hit in hits:
            text = str(hit).strip()
            if text:
                return text
    return ""


def _is_ad(node: Any) -> bool:
    try:
        attrib = node.attrib or {}
    except Exception:
        return False
    blob = f"{attrib.get('class', '')} {attrib.get('id', '')} {attrib.get('role', '')}"
    if not blob.strip():
        return False
    if "main" in blob.lower() and attrib.get("role") == "main":
        return False
    return bool(_AD_PATTERN.search(blob))


def _abs_img(src: str | None, base_url: str) -> str | None:
    if not src:
        return None
    src = src.strip()
    if not src or src.startswith("data:"):
        return None
    absu = urljoin(base_url, src)
    if _TINY_IMG.search(absu):
        return None
    if not urlparse(absu).scheme.startswith("http"):
        return None
    return absu


def _abs_link(href: str | None, base_url: str, base_host: str) -> tuple[str, bool] | None:
    if not href:
        return None
    href = href.strip()
    if not href or href.startswith(("javascript:", "mailto:", "tel:", "#")):
        return None
    absu = urljoin(base_url, href)
    parsed = urlparse(absu)
    if parsed.scheme not in ("http", "https"):
        return None
    external = bool(parsed.netloc) and parsed.netloc != base_host
    return absu, external


def _pick_main(page: Any) -> Any:
    """Choose the main content container: article > main > [role=main] > body > page."""
    for sel in ("article", "main", '[role="main"]', "body"):
        try:
            hits = page.css(sel)
        except Exception:
            hits = []
        if hits:
            return hits[0]
    return page


def build_reader_view(html: str, base_url: str = "", *, max_chars: int = 20000) -> dict[str, Any]:
    """Extract clean, AI-layout-ready reading content from a page's HTML."""
    blank = {
        "title": "", "byline": None, "site_name": None, "lang": None, "excerpt": "",
        "text": "", "blocks": [], "images": [], "links": [], "removed_ads": 0, "word_count": 0,
    }
    if not html:
        return {**blank, "error": "empty html"}

    try:
        from scrapling.parser import Selector
    except Exception as exc:
        return {**blank, "error": f"scrapling not installed: {exc}"}

    try:
        page = Selector(content=html, url=base_url)
        base_host = urlparse(base_url).netloc if base_url else ""

        title = _first_text(page, ['meta[property="og:title"]::attr(content)', "title::text", "h1::text"])
        byline = _first_text(page, [
            'meta[name="author"]::attr(content)', '[rel="author"]::text', ".author::text", ".byline::text",
        ]) or None
        site_name = _first_text(page, ['meta[property="og:site_name"]::attr(content)']) or (base_host or None)
        lang = _first_text(page, ["html::attr(lang)"]) or None
        excerpt = _first_text(page, [
            'meta[name="description"]::attr(content)', 'meta[property="og:description"]::attr(content)',
        ])

        main = _pick_main(page)

        blocks: list[dict[str, Any]] = []
        images: list[dict[str, str]] = []
        seen_img: set[str] = set()
        removed = {"n": 0}

        def register_image(node: Any, *, as_block: bool) -> None:
            try:
                attrib = node.attrib or {}
                src = _abs_img(
                    attrib.get("src") or attrib.get("data-src") or attrib.get("data-original"),
                    base_url,
                )
            except Exception:
                src = None
            if not src or src in seen_img:
                return
            alt = ""
            try:
                alt = (node.attrib.get("alt") or "").strip()
            except Exception:
                pass
            seen_img.add(src)
            images.append({"src": src, "alt": alt})
            if as_block:
                blocks.append({"type": "image", "src": src, "alt": alt})

        def walk(node: Any, depth: int) -> None:
            if depth > _MAX_DEPTH:
                return
            try:
                children = node.children
            except Exception:
                return
            for child in children:
                tag = getattr(child, "tag", None)
                if not isinstance(tag, str):
                    continue
                tag = tag.lower()
                if tag in _STRIP_TAGS:
                    removed["n"] += 1
                    continue
                if _is_ad(child):
                    removed["n"] += 1
                    continue
                if tag in _HEADING_TAGS:
                    text = " ".join((child.get_all_text() or "").split())
                    if text:
                        blocks.append({"type": "heading", "level": int(tag[1]), "text": text})
                elif tag == "p":
                    text = " ".join((child.get_all_text() or "").split())
                    if text:
                        blocks.append({"type": "paragraph", "text": text})
                elif tag == "img":
                    register_image(child, as_block=True)
                elif tag == "blockquote":
                    text = " ".join((child.get_all_text() or "").split())
                    if text:
                        blocks.append({"type": "quote", "text": text})
                elif tag in ("ul", "ol"):
                    items = []
                    try:
                        for li in child.css("li"):
                            t = " ".join((li.get_all_text() or "").split())
                            if t:
                                items.append(t)
                    except Exception:
                        pass
                    if items:
                        blocks.append({"type": "list", "ordered": tag == "ol", "items": items})
                elif tag in _CONTAINER_TAGS:
                    walk(child, depth + 1)
                # other inline/unknown tags are ignored

        walk(main, 0)

        # Comprehensive image sweep — catches <img> nested inside <a>/<figure>/
        # <picture> that the ordered block walk skips, so images[] is complete.
        try:
            for img_node in main.css("img"):
                register_image(img_node, as_block=False)
        except Exception:
            pass

        # Links from the main container (deduped, absolute).
        links: list[dict[str, Any]] = []
        seen_href: set[str] = set()
        try:
            for a in main.css("a"):
                resolved = _abs_link(a.attrib.get("href") if hasattr(a, "attrib") else None, base_url, base_host)
                if not resolved:
                    continue
                href, external = resolved
                if href in seen_href:
                    continue
                seen_href.add(href)
                links.append({"href": href, "text": a.get_all_text().strip(), "external": external})
        except Exception:
            pass

        text = " ".join((main.get_all_text() or "").split())
        word_count = len(text.split())

        return {
            "title": title,
            "byline": byline,
            "site_name": site_name,
            "lang": lang,
            "excerpt": excerpt,
            "text": text[:max_chars],
            "blocks": blocks,
            "images": images,
            "links": links,
            "removed_ads": removed["n"],
            "word_count": word_count,
        }
    except Exception as exc:
        logger.warning("build_reader_view failed for %s: %s", base_url, exc)
        fallback_text = ""
        try:
            fallback_text = " ".join((Selector(content=html, url=base_url).get_all_text() or "").split())[:max_chars]
        except Exception:
            pass
        return {**blank, "text": fallback_text, "error": str(exc)[:500]}


def reader_to_markdown(view: dict[str, Any]) -> str:
    """Render a reader-view dict to clean markdown for AI formatting / display."""
    if not isinstance(view, dict):
        return ""
    lines: list[str] = []
    title = view.get("title") or ""
    if title:
        lines.append(f"# {title}")
    byline = view.get("byline")
    site = view.get("site_name")
    meta_bits = [b for b in (byline, site) if b]
    if meta_bits:
        lines.append(f"*{' · '.join(meta_bits)}*")
    excerpt = view.get("excerpt")
    if excerpt:
        lines.append(f"> {excerpt}")
    if lines:
        lines.append("")

    for block in view.get("blocks", []) or []:
        btype = block.get("type")
        if btype == "heading":
            lines.append(f"{'#' * min(max(int(block.get('level', 2)), 1), 6)} {block.get('text', '')}")
        elif btype == "paragraph":
            lines.append(block.get("text", ""))
        elif btype == "image":
            lines.append(f"![{block.get('alt', '')}]({block.get('src', '')})")
        elif btype == "quote":
            lines.append(f"> {block.get('text', '')}")
        elif btype == "list":
            ordered = block.get("ordered")
            for i, item in enumerate(block.get("items", []), start=1):
                lines.append(f"{i}. {item}" if ordered else f"- {item}")
        lines.append("")

    links = view.get("links") or []
    if links:
        lines.append("## Links")
        for link in links:
            label = link.get("text") or link.get("href", "")
            tag = " ↗" if link.get("external") else ""
            lines.append(f"- [{label}]({link.get('href', '')}){tag}")

    return "\n".join(lines).strip()
