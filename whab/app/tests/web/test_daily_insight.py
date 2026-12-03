"""Synthetic month selection, real gallery and detail requests."""

from types import SimpleNamespace

import pytest
from starlette.datastructures import QueryParams

from whab.plugins import AccountSnapshot, BudgetSnapshot, CategorySnapshot, DailySpendingMonth
from whab.web.daily_insight import daily_insight_snapshot


@pytest.mark.parametrize(("query", "expected"), [
    ("", ["2025-12"]),
    ("pace_mode=month&pace_reference=2024-02", ["2024-02"]),
    ("pace_mode=average3", ["2025-10", "2025-11", "2025-12"]),
    ("pace_mode=average6", [f"2025-{month:02d}" for month in range(7, 13)]),
    ("pace_mode=average12", [f"2025-{month:02d}" for month in range(1, 13)]),
    ("pace_mode=range&pace_from=2024-12&pace_to=2025-02", ["2024-12", "2025-01", "2025-02"]),
    ("pace_mode=selected&pace_selected=2021-02,2025-12", ["2021-02", "2025-12"]),
    ("pace_mode=months&pace_selected=2021-02,2025-12", ["2021-02", "2025-12"]),
])
def test_month_resolution(monkeypatch, query, expected):
    monkeypatch.setattr("whab.web.daily_insight.today", lambda: "2026-01-12")
    snapshot = BudgetSnapshot("demo", "2026-01", (), (), (), currency="EUR")
    def read(workspace, months, currency, observed):
        assert (workspace, months, currency, observed) == ("demo", ("2026-01", *expected), "EUR", "2026-01-12")
        return {month: DailySpendingMonth(month, (1,)) for month in months}
    result, options = daily_insight_snapshot(snapshot, QueryParams(query), SimpleNamespace(insight_daily_spending=read))
    assert "error" not in options
    assert [row.month for row in result.daily_spending.references] == expected
    assert result.daily_spending.individual == ("pace_mode=months" in query)


@pytest.mark.parametrize("query", [
    "pace_focus=2030-01", "pace_focus=2025-13", "pace_mode=unknown",
    "pace_mode=range&pace_from=2025-06&pace_to=2025-02",
    "pace_mode=range&pace_from=2022-01&pace_to=2025-02",
    "pace_mode=selected&pace_selected=2025-02,2025-02", "pace_mode=selected&pace_selected=2026-01",
    "pace_mode=months&pace_selected=2024-01,2024-02,2024-03,2024-04,2024-05,2024-06,2024-07",
])
def test_invalid_comparisons_never_query_the_ledger(monkeypatch, query):
    monkeypatch.setattr("whab.web.daily_insight.today", lambda: "2026-01-12")
    snapshot = BudgetSnapshot("demo", "2026-01", (), (), ())
    result, options = daily_insight_snapshot(snapshot, QueryParams(query), object())
    assert result is snapshot and options["error"]


def test_projection_errors_keep_filters_and_do_not_expose_backend_details(monkeypatch):
    from whab.services.ledger import InsightRangeTooLarge

    monkeypatch.setattr("whab.web.daily_insight.today", lambda: "2026-01-12")
    snapshot = BudgetSnapshot("demo", "2026-01", (), (), ())
    for error, expected in ((InsightRangeTooLarge("Choose fewer months."), "Choose fewer months."),
                            (ValueError("Private backend detail"), "Could not read this spending comparison.")):
        def fail(*args):
            raise error
        result, options = daily_insight_snapshot(snapshot, QueryParams(), SimpleNamespace(insight_daily_spending=fail))
        assert result is snapshot and expected in options["error"]


@pytest.mark.parametrize(("scope", "filters"), [
    ("pace_category=uncategorized&pace_category=category:food&pace_account=cash",
     {"account_ids": ("cash",), "category_ids": ("food", None)}),
    ("pace_account_except=cash&pace_category_except=category:food",
     {"account_ids": ("card",), "category_ids": (None,)}),
    ("pace_account_none=1", {"match_none": True}),
    ("pace_category_set=1", {"match_none": True}),
    ("pace_category_set=1&pace_category=category:food", {"category_ids": ("food",)}),
    ("pace_category_except=category:missing", None), ("pace_account=tracking", None),
    ("pace_account_none=1&pace_account=cash", None), ("pace_account_set=bad", None),
    ("pace_category=category:food&pace_category_except=uncategorized", None),
])
def test_scope_applies_to_all_months_or_rejects_before_read(monkeypatch, scope, filters):
    monkeypatch.setattr("whab.web.daily_insight.today", lambda: "2026-01-12")
    accounts = (AccountSnapshot("cash", "Café", "depository", "checking", 0, closed=True),
                AccountSnapshot("card", "Card", "credit", "credit card", 0),
                AccountSnapshot("tracking", "House", "depository", "checking", 0, on_budget=False))
    snapshot = BudgetSnapshot("demo", "2026-01", accounts, (CategorySnapshot("food", "Market", "Home", 0, 0, 0),), ())
    def read(workspace, months, currency, observed, **actual):
        assert filters is not None and actual == filters
        assert months == ("2026-01", "2025-08", "2025-09")
        return {month: DailySpendingMonth(month, (1,)) for month in months}

    result, options = daily_insight_snapshot(snapshot, QueryParams("pace_mode=range&pace_from=2025-08&pace_to=2025-09&" + scope),
                                             SimpleNamespace(insight_daily_spending=read))
    assert [row["label"] for row in options["accounts"]] == ["Café (closed)", "Card"]
    assert bool(options.get("error")) == (filters is None)
    assert (result.daily_spending is None) == (filters is None)
