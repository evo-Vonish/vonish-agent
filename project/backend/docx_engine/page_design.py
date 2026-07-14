"""CanvasPage renderer for editable DOCX cover, chapter, and closing pages.

CanvasPages deliberately render decoration only.  Their image is anchored
behind normal Word paragraphs, so visual composition is reliable in Word/WPS
while the title and copy remain native, selectable, and editable.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

from .schema import DocTheme, PageDesign, PageSetup


def _rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    raw = (value or "").strip().lstrip("#")
    if len(raw) != 6:
        return fallback
    try:
        return tuple(int(raw[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return fallback


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    amount = max(0.0, min(1.0, amount))
    return tuple(round(a * (1 - amount) + b * amount) for a, b in zip(first, second))


def _page_size(page: PageSetup) -> tuple[int, int]:
    # 150 dpi is crisp enough for Office and keeps the DOCX size reasonable.
    if page.pageSize == "Letter":
        width, height = 1275, 1650
    else:
        width, height = 1240, 1754
    return (height, width) if page.orientation == "landscape" else (width, height)


def _px(pt: float) -> int:
    return max(1, round(float(pt) * 150 / 72))


def _resolve_background(path: str, workspace_root: Optional[str]) -> Optional[Path]:
    if not path:
        return None
    candidate = Path(path).expanduser()
    root = Path(workspace_root).resolve() if workspace_root else None
    if not candidate.is_absolute() and root is not None:
        candidate = root / candidate
    try:
        candidate = candidate.resolve()
    except OSError:
        return None
    if root is not None:
        try:
            candidate.relative_to(root)
        except ValueError:
            return None
    return candidate if candidate.is_file() else None


def _photo_layer(path: Path, width: int, height: int, fit: str) -> Optional[Image.Image]:
    try:
        with Image.open(path) as source:
            image = source.convert("RGBA")
    except (OSError, ValueError):
        return None
    if fit == "contain":
        image.thumbnail((width, height), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (width, height), (250, 249, 246, 255))
        canvas.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))
        return canvas
    ratio = max(width / image.width, height / image.height)
    resized = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.Resampling.LANCZOS)
    left = max(0, (resized.width - width) // 2)
    top = max(0, (resized.height - height) // 2)
    return resized.crop((left, top, left + width, top + height))


def _gradient_layer(width: int, height: int, *, paper: tuple[int, int, int], ink: tuple[int, int, int],
                    accent: tuple[int, int, int], strength: float, kind: str) -> Image.Image:
    image = Image.new("RGBA", (width, height), paper + (255,))
    draw = ImageDraw.Draw(image, "RGBA")
    strength = max(0.0, min(1.0, strength))
    top = _mix(paper, ink, 0.018 + strength * 0.13)
    bottom = _mix(paper, accent, 0.045 + strength * (0.26 if kind == "cover" else 0.20))
    for y in range(height):
        ratio = y / max(1, height - 1)
        draw.line((0, y, width, y), fill=_mix(top, bottom, ratio) + (255,))
    return image


def _draw_border(draw: ImageDraw.ImageDraw, width: int, height: int, *, ink: tuple[int, int, int],
                 accent: tuple[int, int, int], border_px: int, accent_alpha: int) -> None:
    if border_px <= 0:
        return
    inset = max(border_px * 2, int(width * 0.027))
    draw.rounded_rectangle((inset, inset, width - inset, height - inset), radius=border_px * 3,
                           outline=ink + (min(110, accent_alpha),), width=border_px)
    draw.line((inset, int(height * .18), int(width * .45), int(height * .18)),
              fill=accent + (accent_alpha,), width=border_px)


def _draw_cover_editorial(draw: ImageDraw.ImageDraw, width: int, height: int, *, ink, accent,
                          muted, line_px: int, accent_alpha: int) -> None:
    draw.polygon([(int(width * .73), 0), (width, 0), (width, int(height * .48))], fill=accent + (accent_alpha // 2,))
    arc_box = (-int(width * .39), int(height * .57), int(width * .80), int(height * 1.76))
    draw.arc(arc_box, 204, 365, fill=ink + (min(130, accent_alpha),), width=line_px * 5)
    draw.arc(tuple(v + line_px * 15 for v in arc_box), 204, 365,
             fill=accent + (min(180, accent_alpha + 30),), width=max(1, line_px * 2))
    draw.line((int(width * .13), int(height * .18), int(width * .84), int(height * .18)),
              fill=muted + (min(105, accent_alpha),), width=line_px)


def _draw_chapter_brief(draw: ImageDraw.ImageDraw, width: int, height: int, *, ink, accent,
                        line_px: int, accent_alpha: int) -> None:
    band = int(width * .14)
    draw.rectangle((0, 0, band, height), fill=ink + (220,))
    step = max(int(width * .075), line_px * 12)
    for x in range(band + step, width, step):
        draw.line((x, 0, x, height), fill=ink + (24,), width=max(1, line_px // 2))
    for y in range(step, height, step):
        draw.line((band, y, width, y), fill=accent + (22,), width=max(1, line_px // 2))
    draw.rectangle((int(width * .68), int(height * .09), int(width * .90), int(height * .29)),
                   outline=accent + (accent_alpha,), width=line_px * 2)


def _draw_closing_impact(draw: ImageDraw.ImageDraw, width: int, height: int, *, ink, accent,
                         line_px: int, accent_alpha: int) -> None:
    top = int(height * .67)
    draw.polygon([(0, top), (int(width * .42), int(height * .58)), (width, top), (width, height), (0, height)],
                 fill=ink + (82,))
    for multiplier, alpha in ((1.00, accent_alpha), (1.22, accent_alpha // 2), (1.46, accent_alpha // 3)):
        radius = int(width * .26 * multiplier)
        cx, cy = int(width * .80), int(height * .78)
        draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius),
                     outline=accent + (alpha,), width=line_px * 2)
    draw.line((int(width * .12), int(height * .48), int(width * .72), int(height * .48)),
              fill=accent + (accent_alpha,), width=line_px)


def render_page_design_png(
    *,
    design: PageDesign,
    theme: DocTheme,
    page: PageSetup,
    workspace_root: Optional[str] = None,
) -> bytes:
    """Build a CanvasPage background from theme tokens and optional photo asset."""
    width, height = _page_size(page)
    ink = _rgb(theme.tokens.heading, (26, 54, 93))
    accent = _rgb(theme.tokens.accent, (155, 44, 44))
    muted = _rgb(theme.tokens.textMuted, (90, 102, 122))
    paper = (250, 249, 246)
    seed = int(sha256(f"{theme.theme_id}:{design.kind}:{design.template_id}:{design.variant}".encode()).hexdigest()[:8], 16)
    line_px = _px(design.line_weight_pt)
    border_px = 0 if design.border_weight_pt <= 0 else _px(design.border_weight_pt)
    accent_alpha = round(255 * design.accent_opacity)

    canvas = _gradient_layer(
        width, height, paper=paper, ink=ink, accent=accent,
        strength=design.gradient_strength, kind=design.kind,
    )
    background = _resolve_background(design.background_image_path, workspace_root)
    if background is not None:
        photo = _photo_layer(background, width, height, design.background_fit)
        if photo is not None:
            canvas = Image.blend(photo, canvas, design.overlay_opacity)

    draw = ImageDraw.Draw(canvas, "RGBA")
    if design.template_id == "chapter-brief":
        _draw_chapter_brief(draw, width, height, ink=ink, accent=accent,
                            line_px=line_px, accent_alpha=accent_alpha)
    elif design.template_id == "closing-impact":
        _draw_closing_impact(draw, width, height, ink=ink, accent=accent,
                             line_px=line_px, accent_alpha=accent_alpha)
    else:
        _draw_cover_editorial(draw, width, height, ink=ink, accent=accent, muted=muted,
                              line_px=line_px, accent_alpha=accent_alpha)
    _draw_border(draw, width, height, ink=ink, accent=accent, border_px=border_px,
                 accent_alpha=accent_alpha)

    # A small token-led marker binds bookends and chapter pages together.
    mark_x = int(width * .84)
    mark_y = int(height * (.90 if design.kind == "closing" else .10))
    radius = 18 + seed % 15
    draw.ellipse((mark_x - radius, mark_y - radius, mark_x + radius, mark_y + radius),
                 fill=accent + (min(230, accent_alpha + 50),))
    draw.ellipse((mark_x - radius * 2.45, mark_y - radius * 2.45,
                  mark_x + radius * 2.45, mark_y + radius * 2.45),
                 outline=accent + (max(28, accent_alpha // 3),), width=max(1, line_px))

    out = BytesIO()
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
