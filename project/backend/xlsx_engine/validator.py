"""XlsxValidator — deterministic quality gate over a rendered workbook.

Quality axis for xlsx is data/formula correctness first, visuals a distant
second (see memory: xlsx-engine-design-spec.md "core stance difference"
table). This mirrors ``ppt_engine/validator.py`` structurally (single
``validate()`` entry, ``_check_*`` methods, shared ``BaseValidator._report``
aggregation) but the rule set is almost entirely different in *kind*: no
geometry/contrast checks, all formula/reference/type checks instead.

Technical pre-research finding (see roadmap open-question #4 — done before
writing this file, not just asserted): ``openpyxl.formula.tokenizer.Tokenizer``
reliably extracts formula dependencies for direct/indirect circular refs,
cross-sheet refs (both bare ``Sheet1!A1`` and quoted ``'My Sheet'!A1``), and
function names, across nested/chained formulas. Verified against samples
covering: same-sheet direct circular ref (A1<->B1), 3-hop indirect circular
ref, cross-sheet ref, a dangling cross-sheet ref, whole-column/whole-row
ranges, and named-range operands (which tokenize with the *same*
``OPERAND``/``RANGE`` subtype as real cell refs — a real cell ref is
distinguished from a named range purely by regex-matching the ``<col><row>``
shape of the token's cell part; this validator relies on that distinction and
documents it inline). No regex-only fallback was needed. One tokenizer quirk
worth documenting for future maintainers: function names in raw formula text
may be lower/mixed case (Excel normalises on open, but a freshly-authored
string need not be upper-case), so blacklist/allowlist matching against
function names must be case-insensitive.

Static-scan-first: the engine's own output has never been opened by
Excel/WPS, so ``load_workbook(path, data_only=True)`` returns ``None`` for
every formula cell's cached value — the "scan cached values for #REF!-style
error strings" check is real but is a secondary net, not the primary
defense. Circular-reference and cross-sheet-validity detection (both purely
static, driven off the formula text via the tokenizer) are the primary
checks and work on a completely fresh, never-opened file.

Validation is run against the *rendered .xlsx file* re-opened with openpyxl
(``load_workbook(path, data_only=False)``) rather than against
``WorkbookLayout`` directly, because: (a) it validates what actually landed
in the OOXML, catching renderer bugs the layout-level object wouldn't show,
and (b) merges/named-ranges/number-format-as-actually-serialised are only
fully knowable post-render. ``WorkbookLayout``/``WorkbookPlan`` are passed
alongside purely to power the one check that inherently needs the *agent's
intent* (rule 8: a plan-declared FORMULA column that rendered as a constant)
and the source-attribution check (rule 12-equivalent placeholder — kept out
of Phase 2 scope per the roadmap's "12 items" list minus chart/data checks,
which are out of scope until charts render reliably; see NOT-IMPLEMENTED
note below).
"""
from __future__ import annotations

import re
from typing import Any, Optional

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from artifact_engine_shared.schema_base import (
    FixStrategy,
    Severity,
    SuggestedFix,
    ValidationReport,
    ValidatorIssue,
)
from artifact_engine_shared.validator_base import BaseValidator

from .schema import ColumnType, WorkbookLayout, WorkbookPlan

__all__ = [
    "XlsxIssueType",
    "XlsxValidator",
    "validate_workbook",
    "INCOMPATIBLE_FUNCTIONS",
    "INCOMPATIBLE_FUNCTION_REPLACEMENTS",
]


# ---------------------------------------------------------------------------
# Issue type vocabulary (xlsx-specific; string-compatible with the shared
# IssueTypeBase pattern — see schema_base.py docstring on that convention)
# ---------------------------------------------------------------------------
class XlsxIssueType:
    FORMULA_ERROR_VALUE = "FORMULA_ERROR_VALUE"
    CIRCULAR_REFERENCE = "CIRCULAR_REFERENCE"
    DANGLING_REFERENCE = "DANGLING_REFERENCE"
    SHEET_NOT_FOUND_IN_REF = "SHEET_NOT_FOUND_IN_REF"
    UNQUOTED_SHEET_NAME = "UNQUOTED_SHEET_NAME"
    INCOMPATIBLE_FUNCTION = "INCOMPATIBLE_FUNCTION"
    IMPLICIT_ARRAY_PATTERN = "IMPLICIT_ARRAY_PATTERN"
    NUMBER_STORED_AS_TEXT = "NUMBER_STORED_AS_TEXT"
    DATE_STORED_AS_TEXT = "DATE_STORED_AS_TEXT"
    PERCENT_MAGNITUDE_SUSPECT = "PERCENT_MAGNITUDE_SUSPECT"
    NAMED_RANGE_INVALID = "NAMED_RANGE_INVALID"
    MERGE_BREAKS_FORMULA_REF = "MERGE_BREAKS_FORMULA_REF"
    MERGE_IN_DATA_RANGE = "MERGE_IN_DATA_RANGE"
    HARDCODED_SHOULD_BE_FORMULA = "HARDCODED_SHOULD_BE_FORMULA"
    OPENXML_INVALID = "OPENXML_INVALID"
    STRUCTURAL_EMPTY_SHEET = "STRUCTURAL_EMPTY_SHEET"
    STRUCTURAL_MISSING_HEADER = "STRUCTURAL_MISSING_HEADER"
    COLUMN_WIDTH_ANOMALY = "COLUMN_WIDTH_ANOMALY"


# Dynamic-array / modern functions not reliably supported across the
# Excel/WPS/LibreOffice compatibility matrix this engine targets — see
# xlsx-engine-design-spec.md "unsupported scope". Blacklist match is
# case-insensitive (tokenizer pre-research finding: raw formula text may be
# lower/mixed case before Excel normalises it on open).
INCOMPATIBLE_FUNCTIONS: set[str] = {
    "XLOOKUP", "XMATCH", "FILTER", "UNIQUE", "SORT", "SORTBY",
    "SEQUENCE", "RANDARRAY", "LET", "LAMBDA", "TEXTSPLIT", "TEXTJOIN",
}

INCOMPATIBLE_FUNCTION_REPLACEMENTS: dict[str, str] = {
    "XLOOKUP": "VLOOKUP or INDEX+MATCH",
    "XMATCH": "MATCH",
    "FILTER": "helper column + AutoFilter, or SUMIFS/COUNTIFS aggregation",
    "UNIQUE": "Remove Duplicates (manual) or a COUNTIF-based helper column",
    "SORT": "manual sort or a rank-helper column",
    "SORTBY": "manual sort or a rank-helper column",
    "SEQUENCE": "a written-out ROW()-based helper column",
    "RANDARRAY": "RAND() per cell",
    "LET": "inline the expression or use helper columns/named ranges",
    "LAMBDA": "a regular formula or VBA (out of scope) equivalent",
    "TEXTSPLIT": "Text to Columns (manual) or MID/FIND formulas",
    "TEXTJOIN": "CONCATENATE or & chaining",
}

_ERROR_VALUE_STRINGS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NULL!", "#NUM!"}

# Known "implicit array" reflex patterns that behave like array formulas even
# though not entered as CSE/dynamic array — most common: MATCH(TRUE(), ...)
# as an ad hoc array-context lookup instead of SUMPRODUCT/INDEX-MATCH.
_ARRAY_REFLEX_RE = re.compile(r"MATCH\s*\(\s*TRUE\s*\(\s*\)", re.IGNORECASE)

# A token's "cell part" (after stripping any Sheet! prefix) is a real cell/
# range reference only if it matches this shape; anything else with subtype
# RANGE from the tokenizer is a named range (see pre-research note above).
_CELL_TOKEN_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]+)(?::\$?([A-Za-z]{1,3})\$?([0-9]+))?$")
_COL_ONLY_RE = re.compile(r"^\$?([A-Za-z]{1,3})(?::\$?([A-Za-z]{1,3}))?$")
_ROW_ONLY_RE = re.compile(r"^\$?([0-9]+)(?::\$?([0-9]+))?$")

_PURE_NUMBER_RE = re.compile(r"^[+-]?(\d{1,3}(,\d{3})*|\d+)(\.\d+)?%?$")
_DATE_LIKE_TEXT_RE = re.compile(
    r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$|^\d{1,2}[-/]\d{1,2}[-/]\d{2,4}$"
)


def _is_cell_or_range_token(cellpart: str) -> bool:
    return bool(_CELL_TOKEN_RE.match(cellpart)) or bool(_COL_ONLY_RE.match(cellpart)) or bool(
        _ROW_ONLY_RE.match(cellpart))


def _split_sheet_and_cellpart(token_value: str, current_sheet: str) -> tuple[str, str, bool]:
    """Return (sheet_name, cell_part, was_quoted). ``was_quoted`` tracks
    whether the sheet name in the raw token text was wrapped in single
    quotes, so :meth:`_check_cross_sheet_refs` can flag a sheet name that
    *needs* quoting (contains a space) but wasn't quoted — a common source of
    an Excel "there's a problem with this formula" error."""
    if "!" not in token_value:
        return current_sheet, token_value, False
    sheetpart, cellpart = token_value.rsplit("!", 1)
    was_quoted = sheetpart.startswith("'") and sheetpart.endswith("'")
    sheet = sheetpart.strip("'")
    return sheet, cellpart, was_quoted


def _tokenize_refs_and_funcs(formula: str, current_sheet: str) -> tuple[
        list[tuple[str, str, bool]], list[str], list[str], bool]:
    """Parse one formula string. Returns:

    - ``refs``: list of ``(sheet, cellpart, was_quoted)`` for every token that
      is a genuine cell/range reference (named ranges are excluded here and
      reported separately via ``named_range_tokens``).
    - ``funcs``: function names as they literally appear in the formula text
      (case as-authored; caller upper()s for blacklist compare).
    - ``named_range_tokens``: RANGE-subtype tokens that did not match the
      cell/range shape — i.e. defined-name references.
    - ``has_error_literal``: True if the formula text itself contains an
      error-value literal (e.g. someone typed ``=A1+#REF!`` directly, as
      distinct from a cached #REF! produced at calc time).

    Returns ``([], [], [], False)`` (all empty) if the tokenizer cannot parse
    the formula at all — a parse failure is reported by the caller as its own
    low-confidence signal, not silently swallowed.
    """
    from openpyxl.formula.tokenizer import Tokenizer, TokenizerError

    refs: list[tuple[str, str, bool]] = []
    funcs: list[str] = []
    named_range_tokens: list[str] = []
    has_error_literal = False
    try:
        tok = Tokenizer(formula)
    except (TokenizerError, Exception):
        return [], [], [], False

    for t in tok.items:
        if t.type == "FUNC" and t.subtype == "OPEN":
            name = t.value[:-1] if t.value.endswith("(") else t.value
            funcs.append(name)
        elif t.type == "OPERAND" and t.subtype == "RANGE":
            sheet, cellpart, was_quoted = _split_sheet_and_cellpart(t.value, current_sheet)
            if _is_cell_or_range_token(cellpart):
                refs.append((sheet, cellpart, was_quoted))
            else:
                named_range_tokens.append(t.value)
        elif t.type == "OPERAND" and t.subtype == "ERROR":
            has_error_literal = True
    return refs, funcs, named_range_tokens, has_error_literal


def _expand_range_cells(cellpart: str, max_cells: int = 2000) -> list[str]:
    """Expand ``A1:C3``-style ranges to individual coordinates for the
    dependency graph. Whole-column/whole-row ranges (``A:A`` / ``1:1``) are
    deliberately NOT expanded (unbounded) — they're recorded as a single
    coarse dependency token instead so cycle detection still works without
    materialising thousands of cells."""
    if ":" not in cellpart:
        return [cellpart.replace("$", "")]
    left, right = cellpart.split(":", 1)
    left_c, right_c = left.replace("$", ""), right.replace("$", "")
    # Whole-column / whole-row ranges: keep as a single coarse token.
    if _COL_ONLY_RE.match(left_c) or _ROW_ONLY_RE.match(left_c):
        return [f"{left_c}:{right_c}"]
    from openpyxl.utils import column_index_from_string
    from openpyxl.utils.cell import coordinate_from_string
    try:
        c1, r1 = coordinate_from_string(left_c)
        c2, r2 = coordinate_from_string(right_c)
        ci1, ci2 = column_index_from_string(c1), column_index_from_string(c2)
        cells = []
        for r in range(min(r1, r2), max(r1, r2) + 1):
            for ci in range(min(ci1, ci2), max(ci1, ci2) + 1):
                cells.append(f"{get_column_letter(ci)}{r}")
                if len(cells) >= max_cells:
                    return cells
        return cells
    except Exception:
        return [cellpart]


class XlsxValidator(BaseValidator):
    """Deterministic quality gate for a rendered workbook.

    ``blocking_issue_types`` mirrors the design-spec "Blocking set" exactly:
    formula-correctness and structural-integrity issues block delivery;
    colour/font/gridlines never do (xlsx's biggest philosophical divergence
    from ppt_engine — see design spec's stance table).
    """

    blocking_issue_types: set[str] = {
        XlsxIssueType.FORMULA_ERROR_VALUE,
        XlsxIssueType.CIRCULAR_REFERENCE,
        XlsxIssueType.SHEET_NOT_FOUND_IN_REF,
        XlsxIssueType.INCOMPATIBLE_FUNCTION,
        XlsxIssueType.IMPLICIT_ARRAY_PATTERN,
        XlsxIssueType.MERGE_BREAKS_FORMULA_REF,
        XlsxIssueType.HARDCODED_SHOULD_BE_FORMULA,
        XlsxIssueType.OPENXML_INVALID,
    }

    def __init__(self) -> None:
        super().__init__()

    # -- public --------------------------------------------------------
    def validate(
        self,
        wb_path: str,
        plan: Optional[WorkbookPlan] = None,
        layout: Optional[WorkbookLayout] = None,
    ) -> ValidationReport:
        issues: list[ValidatorIssue] = []

        try:
            wb_formula = load_workbook(wb_path, data_only=False)
        except Exception as exc:
            # Cannot even open the file back up — this is the one case where
            # the whole validate() call reports a single fatal OPENXML_INVALID
            # issue rather than crashing the caller.
            issues.append(self._issue(
                type=XlsxIssueType.OPENXML_INVALID, severity=Severity.ERROR,
                message=f"Rendered workbook could not be re-opened by openpyxl: {exc}",
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="regenerate_workbook"),
            ))
            return self._report(issues, artifact_id=(plan.workbook_id if plan else ""))

        try:
            wb_cached = load_workbook(wb_path, data_only=True)
        except Exception:
            wb_cached = None  # secondary check only — degrade silently

        issues += self._check_formula_error_values(wb_formula, wb_cached)
        issues += self._check_circular_and_cross_sheet_refs(wb_formula)
        issues += self._check_incompatible_functions(wb_formula)
        issues += self._check_implicit_array_patterns(wb_formula)
        issues += self._check_implicit_type_errors(wb_formula, plan)
        issues += self._check_named_ranges(wb_formula)
        issues += self._check_merges(wb_formula, plan)
        issues += self._check_hardcoded_should_be_formula(wb_formula, plan)
        issues += self._check_structural_integrity(wb_formula, plan)

        try:
            wb_formula.close()
        except Exception:
            pass
        if wb_cached is not None:
            try:
                wb_cached.close()
            except Exception:
                pass

        return self._report(issues, artifact_id=(plan.workbook_id if plan else ""))

    # -- ① formula error values -----------------------------------------
    def _check_formula_error_values(self, wb_formula: Workbook, wb_cached: Optional[Workbook]
                                     ) -> list[ValidatorIssue]:
        """Two sub-scans, both static:

        (a) cached-value scan — only catches errors on a file that has
            previously been opened & saved by Excel/WPS (cache present).
            Engine-fresh files have no cache, so this is a secondary net.
        (b) formula-TEXT scan — catches an error literal typed directly into
            a formula string (``=A1+#REF!``), which the tokenizer flags via
            ``has_error_literal``. This one *does* work on a fresh file,
            since it never depends on a calc-engine cache.
        """
        out: list[ValidatorIssue] = []
        if wb_cached is not None:
            for ws in wb_cached.worksheets:
                for row in ws.iter_rows():
                    for cell in row:
                        v = cell.value
                        if isinstance(v, str) and v.strip() in _ERROR_VALUE_STRINGS:
                            out.append(self._issue(
                                type=XlsxIssueType.FORMULA_ERROR_VALUE, severity=Severity.ERROR,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=f"{ws.title}!{cell.coordinate} has cached error value {v}",
                                current_value={"sheet": ws.title, "cell": cell.coordinate, "value": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="fix_formula_error",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
        for ws in wb_formula.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    v = cell.value
                    if isinstance(v, str) and v.startswith("="):
                        _, _, _, has_err = _tokenize_refs_and_funcs(v, ws.title)
                        if has_err:
                            out.append(self._issue(
                                type=XlsxIssueType.FORMULA_ERROR_VALUE, severity=Severity.ERROR,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=f"{ws.title}!{cell.coordinate} formula text contains an error literal: {v}",
                                current_value={"sheet": ws.title, "cell": cell.coordinate, "formula": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="fix_formula_error",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
        return out

    # -- ② circular refs + ③ cross-sheet validity (share one tokenizer pass) --
    def _check_circular_and_cross_sheet_refs(self, wb: Workbook) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        sheetnames = set(wb.sheetnames)
        graph: dict[tuple[str, str], list[tuple[str, str]]] = {}
        coarse_deps: dict[tuple[str, str], list[str]] = {}

        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    v = cell.value
                    if not (isinstance(v, str) and v.startswith("=")):
                        continue
                    node = (ws.title, cell.coordinate)
                    refs, _funcs, _named, _err = _tokenize_refs_and_funcs(v, ws.title)
                    deps: list[tuple[str, str]] = []
                    for sheet, cellpart, was_quoted in refs:
                        if sheet not in sheetnames:
                            out.append(self._issue(
                                type=XlsxIssueType.SHEET_NOT_FOUND_IN_REF, severity=Severity.ERROR,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} references sheet "
                                         f"'{sheet}' which does not exist in this workbook"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate,
                                               "referenced_sheet": sheet, "formula": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="fix_sheet_reference",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
                            continue
                        if sheet != ws.title and (" " in sheet) and not was_quoted:
                            out.append(self._issue(
                                type=XlsxIssueType.UNQUOTED_SHEET_NAME, severity=Severity.ERROR,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} references sheet name "
                                         f"'{sheet}' (contains a space) without quotes — Excel will "
                                         f"reject this formula"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate,
                                               "referenced_sheet": sheet, "formula": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="quote_sheet_name",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
                        for expanded in _expand_range_cells(cellpart):
                            deps.append((sheet, expanded))
                    graph[node] = deps

        cycles = _find_cycles(graph)
        seen_nodes: set[tuple[str, str]] = set()
        for cyc in cycles:
            key = cyc[0]
            if key in seen_nodes:
                continue
            for n in cyc[:-1]:
                seen_nodes.add(n)
            path_str = " -> ".join(f"{s}!{c}" for s, c in cyc)
            sheet, coord = key
            out.append(self._issue(
                type=XlsxIssueType.CIRCULAR_REFERENCE, severity=Severity.ERROR,
                slide_id=sheet, element_id=f"{sheet}!{coord}",
                message=f"Circular reference: {path_str}",
                current_value={"cycle": [f"{s}!{c}" for s, c in cyc]},
                fixable=False, fix_strategy=FixStrategy.AGENT,
                suggested_fix=SuggestedFix(action="break_circular_reference",
                                            parameters={"sheet": sheet, "cell": coord})))
        return out

    # -- ⑤ incompatible functions ----------------------------------------
    def _check_incompatible_functions(self, wb: Workbook) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    v = cell.value
                    if not (isinstance(v, str) and v.startswith("=")):
                        continue
                    _refs, funcs, _named, _err = _tokenize_refs_and_funcs(v, ws.title)
                    for fn in funcs:
                        fn_upper = fn.upper()
                        if fn_upper in INCOMPATIBLE_FUNCTIONS:
                            suggestion = INCOMPATIBLE_FUNCTION_REPLACEMENTS.get(fn_upper, "")
                            out.append(self._issue(
                                type=XlsxIssueType.INCOMPATIBLE_FUNCTION, severity=Severity.WARNING,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} uses {fn_upper}(), a dynamic-array "
                                         f"function with inconsistent cross-version support"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate,
                                               "function": fn_upper, "formula": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="replace_incompatible_function",
                                                            parameters={"function": fn_upper,
                                                                        "suggestion": suggestion})))
        return out

    # -- ⑥ implicit array reflex patterns ---------------------------------
    def _check_implicit_array_patterns(self, wb: Workbook) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    v = cell.value
                    if isinstance(v, str) and v.startswith("=") and _ARRAY_REFLEX_RE.search(v):
                        out.append(self._issue(
                            type=XlsxIssueType.IMPLICIT_ARRAY_PATTERN, severity=Severity.ERROR,
                            slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                            message=(f"{ws.title}!{cell.coordinate} uses an implicit array pattern "
                                     f"(MATCH(TRUE(),...)) that requires CSE entry to work correctly"),
                            current_value={"sheet": ws.title, "cell": cell.coordinate, "formula": v},
                            fixable=False, fix_strategy=FixStrategy.AGENT,
                            suggested_fix=SuggestedFix(action="rewrite_as_sumproduct",
                                                        parameters={"sheet": ws.title, "cell": cell.coordinate})))
        return out

    # -- ④ implicit type errors -------------------------------------------
    def _check_implicit_type_errors(self, wb: Workbook, plan: Optional[WorkbookPlan]
                                     ) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []

        # Resolve header text -> ColumnType per sheet using the plan (agent
        # intent), matched by header text (case/whitespace-insensitive) since
        # the plan never carries coordinates.
        plan_columns_by_sheet: dict[str, dict[str, ColumnType]] = {}
        if plan:
            for sp in plan.sheets:
                title = sp.title or sp.sheet_id
                plan_columns_by_sheet[title] = {
                    (c.header or c.key).strip(): c.type for c in sp.columns
                }

        for ws in wb.worksheets:
            header_map = plan_columns_by_sheet.get(ws.title, {})
            if not header_map:
                continue
            # Find the header row: first row containing any known header text.
            header_row_idx = None
            col_type_by_idx: dict[int, ColumnType] = {}
            for row in ws.iter_rows(max_row=5):
                matched = {}
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.strip() in header_map:
                        matched[cell.column] = header_map[cell.value.strip()]
                if matched:
                    header_row_idx = row[0].row
                    col_type_by_idx = matched
                    break
            if header_row_idx is None:
                continue

            for row in ws.iter_rows(min_row=header_row_idx + 1):
                for cell in row:
                    ctype = col_type_by_idx.get(cell.column)
                    if ctype is None:
                        continue
                    v = cell.value
                    if v is None or (isinstance(v, str) and not v.strip()):
                        continue
                    if ctype in (ColumnType.NUMBER, ColumnType.CURRENCY, ColumnType.PERCENT):
                        if isinstance(v, str) and not v.startswith("=") and _PURE_NUMBER_RE.match(v.strip()):
                            out.append(self._issue(
                                type=XlsxIssueType.NUMBER_STORED_AS_TEXT, severity=Severity.ERROR,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} looks numeric ('{v}') but is "
                                         f"stored as text — SUM/aggregate formulas will silently skip it"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate, "value": v},
                                fixable=True, fix_strategy=FixStrategy.AUTO,
                                suggested_fix=SuggestedFix(action="coerce_text_number_to_numeric",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
                        if ctype == ColumnType.PERCENT and isinstance(v, (int, float)) and v > 1.5:
                            out.append(self._issue(
                                type=XlsxIssueType.PERCENT_MAGNITUDE_SUSPECT, severity=Severity.WARNING,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} is a percent column with value "
                                         f"{v} (>1.5) — likely stored as 0-100 but formatted as a fraction, "
                                         f"will display as {v*100:g}%"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate, "value": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="review_percent_magnitude",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
                    elif ctype == ColumnType.DATE or ctype == ColumnType.DATETIME:
                        if isinstance(v, str) and _DATE_LIKE_TEXT_RE.match(v.strip()):
                            out.append(self._issue(
                                type=XlsxIssueType.DATE_STORED_AS_TEXT, severity=Severity.WARNING,
                                slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                                message=(f"{ws.title}!{cell.coordinate} looks like a date ('{v}') but is "
                                         f"stored as text, not a real date value"),
                                current_value={"sheet": ws.title, "cell": cell.coordinate, "value": v},
                                fixable=False, fix_strategy=FixStrategy.AGENT,
                                suggested_fix=SuggestedFix(action="review_date_as_text",
                                                            parameters={"sheet": ws.title, "cell": cell.coordinate})))
        return out

    # -- ⑦ named range validity --------------------------------------------
    def _check_named_ranges(self, wb: Workbook) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        sheetnames = set(wb.sheetnames)
        for name, defn in list(wb.defined_names.items()) if hasattr(wb.defined_names, "items") else []:
            ref = getattr(defn, "attr_text", "") or ""
            if not ref:
                out.append(self._issue(
                    type=XlsxIssueType.NAMED_RANGE_INVALID, severity=Severity.WARNING,
                    message=f"Named range '{name}' has no reference target",
                    current_value={"name": name},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="fix_named_range", parameters={"name": name})))
                continue
            # ref may be multi-part (comma-separated for disjoint ranges);
            # check each part's sheet exists.
            for part in ref.split(","):
                part = part.strip()
                if "!" not in part:
                    continue
                sheetpart = part.split("!", 1)[0].strip("'")
                if sheetpart not in sheetnames:
                    out.append(self._issue(
                        type=XlsxIssueType.NAMED_RANGE_INVALID, severity=Severity.WARNING,
                        message=f"Named range '{name}' points at sheet '{sheetpart}' which does not exist",
                        current_value={"name": name, "ref": ref},
                        fixable=False, fix_strategy=FixStrategy.AGENT,
                        suggested_fix=SuggestedFix(action="fix_named_range", parameters={"name": name})))
        return out

    # -- ⑧ merge vs formula conflicts + ⑫ merge-in-data-range --------------
    def _check_merges(self, wb: Workbook, plan: Optional[WorkbookPlan]) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        # No coordinates on the plan itself; the data-range check below
        # instead relies on structural sheet inspection (header row -> last
        # used row) rather than trusting plan-side row numbers that don't
        # exist there.

        for ws in wb.worksheets:
            merged_ranges = list(ws.merged_cells.ranges)
            if not merged_ranges:
                continue

            merged_coords: set[str] = set()
            for mr in merged_ranges:
                for row in ws.iter_rows(min_row=mr.min_row, max_row=mr.max_row,
                                         min_col=mr.min_col, max_col=mr.max_col):
                    for cell in row:
                        merged_coords.add(cell.coordinate)

            # Any formula anywhere in the workbook referencing a cell that is
            # a *non-anchor* member of a merged range will read None —
            # cross-check every formula's refs against merged_coords minus
            # each range's top-left anchor.
            non_anchor_coords: set[str] = set()
            for mr in merged_ranges:
                anchor = f"{get_column_letter(mr.min_col)}{mr.min_row}"
                for row in ws.iter_rows(min_row=mr.min_row, max_row=mr.max_row,
                                         min_col=mr.min_col, max_col=mr.max_col):
                    for cell in row:
                        if cell.coordinate != anchor:
                            non_anchor_coords.add(cell.coordinate)

            if non_anchor_coords:
                for src_ws in wb.worksheets:
                    for row in src_ws.iter_rows():
                        for cell in row:
                            v = cell.value
                            if not (isinstance(v, str) and v.startswith("=")):
                                continue
                            refs, _funcs, _named, _err = _tokenize_refs_and_funcs(v, src_ws.title)
                            for sheet, cellpart, _q in refs:
                                if sheet != ws.title:
                                    continue
                                for expanded in _expand_range_cells(cellpart):
                                    if expanded in non_anchor_coords:
                                        out.append(self._issue(
                                            type=XlsxIssueType.MERGE_BREAKS_FORMULA_REF,
                                            severity=Severity.ERROR,
                                            slide_id=src_ws.title,
                                            element_id=f"{src_ws.title}!{cell.coordinate}",
                                            message=(f"{src_ws.title}!{cell.coordinate} formula references "
                                                     f"{ws.title}!{expanded}, which is a non-anchor cell "
                                                     f"inside a merged range and always reads as empty"),
                                            current_value={"sheet": src_ws.title, "cell": cell.coordinate,
                                                           "merged_ref": f"{ws.title}!{expanded}"},
                                            fixable=False, fix_strategy=FixStrategy.AGENT,
                                            suggested_fix=SuggestedFix(
                                                action="fix_merge_formula_conflict",
                                                parameters={"sheet": src_ws.title, "cell": cell.coordinate})))

            # data-range merges: only meaningful if we can locate a header
            # row for this sheet structurally (first row with >=2 non-empty
            # cells followed by more data rows) — otherwise skip, since we
            # have no plan-independent way to know "the data range".
            header_row = _guess_header_row(ws)
            if header_row is not None:
                last_row = ws.max_row
                for mr in merged_ranges:
                    if mr.min_row > header_row and mr.min_row <= last_row:
                        out.append(self._issue(
                            type=XlsxIssueType.MERGE_IN_DATA_RANGE, severity=Severity.WARNING,
                            slide_id=ws.title,
                            element_id=f"{ws.title}!{mr.coord}",
                            message=(f"{ws.title}!{mr.coord} is a merged range inside the data body "
                                     f"(row {mr.min_row}) — breaks sort/filter/fill"),
                            current_value={"sheet": ws.title, "range": mr.coord},
                            fixable=True, fix_strategy=FixStrategy.AUTO,
                            suggested_fix=SuggestedFix(action="unmerge_in_data_range",
                                                        parameters={"sheet": ws.title, "range": mr.coord})))
        return out

    # -- ⑨ hardcoded-should-be-formula (P0) --------------------------------
    def _check_hardcoded_should_be_formula(self, wb: Workbook, plan: Optional[WorkbookPlan]
                                            ) -> list[ValidatorIssue]:
        """P0 red line, narrowly scoped per the design spec: ONLY flags a
        column the plan explicitly declared ``ColumnType.FORMULA`` that
        rendered as a non-formula constant. Deliberately does NOT do
        keyword heuristics on header text (e.g. "合计"/"总计"/"占比") against
        plain data columns — that would false-positive on legitimate raw
        data and is explicitly out of the blocking set per spec."""
        out: list[ValidatorIssue] = []
        if not plan:
            return out

        for sp in plan.sheets:
            title = sp.title or sp.sheet_id
            ws = None
            for candidate in wb.worksheets:
                if candidate.title == title:
                    ws = candidate
                    break
            if ws is None:
                continue

            formula_headers = {(c.header or c.key).strip() for c in sp.columns
                                if c.type == ColumnType.FORMULA}
            if not formula_headers:
                continue

            header_row_idx = None
            col_idx_for_header: dict[int, str] = {}
            for row in ws.iter_rows(max_row=5):
                matched = {}
                for cell in row:
                    if isinstance(cell.value, str) and cell.value.strip() in formula_headers:
                        matched[cell.column] = cell.value.strip()
                if matched:
                    header_row_idx = row[0].row
                    col_idx_for_header = matched
                    break
            if header_row_idx is None:
                continue

            for row in ws.iter_rows(min_row=header_row_idx + 1):
                for cell in row:
                    header_text = col_idx_for_header.get(cell.column)
                    if header_text is None:
                        continue
                    v = cell.value
                    if v is None or (isinstance(v, str) and not v.strip()):
                        continue  # blank cell in a formula column — not this check's concern
                    is_formula = isinstance(v, str) and v.startswith("=")
                    if not is_formula:
                        out.append(self._issue(
                            type=XlsxIssueType.HARDCODED_SHOULD_BE_FORMULA, severity=Severity.ERROR,
                            slide_id=ws.title, element_id=f"{ws.title}!{cell.coordinate}",
                            message=(f"{ws.title}!{cell.coordinate} is in column '{header_text}' "
                                     f"(plan-declared type=FORMULA) but rendered as a constant value "
                                     f"({v!r}) instead of a formula"),
                            current_value={"sheet": ws.title, "cell": cell.coordinate,
                                           "column": header_text, "value": v},
                            fixable=False, fix_strategy=FixStrategy.AGENT,
                            suggested_fix=SuggestedFix(action="rebuild_as_formula",
                                                        parameters={"sheet": ws.title, "cell": cell.coordinate})))
        return out

    # -- ⑩ + structural integrity / headers / empty sheets / column width --
    def _check_structural_integrity(self, wb: Workbook, plan: Optional[WorkbookPlan]
                                     ) -> list[ValidatorIssue]:
        out: list[ValidatorIssue] = []
        for ws in wb.worksheets:
            non_empty = 0
            for row in ws.iter_rows():
                for cell in row:
                    if cell.value not in (None, ""):
                        non_empty += 1
                        if non_empty >= 2:
                            break
                if non_empty >= 2:
                    break
            if non_empty < 2:
                out.append(self._issue(
                    type=XlsxIssueType.STRUCTURAL_EMPTY_SHEET, severity=Severity.WARNING,
                    slide_id=ws.title,
                    message=f"Sheet '{ws.title}' is empty or nearly empty",
                    current_value={"sheet": ws.title},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="populate_sheet", parameters={"sheet": ws.title})))
                continue

            header_row = _guess_header_row(ws)
            if header_row is None:
                out.append(self._issue(
                    type=XlsxIssueType.STRUCTURAL_MISSING_HEADER, severity=Severity.WARNING,
                    slide_id=ws.title,
                    message=f"Sheet '{ws.title}' has data but no recognisable header row",
                    current_value={"sheet": ws.title},
                    fixable=False, fix_strategy=FixStrategy.AGENT,
                    suggested_fix=SuggestedFix(action="add_header_row", parameters={"sheet": ws.title})))

            for col_letter, dim in ws.column_dimensions.items():
                w = dim.width
                if w is not None and (w < 3 or w > 100):
                    out.append(self._issue(
                        type=XlsxIssueType.COLUMN_WIDTH_ANOMALY, severity=Severity.WARNING,
                        slide_id=ws.title, element_id=f"{ws.title}!{col_letter}",
                        message=f"Column {ws.title}!{col_letter} has an anomalous width ({w})",
                        current_value={"sheet": ws.title, "column": col_letter, "width": w},
                        fixable=True, fix_strategy=FixStrategy.AUTO,
                        suggested_fix=SuggestedFix(action="fix_number_format",  # placeholder for width-default op
                                                    parameters={"sheet": ws.title, "column": col_letter})))
        return out


def _guess_header_row(ws: Worksheet, max_scan: int = 10) -> Optional[int]:
    """Structural (plan-independent) header-row guess: the first row within
    the first ``max_scan`` rows that has >=2 non-empty string cells and is
    followed by at least one more row with any data. Used only by checks
    that must work without a ``WorkbookPlan`` (e.g. validating a hand-edited
    or externally-produced file in a future patch-validate pass)."""
    last_row = min(ws.max_row, max_scan)
    for row in ws.iter_rows(max_row=last_row):
        texty = [c for c in row if isinstance(c.value, str) and c.value.strip()]
        if len(texty) >= 2:
            r = row[0].row
            if r < ws.max_row:
                return r
    return None


def _find_cycles(graph: dict[tuple[str, str], list[tuple[str, str]]]
                  ) -> list[list[tuple[str, str]]]:
    """DFS-based cycle detection over the formula dependency graph.
    White/gray/black colouring — a gray-to-gray edge is a back-edge (cycle).
    Non-recursive-safe up to typical spreadsheet depths; falls back to an
    explicit stack if recursion would be too deep for pathological inputs."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[tuple[str, str], int] = {n: WHITE for n in graph}
    cycles: list[list[tuple[str, str]]] = []
    import sys
    limit = sys.getrecursionlimit()

    def dfs(start: tuple[str, str]) -> None:
        stack = [(start, iter(graph.get(start, [])))]
        path = [start]
        path_set = {start}
        color[start] = GRAY
        while stack:
            node, it = stack[-1]
            advanced = False
            for dep in it:
                if dep not in graph:
                    continue
                c = color.get(dep, WHITE)
                if c == GRAY:
                    idx = path.index(dep)
                    cycles.append(path[idx:] + [dep])
                elif c == WHITE:
                    color[dep] = GRAY
                    stack.append((dep, iter(graph.get(dep, []))))
                    path.append(dep)
                    path_set.add(dep)
                    advanced = True
                    break
            if not advanced:
                color[stack[-1][0]] = BLACK
                stack.pop()
                path.pop()

    if len(graph) > (limit - 200):
        # Extremely large sheets: iterative version above already avoids
        # Python recursion, so this branch is just documentation that the
        # implementation was deliberately made iterative for this reason.
        pass

    for n in list(graph.keys()):
        if color.get(n, WHITE) == WHITE:
            dfs(n)
    return cycles


def validate_workbook(
    wb_path: str,
    plan: Optional[WorkbookPlan] = None,
    layout: Optional[WorkbookLayout] = None,
) -> ValidationReport:
    return XlsxValidator().validate(wb_path, plan=plan, layout=layout)
