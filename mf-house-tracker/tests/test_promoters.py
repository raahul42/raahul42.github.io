"""Promoter-% parsing and the reconciliation guard.

Storing a wrong free-float denominator is worse than storing none, so the guard
that refuses figures which don't sum to 100 is the important bit.
"""

import pytest

from mfht.aggregate import VotingCapital
from mfht.sources.promoters import TOLERANCE, Shareholding, _num, parse_nse_date


class TestDateParsing:
    @pytest.mark.parametrize("raw,iso", [
        ("30-JUN-2026", "2026-06-30"),
        ("31-MAR-2026", "2026-03-31"),
        ("09-AUG-2022", "2022-08-09"),
    ])
    def test_valid(self, raw, iso):
        assert parse_nse_date(raw) == iso

    @pytest.mark.parametrize("raw", ["", None, "2026-06-30", "30/06/2026"])
    def test_invalid_returns_empty(self, raw):
        assert parse_nse_date(raw) == ""

    def test_iso_dates_sort_chronologically(self):
        got = sorted(parse_nse_date(d) for d in
                     ["31-MAR-2026", "30-JUN-2026", "31-DEC-2025"])
        assert got == ["2025-12-31", "2026-03-31", "2026-06-30"]


class TestNumberCoercion:
    @pytest.mark.parametrize("raw,val", [("22.74", 22.74), ("0", 0.0), ("1,234.5", 1234.5)])
    def test_valid(self, raw, val):
        assert _num(raw) == pytest.approx(val)

    @pytest.mark.parametrize("raw", ["", None, "-", "N.A."])
    def test_invalid_returns_none(self, raw):
        assert _num(raw) is None


def sh(promoter, public):
    return Shareholding(symbol="T", promoter_pct=promoter, public_pct=public,
                        employee_trust_pct=0.0, quarter_end="2026-06-30",
                        filing_url="https://x/f.xml")


class TestReconciliation:
    def test_zero_promoter_reconciles(self):
        assert sh(0.0, 100.0).reconciles          # Federal Bank's real shape

    def test_typical_split_reconciles(self):
        assert sh(22.74, 77.26).reconciles         # AU Small Finance Bank

    def test_gross_mismatch_rejected(self):
        assert not sh(22.74, 60.0).reconciles
        assert not sh(0.0, 0.0).reconciles

    def test_tolerance_boundary(self):
        assert sh(50.0, 50.0 + TOLERANCE).reconciles
        assert not sh(50.0, 50.0 + TOLERANCE + 0.01).reconciles


class TestFreeFloatConsequence:
    def test_high_promoter_makes_ten_percent_a_large_float_share(self):
        v = VotingCapital(isin="X", symbol="X", name="X",
                          shares_outstanding=1_000_000, promoter_pct=55.0)
        assert v.free_float_shares == pytest.approx(450_000)
        assert 100_000 / v.free_float_shares == pytest.approx(0.2222, abs=1e-4)

    def test_zero_promoter_means_float_equals_capital(self):
        v = VotingCapital(isin="X", symbol="X", name="X",
                          shares_outstanding=1_000_000, promoter_pct=0.0)
        assert v.free_float_shares == 1_000_000


def test_fetch_shareholding_handles_non_dict_records(monkeypatch):
    from mfht.sources import promoters

    monkeypatch.setattr(promoters, "_fetch_records", lambda sym, timeout: ["bad", None])
    assert promoters.fetch_shareholding("TEST") is None


def test_fetch_one_handles_non_dict_payload(monkeypatch):
    from mfht.sources import nse

    monkeypatch.setattr(nse, "_nsepython_quote", lambda sym: "rate limited")
    assert nse.fetch_one(None, "TEST") is None
