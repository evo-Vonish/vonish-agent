"""matplotlib-based flow-diagram rendering (grid layout, not a general DAG).

Per design spec §2 "扩容增补": python-docx has no shape API at all, so
multi-node/multi-edge diagrams go through the same "render to PNG, insert as
a picture" path as charts (``chart_image.py``). This module reuses the same
matplotlib Agg backend and CJK font probing.

Layout is a simple grid (``flow_horizontal`` / ``flow_vertical``) driven by
each node's ``col``/``row`` hint — NOT a general graph-layout algorithm.
Good for the "3-8 step linear/simple-branch process" case the design spec
scopes this to; not intended for arbitrary DAGs.
"""
from __future__ import annotations

from io import BytesIO
from typing import Optional

from .chart_image import _configure_matplotlib
from .schema import DiagramContent, DocTheme


def render_diagram_png(
    diagram: DiagramContent,
    theme: DocTheme,
    *,
    width_in: float = 6.0,
    height_in: float = 3.0,
    dpi: int = 170,
) -> Optional[bytes]:
    if not diagram.nodes:
        return None
    try:
        _configure_matplotlib(theme)
        import matplotlib.pyplot as plt
        from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

        nodes = diagram.nodes
        # auto-assign col/row along the flow axis if the caller left them at 0
        auto = all(n.col == 0 and n.row == 0 for n in nodes) if len(nodes) > 1 else False
        positions: dict[str, tuple[float, float]] = {}
        for i, n in enumerate(nodes):
            if diagram.layout == "flow_vertical":
                col = n.row if not auto else 0
                row = n.col if not auto else i
            else:
                col = n.col if not auto else i
                row = n.row if not auto else 0
            positions[n.node_id or f"n{i}"] = (float(col), -float(row))

        fig, ax = plt.subplots(figsize=(width_in, height_in), dpi=dpi)
        fig.patch.set_alpha(0.0)
        ax.axis("off")

        box_w, box_h = 0.8, 0.5
        accent = theme.tokens.heading
        text_color = theme.tokens.text
        border_color = theme.tokens.accent

        for n in nodes:
            key = n.node_id or ""
            x, y = positions.get(key, (0.0, 0.0))
            fc = "#FFFFFF"
            style = "round,pad=0.08" if n.shape != "box" else "square,pad=0.02"
            box = FancyBboxPatch(
                (x - box_w / 2, y - box_h / 2), box_w, box_h,
                boxstyle=style, linewidth=1.4, edgecolor=border_color, facecolor=fc, zorder=2)
            ax.add_patch(box)
            ax.text(x, y, n.text or key, ha="center", va="center", fontsize=9,
                    color=text_color, zorder=3, wrap=True)

        for e in diagram.edges:
            if e.from_node not in positions or e.to_node not in positions:
                continue
            x1, y1 = positions[e.from_node]
            x2, y2 = positions[e.to_node]
            linestyle = "dashed" if e.style == "dashed_arrow" else "solid"
            arrowstyle = "-|>" if e.style != "line" else "-"
            arrow = FancyArrowPatch(
                (x1 + box_w / 2 if x2 > x1 else x1 - box_w / 2, y1),
                (x2 - box_w / 2 if x2 > x1 else x2 + box_w / 2, y2),
                arrowstyle=arrowstyle, linestyle=linestyle, linewidth=1.2,
                color=accent, mutation_scale=12, zorder=1)
            ax.add_patch(arrow)
            if e.label:
                mx, my = (x1 + x2) / 2, (y1 + y2) / 2
                ax.text(mx, my, e.label, ha="center", va="bottom", fontsize=7.5,
                        color=theme.tokens.textMuted, zorder=3)

        xs = [p[0] for p in positions.values()] or [0.0]
        ys = [p[1] for p in positions.values()] or [0.0]
        ax.set_xlim(min(xs) - 0.8, max(xs) + 0.8)
        ax.set_ylim(min(ys) - 0.6, max(ys) + 0.6)
        ax.set_aspect("equal")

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
