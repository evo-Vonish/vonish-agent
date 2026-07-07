"""PreviewRenderer — SlideIR -> per-page PNG via Pillow.

We render previews from the *same* SlideIR the .pptx is built from, so the
preview is a faithful proxy for the file (and for what the Validator checked).
This avoids a LibreOffice/headless-Office dependency entirely.

A ``PreviewProvider`` interface is exposed so a higher-fidelity provider
(LibreOffice, headless renderer) can be slotted in later without touching
callers.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageDraw, ImageFont

from .image_assets import fit_image_to_box, resolve_image_source
from .schema import (
    PX_PER_PT,
    Align,
    ChartContent,
    SlideElement,
    SlideIR,
    ThemeTokens,
    VAlign,
)
from .text_metrics import TEXT_INSET_X, TEXT_INSET_Y, _is_wide

# Font resolution -----------------------------------------------------------
# A missing CJK font is the #1 cause of garbled (tofu) previews on Linux cloud
# hosts. Pillow needs a real TTF/TTC/OTF file path; ImageFont.load_default()
# renders a tiny Latin-only bitmap that CANNOT draw CJK. So we probe hard
# (explicit paths → recursive glob → fontconfig) and warn loudly on failure.
import glob as _glob
import shutil as _shutil
import subprocess as _subprocess

from core.logging import get_logger as _get_logger

_flog = _get_logger(__name__)

_SANS_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\msyhl.ttc", r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc", r"C:\Windows\Fonts\Deng.ttf",
    # Linux: fonts-noto-cjk (path/name varies by distro & package version)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    # WenQuanYi (small, common on minimal images), Source Han
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/source-han-sans/SourceHanSansSC-Regular.otf",
    "/System/Library/Fonts/PingFang.ttc",
]
_SANS_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
]
_MONO_CANDIDATES = [
    r"C:\Windows\Fonts\consola.ttf", r"C:\Windows\Fonts\cour.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]
# Recursive-glob patterns (catch distro/version filename drift under font dirs)
_CJK_GLOBS = [
    "/usr/share/fonts/**/NotoSansCJK*.*",
    "/usr/share/fonts/**/NotoSerifCJK*.*",
    "/usr/share/fonts/**/SourceHanSans*.*",
    "/usr/share/fonts/**/wqy*.*",
    "/usr/local/share/fonts/**/*CJK*.*",
]


def _first_existing(paths: list[str]) -> str | None:
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def _glob_cjk() -> str | None:
    for pattern in _CJK_GLOBS:
        for hit in sorted(_glob.glob(pattern, recursive=True)):
            if hit.lower().endswith((".ttc", ".ttf", ".otf", ".otc")):
                return hit
    return None


def _fc_match_cjk() -> str | None:
    """Ask fontconfig for a CJK-capable font file (last resort on Linux)."""
    if not _shutil.which("fc-match"):
        return None
    for family in ("Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "sans-serif:lang=zh"):
        try:
            out = _subprocess.run(
                ["fc-match", "-f", "%{file}", family],
                capture_output=True, text=True, timeout=5,
            )
            path = (out.stdout or "").strip()
            if path and os.path.exists(path):
                return path
        except Exception:
            continue
    return None


def _resolve_sans() -> str | None:
    return _first_existing(_SANS_CANDIDATES) or _glob_cjk() or _fc_match_cjk()


_RESOLVED = {
    "sans": _resolve_sans(),
    "sans_bold": _first_existing(_SANS_BOLD_CANDIDATES) or _resolve_sans(),
    "mono": _first_existing(_MONO_CANDIDATES),
}

if not _RESOLVED["sans"]:
    _flog.error(
        "PPT preview: NO CJK-capable font found — previews will render CJK text as "
        "tofu/garbled boxes. Install one (Debian/Ubuntu: `apt-get install -y "
        "fonts-noto-cjk`) or mount a .ttc/.otf and rebuild the image."
    )
_FONT_CACHE: dict[tuple[str, int, bool], ImageFont.FreeTypeFont] = {}


def _font(kind: str, size_px: int, bold: bool) -> ImageFont.FreeTypeFont:
    size_px = max(6, int(round(size_px)))
    key = (kind, size_px, bold)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    if kind == "code":
        path = _RESOLVED["mono"] or _RESOLVED["sans"]
    else:
        path = _RESOLVED["sans_bold"] if bold else _RESOLVED["sans"]
    try:
        font = ImageFont.truetype(path, size_px) if path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def fonts_available() -> bool:
    return bool(_RESOLVED["sans"])


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: float) -> list[str]:
    out: list[str] = []
    for para in text.split("\n"):
        if para == "":
            out.append("")
            continue
        line = ""
        i = 0
        tokens: list[str] = []
        buf = ""
        for ch in para:
            if _is_wide(ch) or ch in "，。！？；：、（）【】《》":
                if buf:
                    tokens.append(buf); buf = ""
                tokens.append(ch)
            elif ch == " ":
                buf += ch; tokens.append(buf); buf = ""
            else:
                buf += ch
        if buf:
            tokens.append(buf)
        for tok in tokens:
            trial = line + tok
            if draw.textlength(trial, font=font) > max_w and line:
                out.append(line.rstrip())
                line = tok if tok.strip() else ""
            else:
                line = trial
        out.append(line.rstrip())
    return out


class PreviewProvider(Protocol):
    def render_slide(self, ir: SlideIR, tokens: ThemeTokens, scale: float) -> Image.Image: ...


class PillowPreviewProvider:
    """Default provider: deterministic SlideIR -> PNG, no external office."""

    def render_slide(self, ir: SlideIR, tokens: ThemeTokens, scale: float = 1.0,
                     workspace_root=None) -> Image.Image:
        W = int(ir.canvas.width * scale)
        H = int(ir.canvas.height * scale)
        img = Image.new("RGB", (W, H), _hex(ir.background.color))
        draw = ImageDraw.Draw(img)
        for el in sorted(ir.elements, key=lambda e: e.z_index):
            self._draw(draw, el, tokens, scale, img, workspace_root)
        return img

    def _draw(self, draw, el: SlideElement, tokens: ThemeTokens, scale: float,
              canvas: Image.Image | None = None, workspace_root=None) -> None:
        t = el.type.value
        if t == "group":
            for c in sorted(el.children, key=lambda e: e.z_index):
                self._draw(draw, c, tokens, scale, canvas, workspace_root)
            return
        b = el.bbox
        x0, y0 = b.x * scale, b.y * scale
        x1, y1 = b.x2 * scale, b.y2 * scale
        if t == "image":
            self._draw_image(draw, el, scale, canvas, workspace_root)
            return
        if t in ("shape", "line"):
            st = el.shape_style
            fill = _hex(st.fill) if st and st.fill else None
            outline = _hex(st.stroke) if st and st.stroke and st.strokeWidth else None
            width = int(round((st.strokeWidth if st else 0) * scale)) or 1
            if el.shape_type and el.shape_type.value == "ellipse":
                draw.ellipse([x0, y0, x1, y1], fill=fill, outline=outline, width=width)
            else:
                radius = (st.radius if st else 0) * scale
                if radius > 0:
                    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill,
                                           outline=outline, width=width)
                else:
                    draw.rectangle([x0, y0, x1, y1], fill=fill, outline=outline, width=width)
            if el.text:
                self._draw_text(draw, el, tokens, scale)
        elif t == "text":
            self._draw_text(draw, el, tokens, scale)
        elif t == "chart":
            self._draw_chart(draw, el, tokens, scale)

    def _draw_text(self, draw, el: SlideElement, tokens: ThemeTokens, scale: float) -> None:
        ts = el.text_style
        if not ts or not (el.text or "").strip():
            return
        b = el.bbox
        size_px = int(round(ts.fontSize * PX_PER_PT * scale))
        kind = ts.role if ts.role in ("heading", "body", "code") else "body"
        # The mono font lacks CJK glyphs; for code containing CJK, fall back to
        # the CJK sans so the preview shows real characters, not tofu boxes.
        if kind == "code" and any(_is_wide(c) for c in el.text):
            kind = "body"
        font = _font(kind, size_px, ts.bold)
        inner_x = (b.x + TEXT_INSET_X) * scale
        inner_w = (b.width - 2 * TEXT_INSET_X) * scale
        inner_y = (b.y + TEXT_INSET_Y) * scale
        inner_h = (b.height - 2 * TEXT_INSET_Y) * scale
        lines = _wrap(draw, el.text, font, inner_w)
        line_h = size_px * ts.lineHeight
        block_h = size_px * 1.16 + max(0, len(lines) - 1) * line_h
        if ts.valign == VAlign.MIDDLE:
            cy = inner_y + max(0, (inner_h - block_h) / 2)
        elif ts.valign == VAlign.BOTTOM:
            cy = inner_y + max(0, inner_h - block_h)
        else:
            cy = inner_y
        color = _hex(ts.color)
        for line in lines:
            lw = draw.textlength(line, font=font)
            if ts.align == Align.CENTER:
                lx = inner_x + (inner_w - lw) / 2
            elif ts.align == Align.RIGHT:
                lx = inner_x + (inner_w - lw)
            else:
                lx = inner_x
            draw.text((lx, cy), line, font=font, fill=color)
            cy += line_h

    def _draw_chart(self, draw, el: SlideElement, tokens: ThemeTokens, scale: float) -> None:
        chart: ChartContent = el.chart or ChartContent()
        b = el.bbox
        x0, y0 = b.x * scale, b.y * scale
        w, h = b.width * scale, b.height * scale
        pad = 16 * scale
        plot_x0 = x0 + pad * 2.2
        plot_y0 = y0 + pad
        plot_x1 = x0 + w - pad
        plot_y1 = y0 + h - pad * 2.2
        palette = [_hex(c) for c in (tokens.chart or [tokens.accent])]
        axis = _hex(tokens.textMuted)
        draw.line([plot_x0, plot_y0, plot_x0, plot_y1], fill=axis, width=max(1, int(scale)))
        draw.line([plot_x0, plot_y1, plot_x1, plot_y1], fill=axis, width=max(1, int(scale)))
        cats = chart.categories or []
        series = chart.series or []
        if not cats or not series:
            return
        max_v = max((max(s.values) for s in series if s.values), default=1.0) or 1.0
        n_cat = len(cats)
        n_ser = len(series)
        group_w = (plot_x1 - plot_x0) / max(1, n_cat)
        if chart.type in ("line", "area"):
            for si, s in enumerate(series):
                pts = []
                for ci, v in enumerate(s.values[:n_cat]):
                    px = plot_x0 + group_w * (ci + 0.5)
                    py = plot_y1 - (v / max_v) * (plot_y1 - plot_y0)
                    pts.append((px, py))
                if len(pts) > 1:
                    draw.line(pts, fill=palette[si % len(palette)], width=max(2, int(2 * scale)))
        else:  # column / bar / pie -> draw as columns for the thumbnail
            bar_w = group_w / (n_ser + 1)
            font = _font("body", int(10 * scale), False)
            for ci in range(n_cat):
                for si, s in enumerate(series):
                    if ci >= len(s.values):
                        continue
                    v = s.values[ci]
                    bx0 = plot_x0 + group_w * ci + bar_w * (si + 0.5)
                    bh = (v / max_v) * (plot_y1 - plot_y0)
                    draw.rectangle([bx0, plot_y1 - bh, bx0 + bar_w, plot_y1],
                                   fill=palette[si % len(palette)])
                label = str(cats[ci])
                lw = draw.textlength(label, font=font)
                draw.text((plot_x0 + group_w * ci + (group_w - lw) / 2, plot_y1 + 4 * scale),
                          label, font=font, fill=axis)


    def _draw_image(self, draw, el: SlideElement, scale: float,
                    canvas: Image.Image | None, workspace_root=None) -> None:
        """Paste a fitted bitmap into the slide image; degrade to a placeholder.

        Mirrors the .pptx renderer: the source is crop+fit+opacity-processed to
        the box size, then composited. A missing/unreadable source or any Pillow
        error draws a neutral placeholder box instead of crashing the preview.
        """
        b = el.bbox
        bw = max(1, int(round(b.width * scale)))
        bh = max(1, int(round(b.height * scale)))
        ox, oy = int(round(b.x * scale)), int(round(b.y * scale))
        img = el.image
        src = resolve_image_source(img, workspace_root)
        if src is not None and img is not None and canvas is not None:
            fitted = fit_image_to_box(
                src, b.width, b.height, fit=img.fit, opacity=img.opacity,
                crop=img.crop, scale=scale)
            if fitted is not None:
                try:
                    canvas.paste(fitted, (ox, oy), fitted)
                    return
                except Exception:
                    pass  # fall through to placeholder
        # placeholder: light grey box with a thin border + alt label
        x0, y0 = b.x * scale, b.y * scale
        x1, y1 = b.x2 * scale, b.y2 * scale
        draw.rectangle([x0, y0, x1, y1], fill=_hex("#E5E7EB"),
                       outline=_hex("#9CA3AF"), width=max(1, int(scale)))
        alt = (img.alt_text if img and img.alt_text else "image")
        try:
            font = _font("body", int(12 * scale), False)
            label = f"[{alt}]"
            lw = draw.textlength(label, font=font)
            draw.text((x0 + (bw - lw) / 2, y0 + bh / 2 - 6 * scale),
                      label, font=font, fill=_hex("#6B7280"))
        except Exception:
            pass


def _hex(color: str | None, fallback: str = "#000000") -> tuple[int, int, int]:
    h = (color or fallback).lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = fallback.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


_provider = PillowPreviewProvider()


def render_previews(slides: list[SlideIR], tokens: ThemeTokens, out_dir: str | Path,
                    *, scale: float = 1.0, prefix: str = "slide",
                    workspace_root=None) -> list[str]:
    """Render each slide to ``out_dir/<prefix>-NN.png``; return relative file names."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for ir in slides:
        img = _provider.render_slide(ir, tokens, scale, workspace_root=workspace_root)
        name = f"{prefix}-{ir.slide_index:02d}.png"
        img.save(str(out / name), "PNG")
        names.append(name)
    return names
