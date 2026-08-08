"""Plan folding is the thing that makes AUM league tables meaningful."""

from mfht.categories import build_league_tables, category_totals

MID = "Equity Scheme - Mid Cap Fund"


def schemes():
    return [
        {"scheme_code": 1, "scheme_name": "Alpha Mid Cap Fund - Direct Plan - Growth",
         "fund_house": "Alpha MF", "scheme_category": MID},
        {"scheme_code": 2, "scheme_name": "Alpha Mid Cap Fund - Regular Plan - IDCW",
         "fund_house": "Alpha MF", "scheme_category": MID},
        {"scheme_code": 3, "scheme_name": "Beta Mid Cap Fund - Direct Plan - Growth",
         "fund_house": "Beta MF", "scheme_category": MID},
    ]


def test_folds_plans_into_one_fund():
    league = build_league_tables(schemes(), {1: 600.0, 2: 400.0, 3: 300.0})
    rows = league[MID]
    assert len(rows) == 2
    top = rows[0]
    assert top["amc"] == "Alpha MF"
    assert top["aum_cr"] == 1000.0
    assert top["plan_count"] == 2


def test_ranks_and_shares():
    league = build_league_tables(schemes(), {1: 600.0, 2: 400.0, 3: 300.0})
    rows = league[MID]
    assert [r["rank_in_category"] for r in rows] == [1, 2]
    assert rows[0]["pct_of_category"] == 76.92
    assert sum(r["pct_of_category"] for r in rows) == 100.0


def test_capacity_note_annotated_for_midcap():
    league = build_league_tables(schemes(), {1: 600.0, 2: 400.0, 3: 300.0})
    assert "150-name" in league[MID][0]["capacity_note"]


def test_skips_schemes_without_aum():
    league = build_league_tables(schemes(), {1: 600.0})
    assert len(league[MID]) == 1


def test_category_totals():
    league = build_league_tables(schemes(), {1: 600.0, 2: 400.0, 3: 300.0})
    tot = category_totals(league)[0]
    assert tot["total_aum_cr"] == 1300.0
    assert tot["fund_count"] == 2
    assert tot["largest_fund_aum_cr"] == 1000.0
