"""
Promoter shareholding from NSE's shareholding-pattern master.

This endpoint makes free float automatable rather than manual:

    GET https://www.nseindia.com/api/corporate-share-holdings-master
        ?index=equities&symbol=FEDERALBNK

One record per quarterly SEBI LODR Reg-31 filing, newest first:
    date          "30-JUN-2026"     quarter end the filing covers
    pr_and_prgrp  "22.74"           promoter and promoter group %
    public_val    "77.26"           public %
    employeeTrusts "0"              ESOP trust %, disclosed separately
    xbrl          "https://..."     the filing itself, for citation

Unlike /api/quote-equity this needs no cookie handshake.

Two gotchas: ``isin`` is present on some records and null on others, so match
on the universe symbol instead; and promoter + public should sum to 100 -- when
they don't the filing is odd (partly-paid shares, pending transmission, DRs) and
we refuse the row rather than store a figure we cannot reconcile.
"""

from __future__ import annotations

import csv
import gzip
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

MASTER = ("https://www.nseindia.com/api/corporate-share-holdings-master"
          "?index=equities&symbol={sym}")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-shareholding-pattern",
}

#: promoter% + public% must reconcile to 100 within this many points.
TOLERANCE = 0.5

_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


@dataclass(frozen=True)
class Shareholding:
    symbol: str
    promoter_pct: float
    public_pct: float
    employee_trust_pct: float
    quarter_end: str
    filing_url: str
    company_name: str = ""
    note: str = ""

    @property
    def reconciles(self) -> bool:
        return abs(self.promoter_pct + self.public_pct - 100.0) <= TOLERANCE


def parse_nse_date(s: str) -> str:
    """'30-JUN-2026' -> '2026-06-30'. Returns '' when unparseable."""
    try:
        d, m, y = str(s).strip().split("-")
        return f"{int(y):04d}-{_MONTHS[m.upper()[:3]]:02d}-{int(d):02d}"
    except Exception:
        return ""


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _fetch_records(symbol: str, timeout: int) -> list | None:
    """Prefer nsepython (handles NSE's anti-bot session); fall back to urllib.

    Raw urllib gets blocked from home IPs by NSE's wall -- nsepython does the
    homepage cookie dance properly. `pip install nsepython` to enable it.
    """
    url = MASTER.format(sym=urllib.parse.quote(symbol))
    try:
        from nsepython import nsefetch  # type: ignore
        recs = nsefetch(url)
        if isinstance(recs, list):
            return recs
    except Exception:
        pass
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return json.loads(raw.decode())
    except Exception:
        return None


def fetch_shareholding(symbol: str, timeout: int = 25) -> Shareholding | None:
    records = _fetch_records(symbol, timeout)
    if not isinstance(records, list) or not records:
        return None

    records = [r for r in records if isinstance(r, dict)]
    if not records:
        return None
    rec = sorted(records, key=lambda r: parse_nse_date(r.get("date", "")), reverse=True)[0]
    promoter = _num(rec.get("pr_and_prgrp"))
    public = _num(rec.get("public_val"))
    if promoter is None or public is None:
        return None

    return Shareholding(
        symbol=symbol, promoter_pct=promoter, public_pct=public,
        employee_trust_pct=_num(rec.get("employeeTrusts")) or 0.0,
        quarter_end=parse_nse_date(rec.get("date", "")),
        filing_url=rec.get("xbrl") or "",
        company_name=(rec.get("name") or "").strip(),
        note=(rec.get("remarksWeb") or "").strip(),
    )


def enrich_promoters(
    universe_path: Path,
    out_path: Path,
    delay: float = 1.2,
    limit: int | None = None,
    only_missing: bool = True,
    symbols: list[str] | None = None,
) -> dict:
    """Fill ``promoter_pct`` in shares_outstanding.csv from NSE filings.

    Touches only the promoter column and its provenance. Rows that do not
    reconcile to 100 are skipped and counted -- a wrong free-float denominator
    is worse than an absent one.
    """
    from .universe import load_universe

    universe = load_universe(universe_path)
    if not universe:
        raise SystemExit(f"no universe at {universe_path}; run `mfht universe` first")

    cols = ["isin", "symbol", "name", "shares_outstanding", "promoter_pct",
            "price", "as_of", "source", "notes"]
    rows: dict[str, dict] = {}
    if out_path.exists():
        with open(out_path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("isin"):
                    rows[r["isin"].strip().upper()] = r

    todo = [u for u in universe.values() if not symbols or u.symbol in set(symbols)]
    if only_missing:
        todo = [u for u in todo
                if not (rows.get(u.isin, {}).get("promoter_pct") or "").strip()]
    if limit:
        todo = todo[:limit]

    done = failed = unreconciled = 0
    for i, u in enumerate(todo, 1):
        sh = fetch_shareholding(u.symbol)
        row = rows.setdefault(u.isin, {c: "" for c in cols})
        row.update({"isin": u.isin, "symbol": u.symbol, "name": row.get("name") or u.name})

        if sh is None:
            failed += 1
            row["notes"] = row.get("notes") or "promoter fetch failed"
        elif not sh.reconciles:
            unreconciled += 1
            row["notes"] = (f"promoter {sh.promoter_pct}% + public {sh.public_pct}% "
                            f"!= 100 in {sh.quarter_end} filing; not stored")
        else:
            row["promoter_pct"] = f"{sh.promoter_pct:g}"
            if not (row.get("as_of") or "").strip() and sh.quarter_end:
                row["as_of"] = sh.quarter_end
            shp_tag = f"NSE SHP {sh.quarter_end}: {sh.filing_url}"
            prev_src = (row.get("source") or "").strip()
            if shp_tag not in prev_src:
                row["source"] = f"{prev_src} | {shp_tag}" if prev_src else shp_tag
            if sh.employee_trust_pct:
                note_prefix = f"{row['notes']}; " if (row.get("notes") or "").strip() else ""
                row["notes"] = f"{note_prefix}employee trust {sh.employee_trust_pct:g}% (counted as public)"
            done += 1

        if i % 25 == 0:
            print(f"  {i}/{len(todo)}  ok={done} failed={failed} unreconciled={unreconciled}")
        time.sleep(delay)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for isin in sorted(rows):
            w.writerow({c: rows[isin].get(c, "") for c in cols})

    return {"stored": done, "failed": failed, "unreconciled": unreconciled,
            "attempted": len(todo)}
