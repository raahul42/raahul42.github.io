"""
Shares outstanding from NSE -- the denominator, fetched locally.

NSE's quote API gates on a cookie handshake: GET the website once to pick up
cookies before /api/* answers. That works from a normal machine or a GitHub
runner, which is why this is a command you run rather than a value baked in.

    GET https://www.nseindia.com/api/quote-equity?symbol=FEDERALBNK
      -> securityInfo.issuedSize   (shares outstanding)
      -> priceInfo.lastPrice       (for headroom in rupees)

Caveats: ``issuedSize`` is *total* issued shares, so a DVR/non-voting class
overstates voting capital and understates ownership -- such names need a manual
override with a note. Promoter % is not here (see promoters.py). Be polite:
~400 symbols at 1.5s apart is ~10 minutes; do not parallelise.
"""

from __future__ import annotations

import csv
import gzip
import json
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

HOME = "https://www.nseindia.com"
QUOTE = HOME + "/api/quote-equity?symbol={sym}"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
    "Referer": HOME + "/get-quotes/equity",
}


def _opener():
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    op.addheaders = list(HEADERS.items())
    return op


def _read(resp) -> bytes:
    raw = resp.read()
    if resp.headers.get("Content-Encoding") == "gzip":
        return gzip.decompress(raw)
    return raw


def open_session(timeout: int = 20):
    """Warm the cookie jar. Without this every /api/ call 401s or hangs."""
    op = _opener()
    try:
        op.open(HOME, timeout=timeout).read(2048)
    except Exception:
        pass
    return op


def _nsepython_quote(symbol: str) -> dict | None:
    """Preferred path: nsepython does NSE's session handshake far more reliably
    than raw urllib, which NSE's anti-bot wall tends to block from home IPs.
    Install with `pip install nsepython`. Silently unavailable if not installed.
    """
    try:
        from nsepython import nse_eq  # type: ignore
    except Exception:
        return None
    try:
        return nse_eq(symbol)
    except Exception:
        return None


def fetch_one(op, symbol: str, timeout: int = 20) -> dict | None:
    payload = _nsepython_quote(symbol)
    if payload is None:
        url = QUOTE.format(sym=urllib.parse.quote(symbol))
        try:
            with op.open(url, timeout=timeout) as r:
                payload = json.loads(_read(r).decode())
        except Exception:
            return None
    if not isinstance(payload, dict):
        return None
    info = payload.get("securityInfo") or {}
    price = (payload.get("priceInfo") or {}).get("lastPrice")
    issued = info.get("issuedSize")
    try:
        issued = float(str(issued).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if not issued:
        return None
    return {
        "shares_outstanding": issued,
        "price": float(price) if price else None,
        "name": (payload.get("info") or {}).get("companyName", ""),
    }


def enrich_reference(
    universe_path: Path,
    out_path: Path,
    delay: float = 1.5,
    limit: int | None = None,
    only_missing: bool = True,
    symbols: list[str] | None = None,
) -> dict:
    """Walk the universe, fetch issuedSize per symbol, write shares_outstanding.csv.

    Existing rows with a value are preserved when ``only_missing``, so hand-
    verified overrides and promoter percentages are never clobbered.
    """
    from .universe import load_universe

    universe = load_universe(universe_path)
    if not universe:
        raise SystemExit(f"no universe at {universe_path}; run `mfht universe` first")

    cols = ["isin", "symbol", "name", "shares_outstanding", "promoter_pct",
            "price", "as_of", "source", "notes"]
    existing: dict[str, dict] = {}
    if out_path.exists():
        with open(out_path, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row.get("isin"):
                    existing[row["isin"].strip().upper()] = row

    op = open_session()
    today = time.strftime("%Y-%m-%d")
    fetched = failed = skipped = 0

    todo = [u for u in universe.values() if not symbols or u.symbol in set(symbols)]
    if limit:
        todo = todo[:limit]

    for i, u in enumerate(todo, 1):
        prev = existing.get(u.isin, {})
        if only_missing and (prev.get("shares_outstanding") or "").strip():
            skipped += 1
            continue
        got = fetch_one(op, u.symbol)
        if got:
            prev_src = (prev.get("source") or "").strip()
            quote_src = "NSE quote-equity securityInfo.issuedSize"
            source = prev_src if quote_src in prev_src else (
                f"{quote_src} | {prev_src}" if prev_src else quote_src
            )
            existing[u.isin] = {
                "isin": u.isin, "symbol": u.symbol, "name": u.name,
                "shares_outstanding": f"{got['shares_outstanding']:.0f}",
                "promoter_pct": prev.get("promoter_pct", ""),
                "price": f"{got['price']:.2f}" if got["price"] else "",
                "as_of": today,
                "source": source,
                "notes": prev.get("notes", ""),
            }
            fetched += 1
        else:
            existing.setdefault(u.isin, {
                "isin": u.isin, "symbol": u.symbol, "name": u.name,
                "shares_outstanding": "", "promoter_pct": "", "price": "",
                "as_of": "", "source": "", "notes": "NSE fetch failed",
            })
            failed += 1
        if i % 25 == 0:
            print(f"  {i}/{len(todo)}  ok={fetched} failed={failed} skipped={skipped}")
        time.sleep(delay)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for isin in sorted(existing):
            w.writerow({c: existing[isin].get(c, "") for c in cols})

    return {"fetched": fetched, "failed": failed, "skipped": skipped,
            "total_rows": len(existing)}
