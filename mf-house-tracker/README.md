# MF House Tracker

Fund-house level holdings for Indian mutual funds, and how close each AMC is
to the SEBI 10% voting-capital cap.

Every free tool shows you holdings **per scheme**. The regulation that actually
constrains a fund house applies **across all its schemes combined** — and
nobody publishes that. This fills the gap.

```
SEBI (Mutual Funds) Regulations, Seventh Schedule:
  A mutual fund, under all its schemes, shall not own more than 10% of
  any company's paid-up capital carrying voting rights.
```

Twelve schemes each holding 1% of a company puts the AMC at 12%. No single
scheme looks remotely close to a limit. The house is over the wall.

MIT licensed. No accounts, no API keys, no server — the output is a static
site you can host on GitHub Pages for free.

---

## What it answers

| Question | Where |
|---|---|
| Which AMC/company pairs are near or past 10% of voting capital? | **10% Watchlist** |
| How much room in ₹ crore does a house have left in a given stock? | Watchlist → *Headroom* |
| Which fund houses are largest, and which are most constrained? | **Fund Houses** |
| What are the biggest funds in a category by AUM? | **Categories & Top Funds** |
| How much of this can I actually trust? | **Data Quality** |

The 10% cap is measured against paid-up capital because that is what the
regulation says. The UI also shows **% of free float**, which is not a
regulation but is the number that decides whether a house can exit. With a 55%
promoter stake, 10% of paid-up capital is ~22% of tradeable shares — legally
fine, practically unsellable.

## Status bands

`BREACH` ≥10% is regulatory. The rest are ours, and exist because a fund
selector cares about the practical wall, not just the legal one:

| Band | Threshold | Meaning |
|---|---|---|
| `BREACH` | ≥ 10% | at or over the legal cap |
| `CRITICAL` | ≥ 9% | effectively frozen; cannot meaningfully add |
| `WARNING` | ≥ 8% | remaining room is weeks of inflow |
| `WATCH` | ≥ 7% | worth monitoring |
| `OK` | < 7% | unconstrained |
| `UNKNOWN` | — | no capital denominator; **shown, never dropped** |

## Quick start

```bash
git clone https://github.com/YOUR_USER/mf-house-tracker
cd mf-house-tracker
pip install -e ".[dev]"

python -m mfht build --demo      # synthetic data, to see the UI
python -m http.server -d site    # open http://localhost:8000
```

`--demo` invents companies called `DEMOCO-n` and stamps `demo: true` in the
bundle so the UI shows a warning banner. Nothing fake can be mistaken for real
output.

### With real data

> **NSE blocks scripted access to its live API from ordinary IPs.** Install
> `nsepython`, which performs the browser-like session handshake and gets
> through where a plain script gets 100% failures:
>
>     pip install nsepython
>
> The fetchers below use it automatically when present, and fall back to
> raw urllib otherwise. Expect rate-limiting regardless: run in batches.

```bash
python -m mfht schemes --enrich     # scheme master from mfapi.in (slow, cached)

# download monthly portfolio workbooks into data/downloads/<AMC Name>/*.xlsx
python -m mfht parse data/downloads
python -m mfht build
```

## Architecture

```
mfapi.in ────────────► scheme master (AMC + SEBI category)   [reliable, free]
AMFI AAUM CSV ───────► AUM per AMC and per scheme            [manual refresh]
AMC monthly XLSX ────► holdings per scheme       [adapters, fragile by nature]
shares_outstanding ──► the 10% denominator           [community-maintained]
                              │
                      aggregate.py  roll up to (AMC, ISIN)
                              │
                      site/data.json ──► static site
```

- `src/mfht/aggregate.py` — the roll-up and cap arithmetic. The core.
- `src/mfht/adapters/` — portfolio workbook parsing. Where breakage lives.
- `src/mfht/categories.py` — category league tables, with plan folding.
- `src/mfht/sources/` — scheme master, AUM, share-capital reference.
- `site/` — self-contained HTML/JS, reads `data.json`. No build step.

### Why adapters instead of one parser

SEBI mandates monthly portfolio disclosure and prescribes the *columns*. It
does not prescribe the *layout*. Real files give you title blocks of 2–12 junk
rows, one-sheet-per-scheme or all-schemes-stacked, `Quantity` vs `Qty` vs
`No. of Shares`, market value in rupees or lakhs or crores (sometimes
unlabelled), and sub-total rows mixed in with holdings.

So `adapters/base.py` sniffs the header, maps columns fuzzily, and rejects
anything failing an ISIN check. When an AMC's workbook defeats it, subclass and
register in `adapters/registry.py`.

### Plan folding

AMFI reports AUM per *plan*. A fund with Direct-Growth, Direct-IDCW,
Regular-Growth and Regular-IDCW appears four times. Ranking on plan-level AUM
is meaningless, so `categories.py` folds variants into one logical fund before
ranking. `plan_count` shows how many were merged.

## Known limits — please read before quoting anything

1. **Everything is 30–45 days stale by construction.** Monthly disclosures are
   due by the 10th of the following month. This tracker cannot be real-time and
   does not pretend to be.
2. **`shares_outstanding.csv` ships empty.** This repo does not bundle
   unverified numbers. Until you populate it, every position reads `UNKNOWN`.
   This is the honest failure mode, and the biggest open task.
3. **Voting capital is not the same as total shares.** DVR and non-voting
   classes must be excluded from the denominator. Getting this wrong understates
   ownership.
4. **Quantities are summed at face value.** No netting of derivative exposure
   or stock lending.
5. **"Mutual fund" ≈ AMC.** Usually a clean mapping; group structures can
   complicate it.
6. **AMFI's site is a JS app**, so scheme-level AUM has no working auto-fetcher.
   `sources/amfi_aum.py` reads a CSV instead of pretending to scrape.

## Prior art, and what is genuinely new here

Worth knowing before you build on this: **[RightAdvise](https://rightadvise.com)**
already publishes per-AMC pages that sum each stock's *value* across every
scheme in a fund house. If you only want "how much does HDFC MF hold of ICICI
Bank in rupees", use that — it is free and already done.

What no public source does is divide by shares outstanding. Without that
denominator you cannot tell who is near the wall. **That missing denominator is
the entire reason this project exists.** Which means the highest-value
contribution is not code.

## Contributing

In descending order of usefulness:

1. **Add rows to `data/reference/shares_outstanding.csv`.** Voting shares
   outstanding, promoter %, and a filing URL in `source`. Filings preferred
   over derived `market_cap / price`, which silently includes non-voting
   classes. See `data/reference/README.md`.
2. **Write an adapter** for an AMC whose workbook the heuristic parser mangles.
   Add a subclass in `adapters/`, register it, include a trimmed fixture.
3. **A working AMFI scheme-AUM fetcher.** Currently a manual CSV step.
4. **Cross-checks.** Compare our roll-up against RightAdvise's value column and
   flag divergences — cheap, high-signal QA.

```bash
pytest -q    # tests/ covers the roll-up maths, bands, plan folding, parsing
```

Tests deliberately encode the cases that matter: 12 schemes at 1% must produce
a `BREACH`; free float must exceed paid-up % when promoters hold most of the
company; missing reference data must surface as `UNKNOWN` rather than zero.

## Disclaimer

Informational only. Not investment advice, not a compliance tool, not SEBI
registered. Figures are as-disclosed on the dates shown and go stale. Verify
against scheme documents and exchange filings before acting on anything here.
