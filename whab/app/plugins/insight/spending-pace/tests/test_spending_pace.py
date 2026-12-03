"""Calendar and signed-money behavior of the standalone plugin."""

from dataclasses import replace

from whab_plugin_spending_pace import insights, plugin

from whab.plugins import BudgetSnapshot, DailySpendingComparison, DailySpendingMonth


def test_lifecycle_probe_is_empty():
    assert plugin.insights(BudgetSnapshot("demo", "2024-03", (), (), ())) == ()


def test_leap_february_carries_final_total_and_observed_focus_stops():
    feb = DailySpendingMonth("2024-02", (100, -30) + (0,) * 26 + (80,))
    march = DailySpendingMonth("2024-03", (400, -500))
    request = DailySpendingComparison(march, (feb,), "February 2024")
    base = BudgetSnapshot("personal", "2024-03", (), (), (), currency="EUR", daily_spending=request)
    chart = insights(base)[0].daily_chart
    assert chart.currency == "EUR" and chart.focus == (400, -100)
    assert chart.comparisons[0].values == (100,) + (70,) * 27 + (150,) * 3

    shorter = replace(request, focus=feb, references=(march,), individual=True)
    line = insights(replace(base, daily_spending=shorter))[0].daily_chart.comparisons[0]
    assert (line.label, line.values) == ("March 2024", (400, -100))


def test_equal_month_weights_include_zero_and_round_signed_halves_after_accumulating():
    focus = DailySpendingMonth("2025-06", (0,) * 30)
    months = (DailySpendingMonth("2025-01", (1, -2, -3, 2) + (0,) * 27),
              DailySpendingMonth("2025-03", (0,) * 31))
    data = DailySpendingComparison(focus, months, "Average of 2 selected months")
    snapshot = BudgetSnapshot("demo", "2025-06", (), (), (), daily_spending=data)
    line, = insights(snapshot)[0].daily_chart.comparisons
    assert line.values == (1, -1, -2) + (-1,) * 27
    lines = insights(replace(snapshot, daily_spending=replace(data, individual=True)))[0].daily_chart.comparisons
    assert [line.label for line in lines] == ["January 2025", "March 2025"]
    assert len(lines[0].values) == 30 and lines[1].values == (0,) * 30
