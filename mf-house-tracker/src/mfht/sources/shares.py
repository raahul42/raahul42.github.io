"""
Voting paid-up capital reference data -- the weak link, stated plainly.

To turn "AMC X owns 42.1 lakh shares of Company Y" into "that is 8.3% of Y's
voting capital" you need Y's voting shares outstanding. There is no free,
complete, machine-readable Indian source. Options, all imperfect:
  - NSE/BSE shareholding filings: authoritative, quarterly, awkward to bulk-pull.
  - shares = market_cap / price: easy, but silently includes non-voting classes.
  - Index factsheets: give free-float factors for constituents only.

This module reads a community-maintained CSV. Rows without a verified
denominator produce status "UNKNOWN" downstream -- visibly, not silently.
"""

from __future__ import annotations

import csv
from pathlib import Path

from ..aggregate import VotingCapital

REQUIRED = ("isin",)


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

            # A blank share count is NOT a reason to drop the row. `mfht
            # promoters` and `mfht reference` populate different columns at
            # different times, so promoter_pct routinely exists before
            # shares_outstanding does. Dropping such rows silently discarded a
            # whole promoter fetch. Load with shares=0; compute() treats 0 as
            # unmeasurable and leaves status UNKNOWN.
            try:
                shares = float(row["shares_outstanding"])
            except (ValueError, TypeError, KeyError):
                shares = 0.0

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
    """How much of the observed holding universe we can actually measure.

    "Covered" means a usable *denominator*, not mere presence in the file.
    universe.csv seeds identity-only rows with blank share counts; counting
    those as covered would report 100% while measuring nothing.
    """
    present = {i for i in isins if i in reference}
    measurable = {i for i in present if reference[i].shares_outstanding}
    identity_only = present - measurable
    with_ff = {i for i in measurable if reference[i].free_float_shares is not None}
    return {
        "isins_seen": len(isins),
        "isins_with_capital": len(measurable),
        "isins_identified_only": len(identity_only),
        "isins_with_free_float": len(with_ff),
        "coverage_pct": round(len(measurable) / len(isins) * 100, 1) if isins else 0.0,
        "missing": sorted((isins - present) | identity_only)[:200],
    }
