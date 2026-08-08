"""
Scheme master: scheme code -> fund house + SEBI category.

Source: https://api.mfapi.in  (free, no auth, no key, rate-limited)

This is the one genuinely reliable free source in the whole stack. It gives
us the AMC and SEBI category for ~14k scheme/plan combinations, which is
what lets the tracker answer "top funds by AUM within a category" without
us hand-maintaining a taxonomy.

It does NOT give holdings or AUM. Holdings come from adapters/, AUM from
sources/amfi_aum.py.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path

BASE = "https://api.mfapi.in"
UA = "mf-house-tracker/0.1 (+https://github.com/YOUR_USER/mf-house-tracker)"

# Plan/option suffixes we collapse so "HDFC Mid Cap Fund - Direct - Growth"
# and "... - Regular - IDCW" fold into one fund for AUM ranking purposes.
PLAN_TOKENS = (
    "direct plan", "regular plan", "direct", "regular",
    "growth", "idcw", "payout", "reinvestment", "dividend",
    "bonus", "option", "plan", "-",
)


@dataclass(frozen=True)
class Scheme:
    scheme_code: int
    scheme_name: str
    fund_house: str = ""
    scheme_category: str = ""
    scheme_type: str = ""
    isin_growth: str | None = None

    @property
    def fund_key(self) -> str:
        """Collapse plan/option variants to a single logical fund."""
        name = self.scheme_name.lower()
        for tok in PLAN_TOKENS:
            name = name.replace(tok, " ")
        return " ".join(name.split())

    def to_dict(self) -> dict:
        return asdict(self)


def _get(url: str, retries: int = 3, backoff: float = 1.5):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    last: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as exc:  # noqa: BLE001 - surface after retries
            last = exc
            time.sleep(backoff ** attempt)
    raise RuntimeError(f"GET {url} failed after {retries} tries: {last}")


def list_schemes(limit: int = 500, max_pages: int | None = None) -> list[Scheme]:
    """Page through /mf. Returns bare code+name; enrich() adds house/category."""
    out: list[Scheme] = []
    offset, page = 0, 0
    while True:
        rows = _get(f"{BASE}/mf?limit={limit}&offset={offset}")
        if not rows:
            break
        for r in rows:
            out.append(
                Scheme(scheme_code=r["schemeCode"], scheme_name=r["schemeName"])
            )
        offset += limit
        page += 1
        if max_pages and page >= max_pages:
            break
        time.sleep(0.2)  # be a good citizen; this API is a volunteer effort
    return out


def enrich(scheme: Scheme) -> Scheme:
    """Fetch fund_house + scheme_category for one scheme (1 request each)."""
    meta = _get(f"{BASE}/mf/{scheme.scheme_code}/latest").get("meta", {})
    return Scheme(
        scheme_code=scheme.scheme_code,
        scheme_name=scheme.scheme_name,
        fund_house=meta.get("fund_house", "") or "",
        scheme_category=meta.get("scheme_category", "") or "",
        scheme_type=meta.get("scheme_type", "") or "",
        isin_growth=meta.get("isin_growth"),
    )


def build_master(out_path: Path, limit: int = 500,
                 max_pages: int | None = None,
                 enrich_all: bool = False) -> Path:
    """
    Write a scheme master JSON.

    ``enrich_all=True`` is ~14k requests. Don't do that casually — the API is
    free and volunteer-run. The GitHub Action does it once a month and caches
    the result; incremental runs only enrich codes not already in the cache.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cache: dict[str, dict] = {}
    if out_path.exists():
        cache = {str(s["scheme_code"]): s for s in json.loads(out_path.read_text())}

    schemes = list_schemes(limit=limit, max_pages=max_pages)
    result: list[dict] = []
    for s in schemes:
        hit = cache.get(str(s.scheme_code))
        if hit and hit.get("fund_house"):
            result.append(hit)
            continue
        if enrich_all:
            try:
                s = enrich(s)
            except RuntimeError:
                pass  # keep the bare row; better than dropping the scheme
            time.sleep(0.15)
        result.append(s.to_dict())

    out_path.write_text(json.dumps(result, indent=1))
    return out_path
