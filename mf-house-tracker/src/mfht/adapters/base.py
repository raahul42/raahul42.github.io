"""
Monthly portfolio disclosure parsing.

Why this file is heuristic rather than a strict schema
-----------------------------------------------------
SEBI mandates monthly scheme portfolios (due by the 10th of the following
month) and prescribes the *columns*, not the workbook layout. In practice:
  - a title block of 2-12 junk rows before the real header
  - one sheet per scheme, or all schemes stacked with name separators
  - "Quantity" vs "Qty" vs "No. of Shares"
  - market value in Rs, lakhs, or crores, sometimes unlabelled
  - grand/sub-total rows mixed in with holdings
  - ISIN blank for derivatives, TREPS, cash and "Other Receivables"

So the parser sniffs the header, maps columns fuzzily, and drops rows that fail
an ISIN check. When a layout is too odd, subclass and register in registry.py.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Iterator

from ..aggregate import Holding

ISIN_RE = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")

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

TOTAL_ROW_PATTERNS = (
    "total", "grand total", "sub total", "subtotal", "net assets",
    "notes:", "note :",
)

NON_EQUITY_PATTERNS = (
    "net current asset", "other receivable", "other payable",
    "cash and cash equivalent", "cash & cash equivalent", "treps",
    "reverse repo", "net receivable",
)

SKIP_ROW_PATTERNS = TOTAL_ROW_PATTERNS + NON_EQUITY_PATTERNS

UNIT_SCALE_TO_CRORE = {
    "crore": 1.0, "cr.": 1.0, "cr": 1.0, "crs": 1.0,
    "lakh": 0.01, "lac": 0.01, "lakhs": 0.01,
    "rs.": 1e-7, "rs": 1e-7, "inr": 1e-7,
}


def norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


# Disclosure dates live in the title block, in whatever phrasing the AMC likes.
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

_DATE_PATTERNS = (
    re.compile(r"(\d{1,2})(?:st|nd|rd|th)?[\s,-]+([a-z]{3,9})[\s,-]+(\d{4})"),
    re.compile(r"([a-z]{3,9})[\s,-]+(\d{1,2})(?:st|nd|rd|th)?[\s,-]+(\d{4})"),
    re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})"),
)


def extract_as_of(rows: list[list], max_scan: int = 12) -> str:
    """Pull the disclosure date out of a title block as ISO, or "" if none.

    Never guess: a wrong as-of makes stale data look current, the one lie this
    project must not tell.
    """
    blob = " ".join(norm(c) for row in rows[:max_scan] for c in row if c is not None)
    if not blob:
        return ""
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(blob):
            a, b, y = m.groups()
            try:
                year = int(y)
                if not (2000 <= year <= 2100):
                    continue
                if a.isdigit() and b.isdigit():
                    day, mon = int(a), int(b)
                elif a.isdigit():
                    day, mon = int(a), _MONTHS.get(b[:3], 0)
                else:
                    mon, day = _MONTHS.get(a[:3], 0), int(b)
                if 1 <= mon <= 12 and 1 <= day <= 31:
                    return f"{year:04d}-{mon:02d}-{day:02d}"
            except (ValueError, TypeError):
                continue
    return ""


def is_isin(v: object) -> bool:
    return bool(ISIN_RE.match(str(v or "").strip().upper()))


def is_total_row(company: str) -> bool:
    c = norm(company)
    if not c:
        return True
    return any(p in c for p in TOTAL_ROW_PATTERNS)


def looks_like_total(company: str) -> bool:
    c = norm(company)
    if not c:
        return True
    return any(p in c for p in SKIP_ROW_PATTERNS)


def detect_unit_scale(header_cells: list[str]) -> float:
    """Multiplier converting market value to crore. Defaults to 1.0 (crore)."""
    blob = " ".join(header_cells).lower()
    for token, scale in UNIT_SCALE_TO_CRORE.items():
        if f"({token})" in blob or f"in {token}" in blob or f"rs. in {token}" in blob:
            return scale
    return 1.0


class PortfolioAdapter:
    """Base adapter. Subclass ``sheet_filter`` / ``scheme_name_for`` for AMCs
    whose workbooks don't follow the common shape."""

    amc: str = ""
    stacked_sheets: bool = False

    def __init__(self, amc: str, as_of: str = "", categories: dict[str, str] | None = None):
        self.amc = amc
        self.as_of = as_of
        self.categories = categories or {}
        self.skipped_no_isin = 0
        self.rows_parsed = 0
        #: Date read out of the workbook when none was supplied.
        self.detected_as_of = ""

    def sheet_filter(self, sheet_name: str) -> bool:
        n = norm(sheet_name)
        return not any(k in n for k in ("index", "content", "disclaimer", "note"))

    def scheme_name_for(self, sheet_name: str, header_context: str) -> str:
        return sheet_name.strip() or header_context.strip()

    def category_for(self, scheme_name: str) -> str:
        return self.categories.get(norm(scheme_name), "")

    def find_header(self, rows: list[list], max_scan: int = 25) -> tuple[int, dict[str, int], float]:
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
            val = float(s)
            return val if math.isfinite(val) else 0.0
        except ValueError:
            return 0.0

    def parse_rows(self, rows: list[list], scheme: str) -> Iterator[Holding]:
        hdr_i, cols, scale = self.find_header(rows)
        category = self.category_for(scheme)
        as_of = self.as_of or extract_as_of(rows[:hdr_i] or rows)
        if as_of and not self.detected_as_of:
            self.detected_as_of = as_of

        for row in rows[hdr_i + 1:]:
            if not any(str(c or "").strip() for c in row):
                continue

            def cell(field: str):
                j = cols.get(field)
                return row[j] if j is not None and j < len(row) else None

            company = str(cell("company") or "").strip()
            isin = str(cell("isin") or "").strip().upper()
            if is_total_row(company):
                continue
            if not is_isin(isin):
                self.skipped_no_isin += 1
                continue

            self.rows_parsed += 1
            yield Holding(
                amc=self.amc, scheme=scheme, scheme_category=category, isin=isin,
                company=company, quantity=self.to_float(cell("quantity")),
                market_value_cr=self.to_float(cell("market_value")) * scale,
                pct_to_nav=self.to_float(cell("pct_nav")) or None, as_of=as_of,
            )

    def parse(self, path: Path) -> list[Holding]:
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
                continue
        wb.close()
        return holdings

    def report(self) -> dict:
        return {
            "amc": self.amc,
            "as_of": self.as_of or self.detected_as_of,
            "rows_parsed": self.rows_parsed,
            "rows_skipped_no_isin": self.skipped_no_isin,
            "adapter": type(self).__name__,
            "detected_as_of": self.detected_as_of,
        }
