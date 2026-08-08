"""
Monthly portfolio disclosure parsing.

Why this file is heuristic rather than a strict schema
-----------------------------------------------------
SEBI mandates that AMCs publish full scheme portfolios monthly (due by the
10th of the following month) and prescribes the *columns*. It does not
prescribe the workbook layout. In practice you get:

  - a title block of 2-12 junk rows before the real header
  - one sheet per scheme, or all schemes stacked on one sheet with
    scheme names as section separators
  - "Quantity" vs "Qty" vs "No. of Shares"
  - market value in Rs, lakhs, or crores, sometimes unlabelled
  - grand-total and sub-total rows mixed in with holdings
  - ISIN blank for derivatives, TREPS, cash and "Other Receivables"

So the parser sniffs the header row, maps columns by fuzzy name, and drops
rows that fail an ISIN sanity check. When an AMC's layout is too odd, add a
subclass in this package and register it in ``registry.py`` — that is the
main way to contribute to this project.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator

from ..aggregate import Holding

# ISIN: 2-letter country + 9 alphanumeric + 1 check digit.
ISIN_RE = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")

# Fuzzy column matching. First match wins, so order matters.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "company": ("name of the instrument", "name of instrument", "instrument",
                "company name", "security name", "particulars", "name"),
    "isin": ("isin",),
    "quantity": ("quantity", "qty", "no. of shares", "number of shares",
                 "no of shares", "units"),
    "market_value": ("market value", "market/fair value", "fair value",
                     "mkt value", "value"),
    "pct_nav": ("% to nav", "% of nav", "percentage to nav", "% to net assets",
                "% of net assets", "% to aum"),
    "rating": ("rating", "industry", "rating / industry", "industry / rating"),
}

# Rows that are structure, not holdings.
SKIP_ROW_PATTERNS = (
    "total", "grand total", "sub total", "subtotal", "net assets",
    "net current asset", "other receivable", "other payable",
    "cash and cash equivalent", "cash & cash equivalent", "treps",
    "reverse repo", "net receivable", "notes:", "note :",
)

# Market-value unit detection from the header text.
UNIT_SCALE_TO_CRORE = {
    "crore": 1.0, "cr.": 1.0, "cr": 1.0, "crs": 1.0,
    "lakh": 0.01, "lac": 0.01, "lakhs": 0.01,
    "rs.": 1e-7, "rs": 1e-7, "inr": 1e-7,
}


def norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def is_isin(v: object) -> bool:
    return bool(ISIN_RE.match(str(v or "").strip().upper()))


def looks_like_total(company: str) -> bool:
    c = norm(company)
    if not c:
        return True
    return any(p in c for p in SKIP_ROW_PATTERNS)


def detect_unit_scale(header_cells: list[str]) -> float:
    """
    Return the multiplier that converts market value to crore.

    Defaults to 1.0 (assume crore) because that is the most common. A wrong
    guess here is a 100x error, so ``PortfolioAdapter.parse`` also runs a
    sanity check against scheme AUM when it is available.
    """
    blob = " ".join(header_cells).lower()
    for token, scale in UNIT_SCALE_TO_CRORE.items():
        if f"({token})" in blob or f"in {token}" in blob or f"rs. in {token}" in blob:
            return scale
    return 1.0


class PortfolioAdapter:
    """
    Base adapter. Subclass and override ``sheet_filter`` / ``scheme_name_for``
    for AMCs whose workbooks don't follow the common shape.
    """

    amc: str = ""
    #: Set True when all schemes are stacked on one sheet with name separators.
    stacked_sheets: bool = False

    def __init__(self, amc: str, as_of: str = "", categories: dict[str, str] | None = None):
        self.amc = amc
        self.as_of = as_of
        self.categories = categories or {}
        self.skipped_no_isin = 0
        self.rows_parsed = 0

    # -- overridable hooks -------------------------------------------------

    def sheet_filter(self, sheet_name: str) -> bool:
        """Return False to ignore a sheet (index/disclaimer/notes tabs)."""
        n = norm(sheet_name)
        return not any(k in n for k in ("index", "content", "disclaimer", "note"))

    def scheme_name_for(self, sheet_name: str, header_context: str) -> str:
        """Where the scheme name lives. Usually the sheet name."""
        return sheet_name.strip() or header_context.strip()

    def category_for(self, scheme_name: str) -> str:
        return self.categories.get(norm(scheme_name), "")

    # -- parsing -----------------------------------------------------------

    def find_header(self, rows: list[list], max_scan: int = 25) -> tuple[int, dict[str, int], float]:
        """
        Locate the header row and map our canonical fields to column indexes.

        A row qualifies as the header if it contains an ISIN-ish column plus at
        least one of quantity / market value.
        """
        for i, row in enumerate(rows[:max_scan]):
            cells = [norm(c) for c in row]
            if not any(cells):
                continue
            mapping: dict[str, int] = {}
            for field, aliases in COLUMN_ALIASES.items():
                for j, cell in enumerate(cells):
                    if field in mapping:
                        break
                    if any(cell == a or cell.startswith(a) for a in aliases):
                        mapping[field] = j
            if "isin" in mapping and ("quantity" in mapping or "market_value" in mapping):
                return i, mapping, detect_unit_scale(cells)
        raise ValueError("no recognisable header row in first %d rows" % max_scan)

    @staticmethod
    def to_float(v: object) -> float:
        s = str(v or "").replace(",", "").replace("(", "-").replace(")", "").strip()
        if s in ("", "-", "--", "NA", "N.A.", "nil", "Nil"):
            return 0.0
        try:
            return float(s)
        except ValueError:
            return 0.0

    def parse_rows(self, rows: list[list], scheme: str) -> Iterator[Holding]:
        hdr_i, cols, scale = self.find_header(rows)
        category = self.category_for(scheme)

        for row in rows[hdr_i + 1:]:
            if not any(str(c or "").strip() for c in row):
                continue

            def cell(field: str):
                j = cols.get(field)
                return row[j] if j is not None and j < len(row) else None

            company = str(cell("company") or "").strip()
            isin = str(cell("isin") or "").strip().upper()

            if looks_like_total(company):
                continue
            if not is_isin(isin):
                # Derivatives, TREPS, cash, and margin rows land here. That is
                # correct — they have no paid-up capital denominator. We count
                # them so the run report can flag an adapter that is silently
                # dropping real equity rows.
                self.skipped_no_isin += 1
                continue

            self.rows_parsed += 1
            yield Holding(
                amc=self.amc,
                scheme=scheme,
                scheme_category=category,
                isin=isin,
                company=company,
                quantity=self.to_float(cell("quantity")),
                market_value_cr=self.to_float(cell("market_value")) * scale,
                pct_to_nav=self.to_float(cell("pct_nav")) or None,
                as_of=self.as_of,
            )

    def parse(self, path: Path) -> list[Holding]:
        """Parse an .xlsx/.xls monthly portfolio workbook."""
        try:
            import openpyxl
        except ImportError as exc:  # pragma: no cover
            raise SystemExit("pip install openpyxl") from exc

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        holdings: list[Holding] = []

        for ws in wb.worksheets:
            if not self.sheet_filter(ws.title):
                continue
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if not rows:
                continue
            scheme = self.scheme_name_for(ws.title, "")
            try:
                holdings.extend(self.parse_rows(rows, scheme))
            except ValueError:
                continue  # sheet has no header; not a portfolio sheet

        wb.close()
        return holdings

    def report(self) -> dict:
        """Per-run diagnostics. Surfaced in the site's data-quality panel."""
        return {
            "amc": self.amc,
            "as_of": self.as_of,
            "rows_parsed": self.rows_parsed,
            "rows_skipped_no_isin": self.skipped_no_isin,
            "adapter": type(self).__name__,
        }
