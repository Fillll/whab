"""Day-aligned cumulative spending and equal-weight calendar-month comparisons."""

from calendar import month_name, monthrange
from itertools import accumulate

from whab.plugins import (
    BudgetSnapshot,
    Capability,
    DailyComparisonChart,
    DailyComparisonLine,
    Insight,
    Plugin,
    PluginContract,
)


def _mean(total, count):
    # Round once, to the nearest minor unit, with half ties away from zero.
    return (1 if total >= 0 else -1) * ((2 * abs(total) + count) // (2 * count))


def insights(snapshot: BudgetSnapshot) -> tuple[Insight, ...]:
    request = snapshot.daily_spending
    if request is None:
        return ()
    month = request.focus.month
    days = monthrange(int(month[:4]), int(month[5:]))[1]
    curves = []
    for reference in request.references:
        values = list(accumulate(reference.values))[:days]
        last = monthrange(int(reference.month[:4]), int(reference.month[5:]))[1]
        if len(values) == last and last < days:
            values.extend([values[-1]] * (days - last))
        curves.append(values)
    if request.individual:
        lines = tuple(DailyComparisonLine(f"{month_name[int(row.month[5:])]} {row.month[:4]}", tuple(curve))
                      for row, curve in zip(request.references, curves, strict=True))
    else:
        comparison = tuple(_mean(sum(day), len(curves)) for day in zip(*curves))
        lines = (DailyComparisonLine(request.label, comparison),)
    chart = DailyComparisonChart(snapshot.currency, month, tuple(accumulate(request.focus.values)), lines)
    return (Insight("Spending pace", "", daily_chart=chart),)


plugin = Plugin(
    id="spending-pace", display_name="Spending pace", insights=insights,
    contract=PluginContract(provides=(Capability("reporting.insights", 4, "additive"),), lifecycle="live"),
)
