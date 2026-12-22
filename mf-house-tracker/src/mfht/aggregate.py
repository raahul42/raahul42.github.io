"""
Fund-house-level aggregation and 10% cap proximity.

The regulation this module exists to measure
--------------------------------------------
SEBI (Mutual Funds) Regulations, Seventh Schedule:

    A mutual fund, *under all its schemes*, shall not own more than 10% of
    any company's paid-up capital carrying voting rights.

Two things everyone gets wrong:
  1. The limit is at the *fund house* level, not the scheme level. Twelve
     schemes each holding 1% puts the AMC over the wall.
  2. The denominator is *paid-up capital carrying voting rights* -- DVR /
     non-voting classes are excluded. See ``VotingCapital``.

We also compute proximity against *free float*, which is not a regulation but
determines whether a fund can actually exit. With a 55% promoter stake, 10% of
paid-up capital is 22% of tradeable shares.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, asdict
from typing import Iterable

CAP = 0.10

# Bands are ours, not SEBI's. An AMC at 9% has broken no rule but has
# effectively lost the ability to add -- which is what a selector cares about.
BANDS = [
    (0.100, "BREACH"),
    (0.090, "CRITICAL"),
    (0.080, "WARNING"),
    (0.070, "WATCH"),
]
DEFAULT_STATUS = "OK"


def band(pct_of_voting_capital: float) -> str:
    for threshold, label in BANDS:
        if pct_of_voting_capital >= threshold:
            return label
    return DEFAULT_STATUS


@dataclass(frozen=True)
class Holding:
    """One scheme's position in one security, from a monthly disclosure."""
    amc: str
    scheme: str
    scheme_category: str
    isin: str
    company: str
    quantity: float
    market_value_cr: float
    pct_to_nav: float | None = None
    as_of: str = ""


@dataclass(frozen=True)
class VotingCapital:
    """Reference data for one company.

    ``shares_outstanding`` must be *voting* shares only. If a company has a DVR
    or non-voting class, exclude it here and note it. This is the weakest link
    in the pipeline -- see README.
    """
    isin: str
    symbol: str
    name: str
    shares_outstanding: float
    promoter_pct: float | None = None
    price: float | None = None
    as_of: str = ""
    source: str = ""
    notes: str = ""
    #: NSE index membership, e.g. "midcap150" / "smallcap250".
    index: str = ""
    industry: str = ""

    @property
    def free_float_shares(self) -> float | None:
        if self.promoter_pct is None:
            return None
        return self.shares_outstanding * (1.0 - self.promoter_pct / 100.0)


@dataclass
class HousePosition:
    """An AMC's total position in one company, summed across every scheme."""
    amc: str
    isin: str
    company: str
    symbol: str = ""
    index: str = ""
    industry: str = ""
    quantity: float = 0.0
    market_value_cr: float = 0.0
    scheme_count: int = 0
    schemes: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)

    pct_voting_capital: float | None = None
    pct_free_float: float | None = None
    headroom_shares: float | None = None
    headroom_cr: float | None = None
    status: str = "UNKNOWN"
    as_of: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def roll_up(holdings: Iterable[Holding]) -> dict[tuple[str, str], HousePosition]:
    """Sum holdings to (AMC, ISIN). The step no public tracker does.

    Keyed on ISIN, never company name -- AMCs spell the same company five
    different ways across schemes.
    """
    out: dict[tuple[str, str], HousePosition] = {}
    for h in holdings:
        if not h.isin:
            continue
        key = (h.amc, h.isin)
        pos = out.get(key)
        if pos is None:
            pos = HousePosition(amc=h.amc, isin=h.isin, company=h.company, as_of=h.as_of)
            out[key] = pos
        pos.quantity += h.quantity or 0.0
        pos.market_value_cr += h.market_value_cr or 0.0
        if h.scheme not in pos.schemes:
            pos.schemes.append(h.scheme)
            pos.scheme_count = len(pos.schemes)
        if h.scheme_category and h.scheme_category not in pos.categories:
            pos.categories.append(h.scheme_category)
    return out


def compute(holdings: Iterable[Holding],
            reference: dict[str, VotingCapital]) -> list[HousePosition]:
    """Roll holdings up to fund-house level and measure distance to the 10% cap.

    Positions whose ISIN is absent from ``reference`` are returned with status
    "UNKNOWN" -- a missing denominator is a data gap the user must see, not a
    clean result.
    """
    positions = roll_up(holdings)
    for pos in positions.values():
        ref = reference.get(pos.isin)
        if ref is None:
            continue

        # Identity first: a row can carry name/symbol/index without a share
        # count, and an UNKNOWN position should still read as
        # "HDFC MF / Federal Bank / midcap150", not a bare ISIN.
        pos.symbol = ref.symbol
        pos.index = ref.index
        pos.industry = ref.industry
        if ref.name:
            pos.company = ref.name

        if not ref.shares_outstanding:
            continue  # no denominator -> stays UNKNOWN, by design

        frac = pos.quantity / ref.shares_outstanding
        pos.pct_voting_capital = round(frac * 100, 4)
        pos.status = band(frac)

        ff = ref.free_float_shares
        if ff:
            pos.pct_free_float = round(pos.quantity / ff * 100, 4)

        headroom = CAP * ref.shares_outstanding - pos.quantity
        pos.headroom_shares = round(headroom, 2)
        if ref.price:
            pos.headroom_cr = round(headroom * ref.price / 1e7, 2)

    return sorted(
        positions.values(),
        key=lambda p: (p.pct_voting_capital is None, -(p.pct_voting_capital or 0)),
    )


def merge_universe(reference: dict[str, VotingCapital], universe: dict) -> dict[str, VotingCapital]:
    """Fold NSE index membership and industry into the capital reference.

    Also creates identity-only entries for universe names we have no share count
    for -- they surface as UNKNOWN but carry a real name, symbol and index label.
    """
    out = dict(reference)
    for isin, u in universe.items():
        ref = out.get(isin)
        if ref is None:
            out[isin] = VotingCapital(
                isin=isin, symbol=u.symbol, name=u.name, shares_outstanding=0.0,
                index=u.index, industry=u.industry)
        else:
            out[isin] = VotingCapital(
                isin=ref.isin, symbol=ref.symbol or u.symbol, name=ref.name or u.name,
                shares_outstanding=ref.shares_outstanding, promoter_pct=ref.promoter_pct,
                price=ref.price, as_of=ref.as_of, source=ref.source, notes=ref.notes,
                index=u.index, industry=u.industry)
    return out


def watchlist(positions: Iterable[HousePosition], floor: float = 7.0) -> list[HousePosition]:
    return [p for p in positions
            if p.pct_voting_capital is not None and p.pct_voting_capital >= floor]


def house_summary(positions: Iterable[HousePosition]) -> list[dict]:
    agg: dict[str, dict] = defaultdict(
        lambda: {"amc": "", "positions": 0, "BREACH": 0, "CRITICAL": 0,
                 "WARNING": 0, "WATCH": 0, "OK": 0, "UNKNOWN": 0,
                 "max_pct": None, "max_company": ""})
    for p in positions:
        row = agg[p.amc]
        row["amc"] = p.amc
        row["positions"] += 1
        row[p.status] = row.get(p.status, 0) + 1
        if p.pct_voting_capital is not None and (
            row["max_pct"] is None or p.pct_voting_capital > row["max_pct"]
        ):
            row["max_pct"] = p.pct_voting_capital
            row["max_company"] = p.company
    return sorted(
        agg.values(),
        key=lambda r: (r["max_pct"] is None, -(r["max_pct"] or 0.0)),
    )
