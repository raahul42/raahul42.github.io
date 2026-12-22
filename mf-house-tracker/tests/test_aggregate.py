"""The maths that matters: roll-up across schemes, and cap proximity."""

import pytest

from mfht.aggregate import (CAP, Holding, VotingCapital, band, compute,
                            house_summary, roll_up, watchlist)


def h(amc, scheme, isin, qty, mv=1.0, cat="Equity Scheme - Mid Cap Fund"):
    return Holding(amc=amc, scheme=scheme, scheme_category=cat, isin=isin,
                   company="Testco Ltd", quantity=qty, market_value_cr=mv)


def ref(isin, shares, promoter=None, price=None):
    return {isin: VotingCapital(isin=isin, symbol="TEST", name="Testco Ltd",
                                shares_outstanding=shares,
                                promoter_pct=promoter, price=price)}


class TestRollUp:
    def test_sums_across_schemes_of_same_house(self):
        pos = roll_up([h("A", "A Mid", "INE000000019", 100),
                       h("A", "A Flexi", "INE000000019", 250)])
        assert len(pos) == 1
        p = pos[("A", "INE000000019")]
        assert p.quantity == 350
        assert p.scheme_count == 2

    def test_does_not_mix_fund_houses(self):
        pos = roll_up([h("A", "A Mid", "INE000000019", 100),
                       h("B", "B Mid", "INE000000019", 100)])
        assert len(pos) == 2

    def test_drops_rows_without_isin(self):
        assert roll_up([h("A", "A Mid", "", 100)]) == {}

    def test_twelve_one_percent_schemes_breach(self):
        """The whole point of the tracker: no scheme is near 10%, the house is over."""
        shares = 1_000_000_000
        one_pct = shares * 0.01
        holdings = [h("A", f"A Fund {i}", "INE000000019", one_pct) for i in range(12)]
        out = compute(holdings, ref("INE000000019", shares))
        assert out[0].pct_voting_capital == pytest.approx(12.0)
        assert out[0].status == "BREACH"


class TestBands:
    @pytest.mark.parametrize("frac,expected", [
        (0.1200, "BREACH"), (0.1000, "BREACH"), (0.0999, "CRITICAL"),
        (0.0900, "CRITICAL"), (0.0850, "WARNING"), (0.0800, "WARNING"),
        (0.0750, "WATCH"), (0.0700, "WATCH"), (0.0699, "OK"), (0.0, "OK"),
    ])
    def test_boundaries(self, frac, expected):
        assert band(frac) == expected

    def test_cap_is_ten_percent(self):
        assert CAP == 0.10


class TestFreeFloat:
    def test_free_float_exceeds_paid_up_when_promoter_holds_most(self):
        shares = 1_000_000_000
        out = compute([h("A", "A Mid", "INE000000019", shares * 0.10)],
                      ref("INE000000019", shares, promoter=55))
        assert out[0].pct_voting_capital == pytest.approx(10.0)
        # 10% of paid-up is ~22% of the tradeable shares
        assert out[0].pct_free_float == pytest.approx(22.222, abs=0.01)

    def test_free_float_none_without_promoter_data(self):
        out = compute([h("A", "A Mid", "INE000000019", 1000)],
                      ref("INE000000019", 1_000_000))
        assert out[0].pct_free_float is None


class TestHeadroom:
    def test_headroom_shares_and_value(self):
        shares = 1_000_000
        out = compute([h("A", "A Mid", "INE000000019", 60_000)],
                      ref("INE000000019", shares, price=1000))
        assert out[0].headroom_shares == pytest.approx(40_000)
        assert out[0].headroom_cr == pytest.approx(40_000 * 1000 / 1e7)

    def test_headroom_negative_when_over_cap(self):
        out = compute([h("A", "A Mid", "INE000000019", 150_000)],
                      ref("INE000000019", 1_000_000, price=1000))
        assert out[0].headroom_shares < 0


class TestMissingReference:
    def test_unknown_is_surfaced_not_dropped(self):
        out = compute([h("A", "A Mid", "INE000000019", 100)], {})
        assert len(out) == 1
        assert out[0].status == "UNKNOWN"
        assert out[0].pct_voting_capital is None

    def test_unknown_sorts_last(self):
        out = compute(
            [h("A", "A Mid", "INE000000019", 100), h("A", "A Mid", "INE000000027", 100)],
            ref("INE000000019", 1000),
        )
        assert out[0].isin == "INE000000019"
        assert out[-1].status == "UNKNOWN"


class TestReporting:
    def test_watchlist_floor(self):
        shares = 1_000_000
        out = compute(
            [h("A", "s", "INE000000019", shares * 0.08),
             h("B", "s", "INE000000019", shares * 0.03)],
            ref("INE000000019", shares),
        )
        assert [p.amc for p in watchlist(out, floor=7.0)] == ["A"]

    def test_house_summary_tracks_worst_position(self):
        shares = 1_000_000
        out = compute([h("A", "s", "INE000000019", shares * 0.095)],
                      ref("INE000000019", shares))
        row = house_summary(out)[0]
        assert row["amc"] == "A"
        assert row["CRITICAL"] == 1
        assert row["max_pct"] == pytest.approx(9.5)

    def test_house_summary_unknown_only_has_none_max_pct(self):
        out = compute([h("U", "s", "INE999999999", 1000)], {})
        row = house_summary(out)[0]
        assert row["amc"] == "U"
        assert row["UNKNOWN"] == 1
        assert row["max_pct"] is None
