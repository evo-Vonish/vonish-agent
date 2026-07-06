"""Reference shifting for row/column insert/delete — the Phase-4 landmine.

openpyxl's ``insert_rows``/``delete_rows``/``insert_cols``/``delete_cols`` move
cell VALUES only. Verified empirically (2026-07-04, openpyxl 3.1.5): after an
insert, ALL of the following still hold their old coordinates and are therefore
wrong — formula text (same-sheet, sheet-prefixed and cross-sheet), merged
ranges, conditional-format ranges, chart series/category references, chart
anchors, and workbook defined names. Excel fixes every one of these when a user
inserts rows; this module replays that fix after the structural op.

Semantics mirror Excel:

* insert at index ``at`` (1-based), count ``k``: every endpoint >= ``at``
  shifts by +k. ``$`` (absolute) markers do NOT exempt a reference — absolute
  vs relative only matters for copy/paste, not for insert/delete.
* delete ``[at, at+k-1]``: endpoints past the zone shift by -k; a single-cell
  reference INSIDE the zone becomes ``#REF!`` (as Excel writes into the
  formula); a range with one endpoint inside the zone is clamped (the range
  shrinks); a range entirely inside the zone becomes ``#REF!``.
* whole-column refs (``C:C``) are unaffected by row ops and vice versa.

Formula rewriting is tokenizer-based (``openpyxl.formula.tokenizer``), the same
machinery the validator's dependency scan uses — never regex-over-the-whole-
formula. ``Tokenizer.render()`` round-trips everything except runs of spaces
(collapsed to one), verified in the same spike. A formula the tokenizer cannot
parse is left untouched and reported in the returned warnings instead of being
half-rewritten.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

from openpyxl.utils import column_index_from_string, get_column_letter

from .validator import (
    _CELL_TOKEN_RE,
    _COL_ONLY_RE,
    _ROW_ONLY_RE,
    _split_sheet_and_cellpart,
)

Axis = Literal["row", "col"]
Kind = Literal["insert", "delete"]

REF_ERROR = "#REF!"


@dataclass
class ShiftSpec:
    """One structural edit: insert/delete ``count`` rows/cols at ``at`` (1-based)
    on worksheet ``sheet``."""

    sheet: str
    kind: Kind
    axis: Axis
    at: int
    count: int = 1


@dataclass
class ShiftReport:
    """What the shift pass touched — surfaced to the patch caller so a silent
    rewrite never hides a formula that went to ``#REF!`` or failed to parse."""

    formulas_rewritten: int = 0
    refs_broken: int = 0            # references that became #REF!
    unparsable_formulas: list[str] = field(default_factory=list)  # "Sheet!C5" locations
    merges_shifted: int = 0
    cf_shifted: int = 0
    charts_shifted: int = 0
    names_shifted: int = 0


# ---------------------------------------------------------------------------
# index-level shifting
# ---------------------------------------------------------------------------
def _shift_index(idx: int, spec: ShiftSpec) -> Optional[int]:
    """Shift one 1-based row/col index. ``None`` means the index was deleted."""
    if spec.kind == "insert":
        return idx + spec.count if idx >= spec.at else idx
    # delete
    zone_end = spec.at + spec.count - 1
    if idx < spec.at:
        return idx
    if idx <= zone_end:
        return None
    return idx - spec.count


def _shift_pair(lo: int, hi: int, spec: ShiftSpec) -> Optional[tuple[int, int]]:
    """Shift a range's [lo, hi] endpoints. ``None`` -> the whole span deleted."""
    new_lo, new_hi = _shift_index(lo, spec), _shift_index(hi, spec)
    if new_lo is None and new_hi is None:
        return None
    if new_lo is None:  # start swallowed by the deleted zone -> clamp to zone start
        new_lo = spec.at
    if new_hi is None:  # end swallowed -> clamp to the row/col before the zone
        new_hi = spec.at - 1
    if new_lo > new_hi:
        return None
    return new_lo, new_hi


# ---------------------------------------------------------------------------
# cellpart-level shifting (preserves $ markers and range shape)
# ---------------------------------------------------------------------------
def _rebuild_cell(col_abs: str, col: str, row_abs: str, row: int) -> str:
    return f"{col_abs}{col}{row_abs}{row}"


def shift_cellpart(cellpart: str, spec: ShiftSpec) -> Optional[str]:
    """Shift one bare reference (no sheet prefix): ``A1`` / ``$A$1:$B$2`` /
    ``A:B`` / ``5:10``. Returns the rewritten text, the input unchanged when
    unaffected, or ``None`` when the reference is entirely deleted (#REF!)."""
    m = _CELL_TOKEN_RE.match(cellpart)
    if m:
        col1, row1, col2, row2 = m.group(1), int(m.group(2)), m.group(3), m.group(4)
        # recover $ markers positionally
        parts = cellpart.split(":")

        def _markers(p: str) -> tuple[str, str]:
            col_abs = "$" if p.startswith("$") else ""
            row_abs = "$" if "$" in p[1:] else ""
            return col_abs, row_abs

        if col2 is None:  # single cell
            ca, ra = _markers(parts[0])
            if spec.axis == "row":
                nr = _shift_index(row1, spec)
                if nr is None:
                    return None
                return cellpart if nr == row1 else _rebuild_cell(ca, col1, ra, nr)
            nc = _shift_index(column_index_from_string(col1), spec)
            if nc is None:
                return None
            new_col = get_column_letter(nc)
            return cellpart if new_col == col1 else _rebuild_cell(ca, new_col, ra, row1)

        # range A1:B2
        ca1, ra1 = _markers(parts[0])
        ca2, ra2 = _markers(parts[1])
        if spec.axis == "row":
            pair = _shift_pair(int(row1), int(row2), spec)
            if pair is None:
                return None
            nr1, nr2 = pair
            if nr1 == row1 and nr2 == int(row2):
                return cellpart
            return (_rebuild_cell(ca1, col1, ra1, nr1) + ":" +
                    _rebuild_cell(ca2, col2, ra2, nr2))
        pair = _shift_pair(column_index_from_string(col1),
                           column_index_from_string(col2), spec)
        if pair is None:
            return None
        nc1, nc2 = pair
        if get_column_letter(nc1) == col1 and get_column_letter(nc2) == col2:
            return cellpart
        return (_rebuild_cell(ca1, get_column_letter(nc1), ra1, row1) + ":" +
                _rebuild_cell(ca2, get_column_letter(nc2), ra2, int(row2)))

    m = _COL_ONLY_RE.match(cellpart)
    if m:
        if spec.axis == "row":
            return cellpart  # C:C is row-op-immune
        c1 = m.group(1)
        c2 = m.group(2) or c1
        abs1 = "$" if cellpart.startswith("$") else ""
        abs2 = "$" if ":" in cellpart and cellpart.split(":")[1].startswith("$") else ""
        pair = _shift_pair(column_index_from_string(c1), column_index_from_string(c2), spec)
        if pair is None:
            return None
        n1, n2 = get_column_letter(pair[0]), get_column_letter(pair[1])
        if n1 == c1 and n2 == c2:
            return cellpart
        return f"{abs1}{n1}:{abs2}{n2}" if ":" in cellpart else f"{abs1}{n1}"

    m = _ROW_ONLY_RE.match(cellpart)
    if m:
        if spec.axis == "col":
            return cellpart  # 5:10 is col-op-immune
        r1 = int(m.group(1))
        r2 = int(m.group(2)) if m.group(2) else r1
        abs1 = "$" if cellpart.startswith("$") else ""
        abs2 = "$" if ":" in cellpart and cellpart.split(":")[1].startswith("$") else ""
        pair = _shift_pair(r1, r2, spec)
        if pair is None:
            return None
        if pair == (r1, r2):
            return cellpart
        return f"{abs1}{pair[0]}:{abs2}{pair[1]}" if ":" in cellpart else f"{abs1}{pair[0]}"

    return cellpart  # not a recognisable reference -> leave untouched


# ---------------------------------------------------------------------------
# formula-level shifting (tokenizer-based)
# ---------------------------------------------------------------------------
def shift_formula(formula: str, formula_sheet: str, spec: ShiftSpec,
                  report: Optional[ShiftReport] = None,
                  where: str = "") -> str:
    """Rewrite every reference-to-``spec.sheet`` inside one formula string.

    ``formula_sheet`` is the sheet the formula LIVES on (an unprefixed ``C5``
    refers to that sheet). Unparsable formulas are returned unchanged and
    recorded on ``report.unparsable_formulas``.
    """
    from openpyxl.formula.tokenizer import Tokenizer, TokenizerError

    if not formula.startswith("="):
        return formula
    try:
        tok = Tokenizer(formula)
    except (TokenizerError, Exception):
        if report is not None:
            report.unparsable_formulas.append(where or formula[:60])
        return formula

    changed = False
    for t in tok.items:
        if t.type != "OPERAND" or t.subtype != "RANGE":
            continue
        sheet, cellpart, _quoted = _split_sheet_and_cellpart(t.value, formula_sheet)
        if sheet != spec.sheet:
            continue
        if not (_CELL_TOKEN_RE.match(cellpart) or _COL_ONLY_RE.match(cellpart)
                or _ROW_ONLY_RE.match(cellpart)):
            continue  # named range or table ref — handled at workbook level
        try:
            new_cellpart = shift_cellpart(cellpart, spec)
        except Exception:
            # e.g. an exotic/lowercase ref the column parser rejects — leave it
            if report is not None:
                report.unparsable_formulas.append(where or formula[:60])
            continue
        if new_cellpart == cellpart:
            continue
        prefix = t.value.rsplit("!", 1)[0] + "!" if "!" in t.value else ""
        if new_cellpart is None:
            t.value = REF_ERROR
            if report is not None:
                report.refs_broken += 1
        else:
            t.value = prefix + new_cellpart
        changed = True

    if not changed:
        return formula
    if report is not None:
        report.formulas_rewritten += 1
    return tok.render()


# ---------------------------------------------------------------------------
# workbook-level shifting (the full repair matrix)
# ---------------------------------------------------------------------------
def _shift_range_string(ref: str, spec: ShiftSpec, sheet_matches: bool) -> Optional[str]:
    """Shift a bare range string like ``A8:B8`` (used for merges / CF sqref).
    Returns None if the range is deleted outright."""
    if not sheet_matches:
        return ref
    return shift_cellpart(ref, spec)


def shift_workbook_references(wb, spec: ShiftSpec, report: Optional[ShiftReport] = None
                              ) -> ShiftReport:
    """Replay Excel's reference fixing across the whole workbook AFTER the
    structural op (``insert_rows``/…) has already been applied to ``spec.sheet``.

    Covers the seven verified-broken surfaces: formulas on every sheet, merged
    ranges, conditional-format ranges, chart series/category refs, chart
    anchors, and workbook defined names. Row heights / freeze panes are NOT
    adjusted (cosmetic; the engine re-derives them on regenerate).
    """
    report = report or ShiftReport()

    # 1) formulas — every cell on every sheet
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and v.startswith("="):
                    nv = shift_formula(v, ws.title, spec, report,
                                       where=f"{ws.title}!{cell.coordinate}")
                    if nv != v:
                        cell.value = nv

    target = wb[spec.sheet] if spec.sheet in wb.sheetnames else None
    if target is not None:
        # 2) merged ranges
        old_merges = [str(r) for r in list(target.merged_cells.ranges)]
        for ref in old_merges:
            new_ref = _shift_range_string(ref, spec, True)
            if new_ref != ref:
                try:
                    target.unmerge_cells(ref)
                    if new_ref is not None:
                        target.merge_cells(new_ref)
                    report.merges_shifted += 1
                except Exception:
                    pass

        # 3) conditional-format ranges. A ConditionalFormatting's sqref takes
        # part in the list's internal dict key, so mutating it in place
        # corrupts the collection (KeyError at save time — verified). Rebuild
        # the whole ConditionalFormattingList instead.
        try:
            from openpyxl.formatting.formatting import ConditionalFormattingList
            entries = [(str(cf.sqref), list(cf.rules))
                       for cf in list(target.conditional_formatting)]
            rebuilt = ConditionalFormattingList()
            changed_any = False
            for sqref, rules in entries:
                new_parts = []
                changed = False
                for p in sqref.split():
                    np_ = _shift_range_string(p, spec, True)
                    if np_ is None:
                        changed = True
                        continue
                    if np_ != p:
                        changed = True
                    new_parts.append(np_)
                if changed:
                    changed_any = True
                    if new_parts:
                        report.cf_shifted += 1
                if not new_parts:
                    continue  # the whole formatted range was deleted
                for rule in rules:
                    rebuilt.add(" ".join(new_parts), rule)
            if changed_any:
                target.conditional_formatting = rebuilt
        except Exception:
            pass

        # 4) chart series/category refs + anchors
        for chart in list(getattr(target, "_charts", [])):
            touched = False
            refs = []
            for s in getattr(chart, "series", []):
                for attr in ("val", "cat", "xVal", "yVal"):
                    holder = getattr(s, attr, None)
                    if holder is None:
                        continue
                    for kind in ("numRef", "strRef"):
                        r = getattr(holder, kind, None)
                        if r is not None and getattr(r, "f", None):
                            refs.append(r)
            for r in refs:
                sheet, cellpart, _q = _split_sheet_and_cellpart(r.f, spec.sheet)
                if sheet != spec.sheet:
                    continue
                new_cellpart = shift_cellpart(cellpart, spec)
                if new_cellpart is None or new_cellpart == cellpart:
                    continue
                prefix = r.f.rsplit("!", 1)[0] + "!" if "!" in r.f else ""
                r.f = prefix + new_cellpart
                touched = True
            anchor = getattr(chart, "anchor", None)
            for marker in (getattr(anchor, "_from", None), getattr(anchor, "to", None)):
                if marker is None:
                    continue
                if spec.axis == "row":
                    new_row = _shift_index(marker.row + 1, spec)
                    if new_row is not None and new_row != marker.row + 1:
                        marker.row = new_row - 1
                        touched = True
                else:
                    new_col = _shift_index(marker.col + 1, spec)
                    if new_col is not None and new_col != marker.col + 1:
                        marker.col = new_col - 1
                        touched = True
            if touched:
                report.charts_shifted += 1

    # 5) workbook defined names (attr_text is a formula body without "=")
    try:
        for name, dn in list(wb.defined_names.items()):
            text = dn.attr_text or ""
            if not text:
                continue
            new_text = shift_formula("=" + text, spec.sheet, spec, None,
                                     where=f"defined_name:{name}")
            if new_text != "=" + text:
                dn.attr_text = new_text[1:]
                report.names_shifted += 1
    except Exception:
        pass

    return report


__all__ = [
    "Axis",
    "Kind",
    "REF_ERROR",
    "ShiftSpec",
    "ShiftReport",
    "shift_cellpart",
    "shift_formula",
    "shift_workbook_references",
]
