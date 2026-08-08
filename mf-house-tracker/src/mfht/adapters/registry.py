"""
AMC -> adapter mapping.

Add an entry here when an AMC's workbook needs special handling. Everything
not listed falls back to the heuristic base adapter, which handles the
common SEBI-prescribed shape.

Contributing an adapter is the single most useful thing you can do for this
project. See CONTRIBUTING notes in the README.
"""

from __future__ import annotations

from .base import PortfolioAdapter, norm


class StackedSheetAdapter(PortfolioAdapter):
    """
    For AMCs that stack every scheme on one sheet, using a merged title row
    as the separator instead of one sheet per scheme.
    """

    stacked_sheets = True

    def parse(self, path):  # noqa: ANN001
        import openpyxl

        from ..aggregate import Holding  # noqa: F401  (documented shape)

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        holdings = []
        for ws in wb.worksheets:
            if not self.sheet_filter(ws.title):
                continue
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            # Split on rows that look like a scheme title: single non-empty
            # cell, no ISIN anywhere, and containing "fund" or "scheme".
            blocks, current, title = [], [], ws.title
            for row in rows:
                filled = [c for c in row if str(c or "").strip()]
                text = norm(filled[0]) if filled else ""
                if len(filled) == 1 and ("fund" in text or "scheme" in text):
                    if current:
                        blocks.append((title, current))
                    title, current = str(filled[0]).strip(), []
                else:
                    current.append(row)
            if current:
                blocks.append((title, current))

            for scheme, block in blocks:
                try:
                    holdings.extend(self.parse_rows(block, scheme))
                except ValueError:
                    continue
        wb.close()
        return holdings


# amc name (lowercased, as it appears in config/sources.yml) -> adapter class
REGISTRY: dict[str, type[PortfolioAdapter]] = {
    # "quant mutual fund": StackedSheetAdapter,
}


def adapter_for(amc: str) -> type[PortfolioAdapter]:
    return REGISTRY.get(norm(amc), PortfolioAdapter)
