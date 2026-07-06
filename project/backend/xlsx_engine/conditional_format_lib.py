"""The one legal call site for openpyxl conditional-formatting construction.

``renderer.py`` must never touch ``openpyxl.formatting.rule`` directly —
everything goes through :func:`apply_conditional_format` here (mirrors
``chart_lib.py``'s role for charts). Rule parameters default to theme
colours so agent-authored ``ConditionalFormatRule.params`` can be sparse.
"""
from __future__ import annotations

from typing import Callable

from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, DataBarRule, IconSetRule
from openpyxl.worksheet.worksheet import Worksheet

from .schema import ConditionalFormatRule
from .themes import XlsxTheme

__all__ = ["apply_conditional_format", "CF_BUILDERS"]


def apply_data_bar(ws: Worksheet, rule: ConditionalFormatRule, theme: XlsxTheme) -> None:
    color = rule.params.get("color") or theme.tokens.accent
    show_value = rule.params.get("show_value", True)
    data_bar = DataBarRule(
        start_type="min", end_type="max", color=color,
        showValue=show_value, minLength=None, maxLength=None,
    )
    ws.conditional_formatting.add(rule.range, data_bar)


def apply_color_scale(ws: Worksheet, rule: ConditionalFormatRule, theme: XlsxTheme) -> None:
    start_color = rule.params.get("start_color", "F8696B")
    mid_color = rule.params.get("mid_color", "FFEB84")
    end_color = rule.params.get("end_color", "63BE7B")
    color_scale = ColorScaleRule(
        start_type="min", start_color=start_color,
        mid_type="percentile", mid_value=50, mid_color=mid_color,
        end_type="max", end_color=end_color,
    )
    ws.conditional_formatting.add(rule.range, color_scale)


def apply_icon_set(ws: Worksheet, rule: ConditionalFormatRule, theme: XlsxTheme) -> None:
    icon_style = rule.params.get("style", "3TrafficLights1")
    icon_set = IconSetRule(
        icon_style=icon_style,
        type=rule.params.get("value_type", "percent"),
        values=rule.params.get("values", [0, 33, 67]),
        showValue=rule.params.get("show_value", True),
        reverse=rule.params.get("reverse", False),
    )
    ws.conditional_formatting.add(rule.range, icon_set)


def apply_cell_value(ws: Worksheet, rule: ConditionalFormatRule, theme: XlsxTheme) -> None:
    from openpyxl.styles import PatternFill

    operator = rule.params.get("operator", "greaterThan")
    formula = rule.params.get("formula", ["0"])
    if isinstance(formula, (str, int, float)):
        formula = [str(formula)]
    fill_color = rule.params.get("fill_color") or theme.tokens.accent
    fill = PatternFill(start_color=fill_color, end_color=fill_color, fill_type="solid")
    cell_rule = CellIsRule(operator=operator, formula=[str(f) for f in formula], fill=fill)
    ws.conditional_formatting.add(rule.range, cell_rule)


CF_BUILDERS: dict[str, Callable[[Worksheet, ConditionalFormatRule, XlsxTheme], None]] = {
    "data_bar": apply_data_bar,
    "color_scale": apply_color_scale,
    "icon_set": apply_icon_set,
    "cell_value": apply_cell_value,
}


def apply_conditional_format(ws: Worksheet, rule: ConditionalFormatRule, theme: XlsxTheme) -> None:
    builder = CF_BUILDERS.get(rule.kind)
    if builder is None:
        return
    builder(ws, rule, theme)
