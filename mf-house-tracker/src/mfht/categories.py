"""
Category-wise league tables: top funds by AUM within each SEBI category.

Two things this module deliberately does:

1. Collapses plan/option variants. AMFI reports AUM per plan; a fund with
   Direct-Growth, Direct-IDCW, Regular-Growth and Regular-IDCW appears four
   times. Ranking on plan-level AUM is meaningless, so we fold on
   ``Scheme.fund_key``.

2. Computes a *capacity ratio* — fund AUM as a share of the total AUM in its
   own category. This is a crude proxy for "how much of the category's
   crowding is this one fund", and it is the number that generalises across
   categories where a hard investable universe (like midcap's 150 names) is
   not cleanly defined.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, asdict

# Categories where a constrained investable universe makes size genuinely
# binding. Used only to annotate the UI, not to filter anything.
CAPACITY_SENSITIVE = {
    "Equity Scheme - Small Cap Fund": "~250-name floor (ranked 251+)",
    "Equity Scheme - Mid Cap Fund": "150-name universe (ranked 101-250)",
    "Equity Scheme - Large & Mid Cap Fund": "partly midcap-constrained",
    "Equity Scheme - Sectoral/ Thematic": "narrow by construction",
    "Equity Scheme - Focused Fund": "max 30 stocks by mandate",
}


@dataclass
class FundRow:
    fund_key: str
    display_name: str
    amc: str
    category: str
    aum_cr: float
    plan_count: int = 0
    rank_in_category: int = 0
    pct_of_category: float = 0.0
    capacity_note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _pretty(name: str) -> str:
    """Strip plan/option noise for display without mangling the fund name."""
    out = name
    for junk in (" - Direct Plan", " - Regular Plan", " - Direct", " - Regular",
                 " - Growth Option", " - Growth", " - IDCW", " Plan", " Option"):
        out = out.replace(junk, "")
    return " ".join(out.split()).strip(" -")


def build_league_tables(
    schemes: list[dict],
    aum_by_scheme_code: dict[int, float],
    top_n: int | None = None,
) -> dict[str, list[dict]]:
    """
    Args:
        schemes: scheme master rows (see sources/schemes.py).
        aum_by_scheme_code: scheme_code -> AAUM in crore (see sources/amfi_aum.py).
        top_n: truncate each category. None keeps everything.

    Returns:
        category -> ranked list of FundRow dicts.
    """
    folded: dict[tuple[str, str], FundRow] = {}

    for s in schemes:
        code = s.get("scheme_code")
        category = (s.get("scheme_category") or "").strip()
        amc = (s.get("fund_house") or "").strip()
        name = (s.get("scheme_name") or "").strip()
        if not category or not amc or code is None:
            continue
        aum = aum_by_scheme_code.get(int(code))
        if aum is None:
            continue

        # Recreate fund_key without importing Scheme, to keep this module
        # usable on plain dicts loaded from JSON.
        key_src = name.lower()
        for tok in ("direct plan", "regular plan", "direct", "regular", "growth",
                    "idcw", "payout", "reinvestment", "dividend", "bonus",
                    "option", "plan", "-"):
            key_src = key_src.replace(tok, " ")
        fund_key = " ".join(key_src.split())

        k = (amc, fund_key)
        row = folded.get(k)
        if row is None:
            row = FundRow(
                fund_key=fund_key,
                display_name=_pretty(name),
                amc=amc,
                category=category,
                aum_cr=0.0,
                capacity_note=CAPACITY_SENSITIVE.get(category, ""),
            )
            folded[k] = row
        row.aum_cr += aum
        row.plan_count += 1
        # Prefer the shortest display name across plans — usually the cleanest.
        pretty = _pretty(name)
        if len(pretty) < len(row.display_name):
            row.display_name = pretty

    by_cat: dict[str, list[FundRow]] = defaultdict(list)
    for row in folded.values():
        by_cat[row.category].append(row)

    out: dict[str, list[dict]] = {}
    for cat, rows in by_cat.items():
        rows.sort(key=lambda r: -r.aum_cr)
        total = sum(r.aum_cr for r in rows) or 1.0
        for i, r in enumerate(rows, 1):
            r.rank_in_category = i
            r.pct_of_category = round(r.aum_cr / total * 100, 2)
            r.aum_cr = round(r.aum_cr, 2)
        out[cat] = [r.to_dict() for r in (rows[:top_n] if top_n else rows)]
    return out


def category_totals(league: dict[str, list[dict]]) -> list[dict]:
    """Category-level AUM and concentration, for the overview screen."""
    rows = []
    for cat, funds in league.items():
        total = sum(f["aum_cr"] for f in funds)
        top5 = sum(f["aum_cr"] for f in funds[:5])
        rows.append({
            "category": cat,
            "fund_count": len(funds),
            "total_aum_cr": round(total, 2),
            "top5_share_pct": round(top5 / total * 100, 2) if total else 0.0,
            "largest_fund": funds[0]["display_name"] if funds else "",
            "largest_fund_aum_cr": funds[0]["aum_cr"] if funds else 0.0,
            "capacity_note": CAPACITY_SENSITIVE.get(cat, ""),
        })
    return sorted(rows, key=lambda r: -r["total_aum_cr"])
