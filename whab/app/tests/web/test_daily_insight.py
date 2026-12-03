"""Synthetic month selection, real gallery and detail requests."""

from types import SimpleNamespace

import pytest
from starlette.datastructures import QueryParams

from whab.plugins import BudgetSnapshot, DailySpendingMonth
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
