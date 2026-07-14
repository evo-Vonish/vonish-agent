"""DocDesignSpec builder.

Normalises the loose, forgiving JSON an agent emits (``sections`` as a list
of dicts with a ``template_id``/``template`` and content fields) into a
strict ``DocDesignSpec``. The agent never has to know the exact pydantic
shape — it picks a template and provides content; this module coerces it.
Mirrors ``ppt_engine/builder.py``'s ``_as_list``/``_norm_*`` tolerance model.
"""
from __future__ import annotations

from typing import Any

from .registry import get_template_registry, get_theme_registry
from .schema import (
    ChartContent,
    ChartSeries,
    CodeContentSpec,
    DiagramContent,
    DiagramEdge,
    DiagramNode,
    DocContent,
    DocDesignSpec,
    DocSectionSpec,
    ImageContent,
    ImageCrop,
    PageDesign,
    TableContentSpec,
)


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _norm_table(t: Any) -> TableContentSpec | None:
    if t is None:
        return None
    if isinstance(t, dict):
        rows = t.get("rows") or []
        norm_rows = []
        for row in rows:
            norm_rows.append(list(row) if isinstance(row, list) else [row])
        return TableContentSpec(
            rows=norm_rows,
            col_widths_pct=[float(x) for x in _as_list(t.get("col_widths_pct"))],
            has_header_row=bool(t.get("has_header_row", True)),
            caption=str(t.get("caption", "") or ""),
        )
    return None


def _norm_crop(c: Any) -> ImageCrop | None:
    if not isinstance(c, dict):
        return None
    return ImageCrop(**{k: float(v) for k, v in c.items()
                        if k in ("left", "top", "right", "bottom")})


def _norm_image(img: Any) -> ImageContent | None:
    if img is None:
        return None
    if isinstance(img, str):
        return ImageContent(path=img)
    if isinstance(img, dict):
        return ImageContent(
            path=str(img.get("path", "") or ""),
            asset_ref=str(img.get("asset_ref", "") or ""),
            fit=img.get("fit", "contain") if img.get("fit") in ("cover", "contain", "fill") else "contain",
            opacity=float(img.get("opacity", 1.0) or 1.0),
            crop=_norm_crop(img.get("crop")),
            alt_text=str(img.get("alt_text", "") or ""),
            width_pct=float(img.get("width_pct", 100.0) or 100.0),
            caption=str(img.get("caption", "") or ""),
            caption_numbering=bool(img.get("caption_numbering", True)),
        )
    return None


def _norm_chart(c: Any) -> ChartContent | None:
    if not isinstance(c, dict):
        return None
    series = []
    for s in _as_list(c.get("series")):
        if isinstance(s, dict):
            series.append(ChartSeries(name=str(s.get("name", "")),
                                       values=[float(v) for v in _as_list(s.get("values"))]))
    chart_type = c.get("type", "column")
    if chart_type not in ("bar", "column", "line", "pie", "area"):
        chart_type = "column"
    return ChartContent(
        type=chart_type,
        categories=[str(x) for x in _as_list(c.get("categories"))],
        series=series,
        insight=str(c.get("insight", "") or ""),
        caption=str(c.get("caption", "") or ""),
        width_pct=float(c.get("width_pct", 100.0) or 100.0),
    )


def _norm_diagram(d: Any) -> DiagramContent | None:
    if not isinstance(d, dict):
        return None
    nodes = []
    for n in _as_list(d.get("nodes")):
        if isinstance(n, dict):
            nodes.append(DiagramNode(
                node_id=str(n.get("node_id") or n.get("id") or ""),
                text=str(n.get("text", "")),
                shape=n.get("shape", "rounded_box"),
                col=int(n.get("col", 0) or 0), row=int(n.get("row", 0) or 0),
            ))
        elif isinstance(n, str):
            nodes.append(DiagramNode(node_id=n, text=n))
    edges = []
    for e in _as_list(d.get("edges")):
        if isinstance(e, dict):
            edges.append(DiagramEdge(
                from_node=str(e.get("from_node") or e.get("from") or ""),
                to_node=str(e.get("to_node") or e.get("to") or ""),
                style=e.get("style", "arrow"), label=str(e.get("label", "") or ""),
            ))
    layout = d.get("layout", "flow_horizontal")
    if layout not in ("flow_horizontal", "flow_vertical"):
        layout = "flow_horizontal"
    return DiagramContent(layout=layout, nodes=nodes, edges=edges,
                          width_pct=float(d.get("width_pct", 100.0) or 100.0))


def _norm_code(c: Any) -> CodeContentSpec | None:
    if c is None:
        return None
    if isinstance(c, str):
        return CodeContentSpec(code=c)
    if isinstance(c, dict):
        return CodeContentSpec(
            language=str(c.get("language", "text") or "text"),
            code=str(c.get("code", "") or ""),
            annotation=str(c.get("annotation", "") or ""),
        )
    return None


def _norm_canvas(raw: Any) -> PageDesign | None:
    if not isinstance(raw, dict):
        return None
    allowed = {
        "kind", "variant", "template_id", "background_image_path", "background_fit",
        "gradient_strength", "overlay_opacity", "accent_opacity", "line_weight_pt",
        "border_weight_pt",
    }
    data = {key: value for key, value in raw.items() if key in allowed}
    try:
        return PageDesign.model_validate(data)
    except Exception:
        return None


def _norm_content(d: dict) -> DocContent:
    data: dict[str, Any] = {}
    for key in ("title", "subtitle", "meta", "author", "date", "heading",
                "quote", "quote_author", "caption"):
        if d.get(key) is not None:
            data[key] = str(d[key])
    if d.get("heading_level") is not None:
        try:
            data["heading_level"] = int(d["heading_level"])
        except (TypeError, ValueError):
            data["heading_level"] = 1
    if d.get("paragraphs") is not None:
        data["paragraphs"] = [str(s) for s in _as_list(d["paragraphs"])]
    if d.get("bullets") is not None:
        data["bullets"] = [str(s) for s in _as_list(d["bullets"])]
    if d.get("numbered") is not None:
        data["numbered"] = [str(s) for s in _as_list(d["numbered"])]
    if d.get("signature_block") is not None:
        data["signature_block"] = [str(s) for s in _as_list(d["signature_block"])]
    if d.get("table") is not None:
        data["table"] = _norm_table(d["table"])
    if d.get("image") is not None:
        data["image"] = _norm_image(d["image"])
    if d.get("chart") is not None:
        data["chart"] = _norm_chart(d["chart"])
    if d.get("diagram") is not None:
        data["diagram"] = _norm_diagram(d["diagram"])
    if d.get("code") is not None:
        data["code"] = _norm_code(d["code"])
    if d.get("design_variant") in ("editorial", "dossier", "technical", "gallery"):
        data["design_variant"] = d["design_variant"]
    if d.get("canvas") is not None:
        canvas = _norm_canvas(d["canvas"])
        if canvas is not None:
            data["canvas"] = canvas
    return DocContent.model_validate(data)


def _section_from_dict(d: dict) -> DocSectionSpec:
    template_id = d.get("template_id") or d.get("template") or "report-section"
    if not get_template_registry().has(template_id):
        template_id = "report-section"
    content = _norm_content(d.get("content", d) if isinstance(d.get("content"), dict) else d)
    return DocSectionSpec(template_id=template_id, content=content)


def build_doc_spec(
    title: str,
    theme_id: str,
    sections: list[dict],
    *,
    doc_id: str = "",
) -> DocDesignSpec:
    if not get_theme_registry().has(theme_id):
        theme_id = "academic-report"
    section_specs = [_section_from_dict(s if isinstance(s, dict) else {}) for s in (sections or [])]
    return DocDesignSpec(
        doc_id=doc_id, title=title or "", theme_id=theme_id, sections=section_specs,
    )
