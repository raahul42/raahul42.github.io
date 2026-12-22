"""Header sniffing and junk-row rejection -- where real files break parsers."""

import pytest

from mfht.adapters.base import (PortfolioAdapter, detect_unit_scale, is_isin,
                                looks_like_total)


class TestIsin:
    @pytest.mark.parametrize("v", ["INE002A01018", "INE000000019"])
    def test_valid(self, v):
        assert is_isin(v)

    @pytest.mark.parametrize("v", ["", None, "TREPS", "INE002A0101", "US0378331005"])
    def test_invalid(self, v):
        assert not is_isin(v)


class TestJunkRows:
    @pytest.mark.parametrize("v", [
        "Total", "Grand Total", "Sub Total", "Net Current Assets",
        "Cash and Cash Equivalent", "TREPS", "Other Receivables", "",
    ])
    def test_rejected(self, v):
        assert looks_like_total(v)

    def test_real_company_kept(self):
        assert not looks_like_total("Bosch Limited")


class TestUnitScale:
    def test_crore_default(self):
        assert detect_unit_scale(["name of the instrument", "isin", "quantity"]) == 1.0

    def test_lakhs_detected(self):
        assert detect_unit_scale(["market value (lakh)"]) == 0.01

    def test_rupees_detected(self):
        assert detect_unit_scale(["market value (rs.)"]) == 1e-7


class TestHeaderDetection:
    def rows(self):
        return [
            ["Some AMC Mutual Fund", None, None, None],
            ["Monthly Portfolio as on June 30, 2026", None, None, None],
            [None, None, None, None],
            ["Name of the Instrument", "ISIN", "Quantity", "Market Value (Cr)"],
            ["Bosch Limited", "INE323A01026", "12500", "451.20"],
            ["TREPS", None, None, "80.10"],
            ["Grand Total", None, None, "531.30"],
        ]

    def test_finds_header_past_title_block(self):
        ad = PortfolioAdapter(amc="Some AMC")
        i, cols, scale = ad.find_header(self.rows())
        assert i == 3
        assert cols["isin"] == 1 and cols["quantity"] == 2
        assert scale == 1.0

    def test_parses_only_real_holdings(self):
        ad = PortfolioAdapter(amc="Some AMC")
        out = list(ad.parse_rows(self.rows(), "Some Fund"))
        assert len(out) == 1
        assert out[0].company == "Bosch Limited"
        assert out[0].quantity == 12500
        assert ad.skipped_no_isin == 1  # TREPS; the total row is caught earlier

    def test_raises_when_no_header(self):
        ad = PortfolioAdapter(amc="Some AMC")
        with pytest.raises(ValueError):
            ad.find_header([["just", "some", "text"], [None, None, None]])

    def test_to_float_handles_indian_formatting(self):
        assert PortfolioAdapter.to_float("1,00,858.31") == pytest.approx(100858.31)
        assert PortfolioAdapter.to_float("(1,234)") == pytest.approx(-1234)
        assert PortfolioAdapter.to_float("-") == 0.0

    def test_to_float_rejects_non_finite_values(self):
        assert PortfolioAdapter.to_float("NaN") == 0.0
        assert PortfolioAdapter.to_float("inf") == 0.0
        assert PortfolioAdapter.to_float("-inf") == 0.0
