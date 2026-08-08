"""
The investable universe: which companies are midcap vs smallcap, with ISINs.

Source: NSE Indices constituent lists, fetchable as plain CSV:
    https://nsearchives.nseindia.com/content/indices/ind_niftymidcap150list.csv
    https://nsearchives.nseindia.com/content/indices/ind_niftysmallcap250list.csv
Columns: Company Name, Industry, Symbol, Series, ISIN Code

Why this matters beyond labelling: SEBI defines midcap as companies ranked
101-250 by full market cap -- exactly 150 names -- and a midcap fund must hold
>=65% there. The universe does not grow when money flows in, so knowing which
of those 150 an AMC already crowds is the whole game.

AMFI reclassifies twice a year, so re-run `mfht universe` after each revision.
data/reference/universe.csv is committed so a fresh clone works offline.
"""

from __future__ import annotations

import csv
import io
import urllib.request
from dataclasses import dataclass
from pathlib import Path

INDEX_URLS = {
    "midcap150": "https://nsearchives.nseindia.com/content/indices/ind_niftymidcap150list.csv",
    "smallcap250": "https://nsearchives.nseindia.com/content/indices/ind_niftysmallcap250list.csv",
    "largemidcap250": "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv",
    "microcap250": "https://nsearchives.nseindia.com/content/indices/ind_niftymicrocap250list.csv",
}

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


@dataclass(frozen=True)
class UniverseRow:
    isin: str
    symbol: str
    name: str
    industry: str
    index: str


def fetch_index(index: str, timeout: int = 30) -> list[UniverseRow]:
    url = INDEX_URLS.get(index)
    if not url:
        raise ValueError(f"unknown index {index!r}; known: {sorted(INDEX_URLS)}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8-sig")

    out: list[UniverseRow] = []
    for row in csv.DictReader(io.StringIO(text)):
        isin = (row.get("ISIN Code") or "").strip().upper()
        if not isin:
            continue
        out.append(UniverseRow(
            isin=isin,
            symbol=(row.get("Symbol") or "").strip(),
            name=(row.get("Company Name") or "").strip(),
            industry=(row.get("Industry") or "").strip(),
            index=index,
        ))
    return out


def build_universe(out_path: Path, indices: list[str] | None = None) -> Path:
    """Fetch the given indices and write data/reference/universe.csv.

    Earlier indices win on ISIN collision, so a name in two lists keeps its
    more-senior index label.
    """
    indices = indices or ["midcap150", "smallcap250"]
    seen: dict[str, UniverseRow] = {}
    for idx in indices:
        for row in fetch_index(idx):
            seen.setdefault(row.isin, row)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["isin", "symbol", "name", "industry", "index"])
        for r in sorted(seen.values(), key=lambda r: (r.index, r.name)):
            w.writerow([r.isin, r.symbol, r.name, r.industry, r.index])
    return out_path


def load_universe(path: Path) -> dict[str, UniverseRow]:
    if not path.exists():
        return {}
    out: dict[str, UniverseRow] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            isin = (row.get("isin") or "").strip().upper()
            if isin:
                out[isin] = UniverseRow(
                    isin=isin, symbol=row.get("symbol", ""), name=row.get("name", ""),
                    industry=row.get("industry", ""), index=row.get("index", ""),
                )
    return out
