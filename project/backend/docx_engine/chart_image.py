"""matplotlib -> PNG chart rendering (docx's only chart implementation).

Per design spec §1 "扩容增补": ppt_engine's chart renderer is strongly
coupled to python-pptx's native ``add_chart`` API (no decoupled "render to
PNG" function exists to reuse), so this module is written fresh. It renders
``ChartContent`` (bar/column/line/pie/area) via matplotlib's Agg backend and
returns PNG bytes for the docx renderer to hand to ``add_picture`` — no
intermediate files, no GUI/font-server dependency.

Failure mode: any matplotlib exception is caught and ``None`` is returned so
the caller can degrade to a structured placeholder paragraph instead of
crashing the whole document (same "never let one visual asset tank the
document" philosophy as ``ppt_engine``'s image handling).
"""
from __future__ import annotations

from io import BytesIO
from typing import Optional

from .schema import ChartContent, DocTheme

# Candidate CJK-capable font families to probe for at import time so charts
# don't silently fall back to tofu boxes for Chinese category/legend labels.
# This is the matplotlib-specific instance of the "CJK font must be set
# explicitly" pitfall the renderer also has to handle for python-docx runs.
_CJK_FONT_CANDIDATES = [
    "Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC",
    "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "SimSun",
]

_font_probe_done = False
_resolved_cjk_font: Optional[str] = None


def _probe_cjk_font() -> Optional[str]:
    """Find an installed CJK-capable font family, caching the result.

    Runs once per process. Returns ``None`` if nothing is found (charts will
    then render with matplotlib's default font — Chinese labels may show as
    tofu boxes, which is a known, documented Phase 1 limitation, not a
    silent failure: caller can check ``chart_image.cjk_font_available()``).
    """
    global _font_probe_done, _resolved_cjk_font
    if _font_probe_done:
        return _resolved_cjk_font
    _font_probe_done = True
    try:
        from matplotlib import font_manager

        available = {f.name for f in font_manager.fontManager.ttflist}
        for name in _CJK_FONT_CANDIDATES:
            if name in available:
                _resolved_cjk_font = name
                break
    except Exception:
        _resolved_cjk_font = None
    return _resolved_cjk_font


def cjk_font_available() -> bool:
    return _probe_cjk_font() is not None


def _configure_matplotlib(theme: DocTheme) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import rcParams

    cjk = _probe_cjk_font()
    sans = [cjk] if cjk else []
    sans += ["DejaVu Sans", "Arial", "sans-serif"]
    rcParams["font.sans-serif"] = sans
    rcParams["axes.unicode_minus"] = False


def _series_colors(theme: DocTheme, n: int) -> list[str]:
    palette = theme.tokens.chart or [theme.tokens.heading, theme.tokens.accent]
    if not palette:
        palette = ["#1A365D", "#9B2C2C"]
    out = [palette[i % len(palette)] for i in range(max(1, n))]
    return out


def render_chart_png(
    chart: ChartContent,
    theme: DocTheme,
    *,
    width_in: float = 6.0,
    height_in: float = 3.6,
    dpi: int = 170,
) -> Optional[bytes]:
    """Render ``chart`` to PNG bytes sized ``width_in x height_in`` inches at
    ``dpi``. Returns ``None`` on any rendering failure (caller degrades)."""
    try:
        _configure_matplotlib(theme)
        import matplotlib.pyplot as plt

        chart_type = chart.type if chart.type in ("bar", "column", "line", "pie", "area") else "column"
        categories = chart.categories or [f"C{i+1}" for i in range(
            max((len(s.values) for s in chart.series), default=0))]
        colors = _series_colors(theme, len(chart.series))

        fig, ax = plt.subplots(figsize=(width_in, height_in), dpi=dpi)
        fig.patch.set_alpha(0.0)

        if chart_type == "pie":
            series = chart.series[0] if chart.series else None
            values = series.values if series else []
            if not values:
                plt.close(fig)
                return None
            ax.pie(values, labels=categories or None, colors=colors_repeat(colors, len(values)),
                   autopct="%1.0f%%", startangle=90,
                   textprops={"fontsize": 9})
            ax.axis("equal")
        else:
            import numpy as np

            n_series = max(1, len(chart.series))
            x = np.arange(len(categories)) if categories else np.arange(
                max((len(s.values) for s in chart.series), default=0))
            if chart_type in ("bar", "column"):
                width = 0.8 / n_series
                for i, s in enumerate(chart.series):
                    offs = (i - (n_series - 1) / 2) * width
                    vals = _pad(s.values, len(x))
                    if chart_type == "column":
                        ax.bar(x + offs, vals, width=width, label=s.name or f"Series {i+1}",
                               color=colors[i])
                    else:  # horizontal bar
                        ax.barh(x + offs, vals, height=width, label=s.name or f"Series {i+1}",
                                color=colors[i])
                if chart_type == "column":
                    ax.set_xticks(x)
                    ax.set_xticklabels(categories, fontsize=9)
                else:
                    ax.set_yticks(x)
                    ax.set_yticklabels(categories, fontsize=9)
            elif chart_type in ("line", "area"):
                for i, s in enumerate(chart.series):
                    vals = _pad(s.values, len(x))
                    ax.plot(x, vals, marker="o", markersize=3, label=s.name or f"Series {i+1}",
                            color=colors[i], linewidth=1.8)
                    if chart_type == "area":
                        ax.fill_between(x, vals, alpha=0.25, color=colors[i])
                ax.set_xticks(x)
                ax.set_xticklabels(categories, fontsize=9)

            if len(chart.series) > 1:
                ax.legend(fontsize=8, frameon=False)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.tick_params(axis="both", labelsize=9)

        fig.tight_layout()
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, transparent=True)
        plt.close(fig)
        return buf.getvalue()
    except Exception:
        try:
            import matplotlib.pyplot as plt
            plt.close("all")
        except Exception:
            pass
        return None


def _pad(values: list[float], n: int) -> list[float]:
    values = list(values or [])
    if len(values) < n:
        values = values + [0.0] * (n - len(values))
    return values[:n] if n else values


def colors_repeat(colors: list[str], n: int) -> list[str]:
    if not colors:
        return []
    return [colors[i % len(colors)] for i in range(n)]
