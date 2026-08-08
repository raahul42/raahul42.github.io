"""
mfht - fund-house level mutual fund holdings tracker.

    python -m mfht schemes      # refresh scheme master from mfapi.in
    python -m mfht parse DIR    # parse downloaded portfolio workbooks
    python -m mfht build        # aggregate + emit site/data.json
    python -m mfht demo         # build with synthetic holdings, to see the UI

Run `python -m mfht build --help` for paths and flags.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from .aggregate import Holding, VotingCapital, compute, house_summary, watchlist
from .categories import build_league_tables, category_totals
from .site import write_bundle
from .sources.amfi_aum import load_amc_aum, load_scheme_aum
from .sources.shares import coverage as ref_coverage
from .sources.shares import load_reference

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
SITE = ROOT / "site"


def cmd_schemes(args) -> int:
    from .sources.schemes import build_master

    out = build_master(
        DATA / "cache" / "schemes.json",
        max_pages=args.max_pages,
        enrich_all=args.enrich,
    )
    rows = json.loads(out.read_text())
    named = sum(1 for r in rows if r.get("fund_house"))
    print(f"scheme master: {len(rows)} schemes, {named} with fund house/category")
    print(f"  -> {out}")
    if not args.enrich:
        print("  (run with --enrich to fill fund_house/scheme_category; slow)")
    return 0


def _load_holdings_dir(d: Path, categories: dict[str, str]) -> tuple[list, list]:
    """Parse every workbook under DIR/<AMC Name>/*.xlsx."""
    from .adapters.registry import adapter_for

    holdings, reports = [], []
    for amc_dir in sorted(p for p in d.iterdir() if p.is_dir()):
        amc = amc_dir.name
        cls = adapter_for(amc)
        ad = cls(amc=amc, as_of="", categories=categories)
        n0 = len(holdings)
        for book in sorted(list(amc_dir.glob("*.xlsx")) + list(amc_dir.glob("*.xls"))):
            try:
                holdings.extend(ad.parse(book))
            except Exception as exc:  # noqa: BLE001 - report, never abort a run
                print(f"  ! {amc}/{book.name}: {exc}", file=sys.stderr)
        rep = ad.report()
        rep["holdings"] = len(holdings) - n0
        reports.append(rep)
        print(f"  {amc}: {rep['holdings']} holdings "
              f"({rep['rows_skipped_no_isin']} non-equity rows skipped)")
    return holdings, reports


def cmd_parse(args) -> int:
    src = Path(args.dir)
    if not src.is_dir():
        print(f"not a directory: {src}", file=sys.stderr)
        return 2
    holdings, reports = _load_holdings_dir(src, {})
    out = DATA / "cache" / "holdings.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(
        [h.__dict__ for h in holdings] if holdings else [], separators=(",", ":")
    ))
    (DATA / "cache" / "adapter_reports.json").write_text(json.dumps(reports, indent=1))
    print(f"{len(holdings)} holdings -> {out}")
    return 0


def _demo_holdings() -> tuple[list[Holding], dict[str, VotingCapital]]:
    """
    Synthetic data so a fresh clone renders something. Clearly fake:
    companies are named DEMOCO-n. Never ships as real output - the bundle
    carries demo=true and the UI shows a banner.
    """
    rnd = random.Random(7)
    amcs = ["SBI Mutual Fund", "ICICI Prudential Mutual Fund", "HDFC Mutual Fund",
            "Nippon India Mutual Fund", "Kotak Mahindra Mutual Fund"]
    cats = ["Equity Scheme - Mid Cap Fund", "Equity Scheme - Small Cap Fund",
            "Equity Scheme - Flexi Cap Fund", "Equity Scheme - Large Cap Fund"]
    holdings, ref = [], {}
    for n in range(1, 41):
        isin = f"INDEMO{n:04d}9"
        shares = rnd.choice([5e7, 1.2e8, 3e8, 7.5e8])
        ref[isin] = VotingCapital(
            isin=isin, symbol=f"DEMO{n}", name=f"DEMOCO-{n} Ltd",
            shares_outstanding=shares,
            promoter_pct=rnd.choice([0, 25, 45, 55, 68]) or None,
            price=rnd.uniform(120, 3500), as_of="DEMO", source="synthetic",
        )
        for amc in rnd.sample(amcs, rnd.randint(1, len(amcs))):
            # Heavily skewed low so the demo resembles reality: most houses sit
            # well under the cap, a handful crowd it, one or two breach.
            target = rnd.random() ** 4 * 0.115
            total_qty = shares * target
            k = rnd.randint(1, 6)
            for s in range(k):
                holdings.append(Holding(
                    amc=amc, scheme=f"{amc.split()[0]} {rnd.choice(cats).split('- ')[-1]} {s+1}",
                    scheme_category=rnd.choice(cats), isin=isin,
                    company=f"DEMOCO-{n} Ltd", quantity=total_qty / k,
                    market_value_cr=total_qty / k * ref[isin].price / 1e7,
                    as_of="DEMO",
                ))
    return holdings, ref


def cmd_build(args) -> int:
    demo = args.demo
    if demo:
        holdings, reference = _demo_holdings()
        reports = [{"amc": "DEMO", "adapter": "synthetic", "rows_parsed": len(holdings),
                    "rows_skipped_no_isin": 0, "as_of": "DEMO"}]
        as_of = "DEMO DATA"
    else:
        hpath = DATA / "cache" / "holdings.json"
        if not hpath.exists():
            print("no holdings cache. run `python -m mfht parse DIR` first, "
                  "or `python -m mfht build --demo` to preview the UI.",
                  file=sys.stderr)
            return 2
        holdings = [Holding(**h) for h in json.loads(hpath.read_text())]
        reference = load_reference(Path(args.reference))
        rp = DATA / "cache" / "adapter_reports.json"
        reports = json.loads(rp.read_text()) if rp.exists() else []
        as_of = next((h.as_of for h in holdings if h.as_of), "unknown")

    positions = compute(holdings, reference)
    cov = ref_coverage(reference, {h.isin for h in holdings})

    amc_aum = load_amc_aum(Path(args.amc_aum)) if Path(args.amc_aum).exists() else {}
    league, cats = {}, []
    spath, apath = DATA / "cache" / "schemes.json", Path(args.scheme_aum)
    if spath.exists() and apath.exists():
        league = build_league_tables(
            json.loads(spath.read_text()), load_scheme_aum(apath), top_n=args.top_n
        )
        cats = category_totals(league)

    out = write_bundle(
        SITE, positions, house_summary(positions), league, cats,
        amc_aum, cov, reports, as_of, demo=demo,
    )
    wl = watchlist(positions, floor=args.floor)
    print(f"{len(positions)} house positions | {len(wl)} on watchlist (>={args.floor}%) "
          f"| reference coverage {cov['coverage_pct']}%")
    for p in wl[:15]:
        print(f"  {p.status:9s} {p.pct_voting_capital:6.2f}%  {p.amc} -> {p.company} "
              f"({p.scheme_count} schemes)")
    print(f"  -> {out}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mfht", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("schemes", help="refresh scheme master from mfapi.in")
    s.add_argument("--enrich", action="store_true", help="fetch house/category per scheme (slow)")
    s.add_argument("--max-pages", type=int, default=None)
    s.set_defaults(func=cmd_schemes)

    p = sub.add_parser("parse", help="parse portfolio workbooks under DIR/<AMC>/")
    p.add_argument("dir")
    p.set_defaults(func=cmd_parse)

    b = sub.add_parser("build", help="aggregate and emit site/data.json")
    b.add_argument("--demo", action="store_true", help="use synthetic holdings")
    b.add_argument("--reference", default=str(DATA / "reference" / "shares_outstanding.csv"))
    b.add_argument("--amc-aum", default=str(DATA / "seed" / "amc_aum.csv"))
    b.add_argument("--scheme-aum", default=str(DATA / "seed" / "scheme_aum.csv"))
    b.add_argument("--floor", type=float, default=7.0)
    b.add_argument("--top-n", type=int, default=25)
    b.set_defaults(func=cmd_build)

    d = sub.add_parser("demo", help="shorthand for `build --demo`")
    d.set_defaults(func=lambda a: cmd_build(argparse.Namespace(
        demo=True, reference="", amc_aum=str(DATA / "seed" / "amc_aum.csv"),
        scheme_aum=str(DATA / "seed" / "scheme_aum.csv"), floor=7.0, top_n=25)))

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
