"""The committed reference data is data, so test it like data."""

import csv
import re
from pathlib import Path

REF = Path(__file__).resolve().parents[1] / "data" / "reference"
UNIVERSE = REF / "universe.csv"
SHARES = REF / "shares_outstanding.csv"
ISIN_RE = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")


def rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_universe_has_both_indices_at_expected_size():
    counts = {}
    for x in rows(UNIVERSE):
        counts[x["index"]] = counts.get(x["index"], 0) + 1
    assert counts["midcap150"] == 150
    assert counts["smallcap250"] == 250
    assert len(rows(UNIVERSE)) == 400


def test_every_isin_is_wellformed():
    assert [x["isin"] for x in rows(UNIVERSE) if not ISIN_RE.match(x["isin"])] == []


def test_no_duplicate_isins_or_symbols():
    isins = [x["isin"] for x in rows(UNIVERSE)]
    syms = [x["symbol"] for x in rows(UNIVERSE)]
    assert len(isins) == len(set(isins))
    assert len(syms) == len(set(syms))


def test_names_and_industries_populated():
    for x in rows(UNIVERSE):
        assert x["name"].strip(), x["isin"]
        assert x["industry"].strip(), x["isin"]


def test_shares_file_covers_the_whole_universe():
    uni = {x["isin"] for x in rows(UNIVERSE)}
    sh = {x["isin"] for x in rows(SHARES)}
    assert uni <= sh


def test_seeded_promoter_rows_cite_a_filing():
    """Any promoter % in the repo must carry a verifiable source + date."""
    for r in rows(SHARES):
        if (r["promoter_pct"] or "").strip():
            assert ("nseindia.com" in r["source"] or "nseindia.in" in r["source"]), r["isin"]
            assert r["as_of"].strip(), r["isin"]
            assert 0.0 <= float(r["promoter_pct"]) <= 100.0, r["isin"]


def test_no_unverified_share_counts_shipped():
    """The repo ships identity rows only -- no share count it hasn't verified."""
    assert not any((r["shares_outstanding"] or "").strip() for r in rows(SHARES))
