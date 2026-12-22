"""
mfht - fund-house level mutual fund holdings tracker.

    python -m mfht universe      # refresh NSE index constituent lists
    python -m mfht reference     # shares outstanding from NSE (slow, polite)
    python -m mfht promoters     # promoter % from NSE filings (unlocks free float)
    python -m mfht schemes       # scheme master from mfapi.in
    python -m mfht download      # fetch/file monthly portfolio workbooks
    python -m mfht doctor        # parse-check downloaded workbooks
    python -m mfht parse DIR     # parse downloaded portfolio workbooks
    python -m mfht build         # aggregate + emit site data.json
    python -m mfht demo          # build with synthetic holdings, to see the UI

Run `python -m mfht build --help` for paths and flags.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from .aggregate import (Holding, VotingCapital, compute, house_summary,
                        merge_universe, watchlist)
from .categories import build_league_tables, category_totals
from .site import write_bundle
from .sources.amfi_aum import load_amc_aum, load_scheme_aum
from .sources.shares import coverage as ref_coverage
from .sources.shares import load_reference
from .sources.universe import load_universe

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
# Page + data live at the repo-subdir root so /mf-house-tracker/ resolves;
# fall back to site/ for a standalone checkout.
SITE = ROOT if (ROOT / "index.html").exists() else ROOT / "site"


def cmd_schemes(args) -> int:
    from .sources.schemes import build_master
    out = build_master(DATA / "cache" / "schemes.json",
                       max_pages=args.max_pages, enrich_all=args.enrich)
    rows = json.loads(out.read_text())
    named = sum(1 for r in rows if r.get("fund_house"))
    print(f"scheme master: {len(rows)} schemes, {named} with fund house/category")
    print(f"  -> {out}")
    if not args.enrich:
        print("  (run with --enrich to fill fund_house/scheme_category; slow)")
    return 0


def cmd_universe(args) -> int:
    from .sources.universe import build_universe
    indices = [i.strip() for i in args.indices.split(",") if i.strip()]
    out = build_universe(DATA / "reference" / "universe.csv", indices)
    uni = load_universe(out)
    counts: dict[str, int] = {}
    for u in uni.values():
        counts[u.index] = counts.get(u.index, 0) + 1
    print(f"universe: {len(uni)} companies {counts}")
    print(f"  -> {out}")
    return 0


def cmd_reference(args) -> int:
    from .sources.nse import enrich_reference
    print("fetching shares outstanding from NSE. deliberately slow "
          f"({args.delay}s between calls) - do not parallelise.")
    stats = enrich_reference(
        DATA / "reference" / "universe.csv", DATA / "reference" / "shares_outstanding.csv",
        delay=args.delay, limit=args.limit, only_missing=not args.refetch,
        symbols=_symbol_list(args.symbols))
    print(f"fetched={stats['fetched']} failed={stats['failed']} "
          f"skipped={stats['skipped']} rows={stats['total_rows']}")
    return 0


def _symbol_list(raw: str | None) -> list[str] | None:
    """Comma-separated list, or @path/to/file (one symbol per line, # comments)."""
    if not raw:
        return None
    if raw.startswith("@"):
        path = Path(raw[1:])
        if not path.exists():
            raise SystemExit(f"symbol file not found: {path}")
        out = []
        for line in path.read_text().splitlines():
            sym = line.split("#", 1)[0].strip()
            if sym:
                out.append(sym)
        return out
    return [x.strip() for x in raw.split(",") if x.strip()]


def cmd_promoters(args) -> int:
    from .sources.promoters import enrich_promoters
    stats = enrich_promoters(
        DATA / "reference" / "universe.csv", DATA / "reference" / "shares_outstanding.csv",
        delay=args.delay, limit=args.limit, only_missing=not args.refetch,
        symbols=_symbol_list(args.symbols))
    print(f"promoter %: stored={stats['stored']} failed={stats['failed']} "
          f"unreconciled={stats['unreconciled']} of {stats['attempted']} attempted")
    if stats["unreconciled"]:
        print("  unreconciled rows left blank on purpose - see the notes column.")
    return 0


def cmd_download(args) -> int:
    from .sources.downloads import PORTFOLIO_PAGES, manual_instructions, sort_inbox
    if args.manual or not args.inbox:
        print(manual_instructions())
        if not args.inbox:
            print("\nNothing sorted - pass --inbox <folder> once files are saved.")
        return 0
    inbox = Path(args.inbox).expanduser()
    only = {x.strip() for x in args.only.split(",")} if args.only else None
    res = sort_inbox(inbox, DATA / "downloads", move=args.move, only=only)
    print(f"scanned {res['scanned']} spreadsheet(s) in {inbox}")
    for amc in res["by_amc"]:
        n = sum(1 for a, _ in res["placed"] if a == amc)
        print(f"  {'moved ' if args.move else 'copied'} {n:2d} -> {amc}")
    for ident in res["unknown"]:
        print(f"  ? {ident.path.name}: {ident.evidence}", file=sys.stderr)
    missing = [a for a in PORTFOLIO_PAGES if a not in set(res["by_amc"])]
    if missing:
        print(f"\nstill missing {len(missing)} of the top 10:")
        for a in missing:
            print(f"  - {a}")
    print("\nnext: python -m mfht doctor")
    return 0


def cmd_doctor(args) -> int:
    from .sources.downloads import doctor
    d = Path(args.dir).expanduser() if args.dir else DATA / "downloads"
    if not d.exists():
        print(f"no downloads at {d}. run `python -m mfht download --manual` first.",
              file=sys.stderr)
        return 2
    reports = doctor(d)
    if not reports:
        print("no workbooks found.", file=sys.stderr)
        return 2
    ok = [r for r in reports if r.ok]
    bad = [r for r in reports if not r.ok]
    total = sum(r.holdings for r in reports)
    for r in sorted(reports, key=lambda r: (not r.ok, r.amc)):
        mark = "ok  " if r.ok else "FAIL"
        detail = (f"{r.holdings:6d} holdings, {r.sheets} sheets, "
                  f"{r.skipped_no_isin} non-equity rows skipped" if r.ok else r.error)
        print(f"  {mark} {r.amc:38s} {r.path.name[:34]:34s} {detail}")
    print(f"\n{len(ok)} workbook(s) parsed, {len(bad)} failed, {total} holdings total")
    if bad:
        print("\nA failure usually means the layout defeats the heuristic parser.")
        print("Write an adapter subclass in src/mfht/adapters/ and register it.")
    return 0 if ok else 1


def _load_holdings_dir(d: Path, categories: dict[str, str]) -> tuple[list, list]:
    from .adapters.registry import adapter_for
    holdings, reports = [], []
    for amc_dir in sorted(p for p in d.iterdir() if p.is_dir()):
        amc = amc_dir.name
        ad = adapter_for(amc)(amc=amc, as_of="", categories=categories)
        n0 = len(holdings)
        books = sorted(
            p for p in amc_dir.iterdir()
            if p.is_file() and p.suffix.lower() in (".xlsx", ".xls", ".xlsm")
            and not p.name.startswith("~$")
        )
        for book in books:
            try:
                holdings.extend(ad.parse(book))
            except Exception as exc:  # noqa: BLE001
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
    out.write_text(json.dumps([h.__dict__ for h in holdings] if holdings else [],
                              separators=(",", ":")))
    (DATA / "cache" / "adapter_reports.json").write_text(json.dumps(reports, indent=1))
    print(f"{len(holdings)} holdings -> {out}")
    return 0


def _demo_holdings() -> tuple[list[Holding], dict[str, VotingCapital]]:
    """Synthetic data so a fresh clone renders something. Clearly fake: companies
    are DEMOCO-n. Never ships as real output - the bundle carries demo=true."""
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
            shares_outstanding=shares, promoter_pct=rnd.choice([0, 25, 45, 55, 68]) or None,
            price=rnd.uniform(120, 3500), as_of="DEMO", source="synthetic",
            index="midcap150" if n % 2 else "smallcap250", industry="Demo Industry")
        for amc in rnd.sample(amcs, rnd.randint(1, len(amcs))):
            target = rnd.random() ** 4 * 0.115
            total_qty = shares * target
            k = rnd.randint(1, 6)
            for s in range(k):
                holdings.append(Holding(
                    amc=amc, scheme=f"{amc.split()[0]} {rnd.choice(cats).split('- ')[-1]} {s+1}",
                    scheme_category=rnd.choice(cats), isin=isin, company=f"DEMOCO-{n} Ltd",
                    quantity=total_qty / k, market_value_cr=total_qty / k * ref[isin].price / 1e7,
                    as_of="DEMO"))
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
                  "or `python -m mfht build --demo` to preview the UI.", file=sys.stderr)
            return 2
        holdings = [Holding(**h) for h in json.loads(hpath.read_text())]
        reference = load_reference(Path(args.reference))
        reference = merge_universe(reference, load_universe(Path(args.universe)))
        rp = DATA / "cache" / "adapter_reports.json"
        reports = json.loads(rp.read_text()) if rp.exists() else []
        dates = [h.as_of for h in holdings if h.as_of]
        as_of = max(dates) if dates else "unknown"

    positions = compute(holdings, reference)
    cov = ref_coverage(reference, {h.isin for h in holdings})
    amc_aum = load_amc_aum(Path(args.amc_aum)) if Path(args.amc_aum).exists() else {}
    league, cats = {}, []
    spath, apath = DATA / "cache" / "schemes.json", Path(args.scheme_aum)
    if spath.exists() and apath.exists():
        league = build_league_tables(json.loads(spath.read_text()),
                                     load_scheme_aum(apath), top_n=args.top_n)
        cats = category_totals(league)

    out = write_bundle(SITE, positions, house_summary(positions), league, cats,
                       amc_aum, cov, reports, as_of, demo=demo)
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

    u = sub.add_parser("universe", help="refresh NSE index constituent lists")
    u.add_argument("--indices", default="midcap150,smallcap250")
    u.set_defaults(func=cmd_universe)

    r = sub.add_parser("reference", help="fetch shares outstanding from NSE (slow, polite)")
    r.add_argument("--delay", type=float, default=1.5)
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--refetch", action="store_true", help="also refresh rows that already have data")
    r.add_argument("--symbols", default=None, help="comma list, or @file")
    r.set_defaults(func=cmd_reference)

    pr = sub.add_parser("promoters", help="fetch promoter % from NSE filings (unlocks free float)")
    pr.add_argument("--delay", type=float, default=1.2)
    pr.add_argument("--limit", type=int, default=None)
    pr.add_argument("--refetch", action="store_true")
    pr.add_argument("--symbols", default=None,
                    help="comma list, or @file (see data/reference/priority_symbols.txt)")
    pr.set_defaults(func=cmd_promoters)

    dl = sub.add_parser("download", help="fetch or file monthly portfolio workbooks")
    dl.add_argument("--inbox", default=None, help="folder of downloaded workbooks to sort")
    dl.add_argument("--move", action="store_true", help="move instead of copy")
    dl.add_argument("--manual", action="store_true", help="print per-AMC download instructions")
    dl.add_argument("--only", default=None, help="comma-separated AMC names to accept")
    dl.set_defaults(func=cmd_download)

    dr = sub.add_parser("doctor", help="parse-check downloaded workbooks before a build")
    dr.add_argument("--dir", default=None)
    dr.set_defaults(func=cmd_doctor)

    p = sub.add_parser("parse", help="parse portfolio workbooks under DIR/<AMC>/")
    p.add_argument("dir")
    p.set_defaults(func=cmd_parse)

    b = sub.add_parser("build", help="aggregate and emit data.json")
    b.add_argument("--demo", action="store_true", help="use synthetic holdings")
    b.add_argument("--reference", default=str(DATA / "reference" / "shares_outstanding.csv"))
    b.add_argument("--universe", default=str(DATA / "reference" / "universe.csv"))
    b.add_argument("--amc-aum", default=str(DATA / "seed" / "amc_aum.csv"))
    b.add_argument("--scheme-aum", default=str(DATA / "seed" / "scheme_aum.csv"))
    b.add_argument("--floor", type=float, default=7.0)
    b.add_argument("--top-n", type=int, default=25)
    b.set_defaults(func=cmd_build)

    d = sub.add_parser("demo", help="shorthand for `build --demo`")
    d.set_defaults(func=lambda a: cmd_build(argparse.Namespace(
        demo=True, reference="", universe="",
        amc_aum=str(DATA / "seed" / "amc_aum.csv"),
        scheme_aum=str(DATA / "seed" / "scheme_aum.csv"), floor=7.0, top_n=25)))

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
