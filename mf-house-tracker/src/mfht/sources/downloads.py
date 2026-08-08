"""
Getting monthly portfolio workbooks onto disk.

Why there is no scraper here
----------------------------
Every top-10 AMC serves its disclosure page as a JavaScript application. Fetch
HDFC's monthly-portfolio URL and the HTML literally contains "No result found!!"
-- the file list arrives later from an internal API. Ten bespoke scrapers
against ten undocumented internal APIs would break within months and fail
*silently*, the worst outcome for a tracker whose value is trustworthy numbers.

So this module does three things that do not rot:
  1. ``manual_instructions`` -- where to click, per AMC.
  2. ``sort_inbox``          -- the actual friction: after downloading you have
                                ten files called "Monthly Portfolio.xlsx" in
                                ~/Downloads. This identifies each one's AMC by
                                reading the file and files it correctly.
  3. ``doctor``              -- parse-check everything before a real build.

``RESOLVERS`` exists for the day someone finds a stable direct URL. Nothing
depends on that happening.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

SPREADSHEET_SUFFIXES = (".xlsx", ".xls", ".xlsm")

#: Canonical AMC -> tokens identifying it in a workbook or filename. First match
#: wins, so distinctive tokens first; avoid colliding substrings.
AMC_FINGERPRINTS: dict[str, tuple[str, ...]] = {
    "SBI Mutual Fund": ("sbi mutual fund", "sbi funds management", "sbimf"),
    "ICICI Prudential Mutual Fund": ("icici prudential", "icicipru", "ipru"),
    "HDFC Mutual Fund": ("hdfc mutual fund", "hdfc asset management", "hdfcfund"),
    "Nippon India Mutual Fund": ("nippon india", "nipponindia", "reliance nippon"),
    "Kotak Mahindra Mutual Fund": ("kotak mahindra", "kotakmf", "kotak mutual"),
    "Aditya Birla Sun Life Mutual Fund": ("aditya birla sun life", "absl", "birla sun life"),
    "UTI Mutual Fund": ("uti mutual fund", "uti asset management", "utimf"),
    "Axis Mutual Fund": ("axis mutual fund", "axis asset management", "axismf"),
    "DSP Mutual Fund": ("dsp mutual fund", "dsp asset", "dspim"),
    "Tata Mutual Fund": ("tata mutual fund", "tata asset management", "tatamutualfund"),
    "Mirae Asset Mutual Fund": ("mirae asset",),
    "Edelweiss Mutual Fund": ("edelweiss",),
    "Motilal Oswal Mutual Fund": ("motilal oswal",),
    "PPFAS Mutual Fund": ("ppfas", "parag parikh"),
    "Invesco Mutual Fund": ("invesco",),
    "Bandhan Mutual Fund": ("bandhan",),
    "quant Mutual Fund": ("quant mutual fund", "quant money managers"),
    "HSBC Mutual Fund": ("hsbc",),
    "Franklin Templeton Mutual Fund": ("franklin templeton", "franklin india"),
    "Canara Robeco Mutual Fund": ("canara robeco",),
}

#: Where a human goes to get the file. The listings are JS-rendered, which is
#: exactly why these are links, not scrapes.
PORTFOLIO_PAGES: dict[str, str] = {
    "SBI Mutual Fund": "https://www.sbimf.com/statutory-disclosure/portfolio",
    "ICICI Prudential Mutual Fund": "https://www.icicipruamc.com/downloads/portfolio-disclosure",
    "HDFC Mutual Fund": "https://www.hdfcfund.com/statutory-disclosure/portfolio/monthly-portfolio",
    "Nippon India Mutual Fund": "https://mf.nipponindiaim.com/investor-service/downloads/portfolio",
    "Kotak Mahindra Mutual Fund": "https://www.kotakmf.com/Information/forms-and-downloads",
    "Aditya Birla Sun Life Mutual Fund": "https://mutualfund.adityabirlacapital.com/forms-and-downloads",
    "UTI Mutual Fund": "https://www.utimf.com/forms-and-downloads",
    "Axis Mutual Fund": "https://www.axismf.com/statutory-disclosures",
    "DSP Mutual Fund": "https://www.dspim.com/mandatory-disclosures",
    "Tata Mutual Fund": "https://www.tatamutualfund.com/statutory-disclosure",
}

RESOLVERS: dict[str, object] = {}


def norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


@dataclass
class Identified:
    path: Path
    amc: str | None
    matched_on: str = ""
    evidence: str = ""


@dataclass
class DoctorReport:
    amc: str
    path: Path
    ok: bool
    holdings: int = 0
    skipped_no_isin: int = 0
    error: str = ""
    sheets: int = 0


def _peek_workbook(path: Path, max_rows: int = 40) -> str:
    """Lowercased blob of the first rows across the first few sheets.

    AMCs print their own name in the title block, so this beats the filename --
    which is routinely just "Monthly Portfolio.xlsx".
    """
    try:
        import openpyxl
    except ImportError:
        return ""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return ""
    chunks: list[str] = [norm(s) for s in wb.sheetnames[:8]]
    try:
        for ws in wb.worksheets[:3]:
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= max_rows:
                    break
                chunks.append(" ".join(norm(c) for c in row if c is not None))
    except Exception:
        pass
    finally:
        wb.close()
    return " ".join(chunks)


def identify(path: Path) -> Identified:
    """Which AMC a workbook belongs to. Filename first, then content."""
    fname = norm(path.name)
    for amc, tokens in AMC_FINGERPRINTS.items():
        for tok in tokens:
            if tok in fname:
                return Identified(path, amc, "filename", tok)
    blob = _peek_workbook(path)
    if not blob:
        return Identified(path, None, "", "unreadable or not a workbook")
    for amc, tokens in AMC_FINGERPRINTS.items():
        for tok in tokens:
            if tok in blob:
                return Identified(path, amc, "content", tok)
    return Identified(path, None, "", "no AMC fingerprint found")


def sort_inbox(inbox: Path, downloads: Path, move: bool = False,
               only: set[str] | None = None) -> dict:
    """File every spreadsheet in ``inbox`` into ``downloads/<AMC Name>/``.

    Copies by default -- an accidental --move on ~/Downloads would be a bad
    afternoon. Unidentifiable files are reported, never guessed at.
    """
    if not inbox.is_dir():
        raise SystemExit(f"inbox is not a directory: {inbox}")
    files = [p for p in sorted(inbox.iterdir())
             if p.is_file() and p.suffix.lower() in SPREADSHEET_SUFFIXES
             and not p.name.startswith("~$")]
    placed: list[tuple[str, Path]] = []
    unknown: list[Identified] = []
    skipped: list[Path] = []
    for f in files:
        ident = identify(f)
        if ident.amc is None:
            unknown.append(ident)
            continue
        if only and ident.amc not in only:
            skipped.append(f)
            continue
        dest_dir = downloads / ident.amc
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f.name
        if dest.exists() and dest.stat().st_size == f.stat().st_size:
            placed.append((ident.amc, dest))
            continue
        (shutil.move if move else shutil.copy2)(str(f), str(dest))
        placed.append((ident.amc, dest))
    return {"scanned": len(files), "placed": placed, "unknown": unknown,
            "skipped": skipped, "by_amc": sorted({a for a, _ in placed})}


def doctor(downloads: Path, categories: dict[str, str] | None = None) -> list[DoctorReport]:
    """Parse-check every workbook without building. A zero-holdings result
    almost always means the adapter did not fit the layout."""
    from ..adapters.registry import adapter_for

    if not downloads.is_dir():
        raise SystemExit(f"not a directory: {downloads}")
    reports: list[DoctorReport] = []
    for amc_dir in sorted(p for p in downloads.iterdir() if p.is_dir()):
        amc = amc_dir.name
        books = sorted(p for p in amc_dir.iterdir()
                       if p.suffix.lower() in SPREADSHEET_SUFFIXES and not p.name.startswith("~$"))
        if not books:
            reports.append(DoctorReport(amc, amc_dir, False, error="no workbooks in folder"))
            continue
        for book in books:
            ad = adapter_for(amc)(amc=amc, as_of="", categories=categories or {})
            try:
                holdings = ad.parse(book)
                sheets = 0
                try:
                    import openpyxl
                    wb = openpyxl.load_workbook(book, read_only=True, data_only=True)
                    sheets = len(wb.sheetnames); wb.close()
                except Exception:
                    pass
                reports.append(DoctorReport(
                    amc=amc, path=book, ok=bool(holdings), holdings=len(holdings),
                    skipped_no_isin=ad.skipped_no_isin, sheets=sheets,
                    error="" if holdings else "parsed 0 holdings -- adapter likely does not fit this layout"))
            except Exception as exc:  # noqa: BLE001
                reports.append(DoctorReport(amc, book, False, error=str(exc)[:160]))
    return reports


def manual_instructions(amcs: list[str] | None = None) -> str:
    names = amcs or list(PORTFOLIO_PAGES)
    lines = [
        "Monthly portfolio workbooks -- manual download",
        "=" * 62, "",
        "SEBI requires these by the 10th of the following month, so run this",
        "after the 12th. Every AMC below serves its file list via JavaScript,",
        "so these have to be clicked rather than fetched.", "",
        "On each page: find the latest month, download the .xlsx (not the PDF).",
        "Save everything to one folder; sorting is handled for you.", "",
    ]
    for i, amc in enumerate(names, 1):
        lines.append(f"{i:2d}. {amc}")
        lines.append(f"    {PORTFOLIO_PAGES.get(amc, '(no page recorded)')}")
    lines += [
        "", "-" * 62, "Then, to file them and check they parse:", "",
        "    python -m mfht download --inbox ~/Downloads",
        "    python -m mfht doctor", "",
        "You do not need all ten. The tracker builds with whatever is present",
        "and the Data Quality tab shows which houses are missing.",
    ]
    return "\n".join(lines)
