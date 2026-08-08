"""
Voting paid-up capital reference data -- the weak link, stated plainly.

To turn "AMC X owns 42.1 lakh shares of Company Y" into "that is 8.3% of
Y's voting capital" you need Y's voting shares outstanding. There is no free,
complete, machine-readable Indian source for this. Options, all imperfect:

  - NSE/BSE shareholding pattern filings: authoritative, quarterly, per
    company, awkward to bulk-download.
  - shares_outstanding = market_cap / price: easy, but both inputs drift and
    it silently includes non-voting classes.
  - Index factsheets: give free-float *factors* for constituents only.

So this module reads a community-maintained CSV. Rows without a verified
denominator produce status "UNKNOWN" downstream -- visibly, not silently.
Improving coverage of this one file is the highest-leverage contribution to
the project.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..aggregate import VotingCapital

REQUIRED = ("isin", "shares_outstanding")


def load_reference(path: Path) -> dict[str, VotingCapital]:
    ref: dict[str, VotingCapital] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing columns {missing}")
        for row in reader:
            isin = (row.get("isin") or "").strip().upper()
            if not isin:
                continue
            try:
                shares = float(row["shares_outstanding"])
            except (ValueError, TypeError):
                continue

            def num(key):
                try:
                    return float(row[key])
                except (KeyError, ValueError, TypeError):
                    return None

            ref[isin] = VotingCapital(
                isin=isin,
                symbol=(row.get("symbol") or "").strip(),
                name=(row.get("name") or "").strip(),
                shares_outstanding=shares,
                promoter_pct=num("promoter_pct"),
                price=num("price"),
                as_of=(row.get("as_of") or "").strip(),
                source=(row.get("source") or "").strip(),
                notes=(row.get("notes") or "").strip(),
            )
    return ref


def coverage(reference: dict, isins: set[str]) -> dict:
    """How much of the observed holding universe we can actually measure."""
    known = {i for i in isins if i in reference}
    with_ff = {i for i in known if reference[i].free_float_shares is not None}
    return {
        "isins_seen": len(isins),
        "isins_with_capital": len(known),
        "isins_with_free_float": len(with_ff),
        "coverage_pct": round(len(known) / len(isins) * 100, 1) if isins else 0.0,
        "missing": sorted(isins - known)[:200],
    }
