"""Strict report records shared by the report worker and local projections."""

from dataclasses import asdict

from .sdk import (
    MAX_CHART_SERIES,
    MAX_INSIGHT_CONTRIBUTORS,
    ChartSeries,
    CalendarDay,
    TransactionCalendar,
    DailyComparisonChart,
    DailyComparisonLine,
    Insight,
    SpendingContributor,
    StackedMonthlyChart,
)
from .wire import WireError


def insight_data(insight):
    value = {"title": insight.title, "value": insight.value, "detail": insight.detail}
    if insight.daily_chart is not None:
        daily = insight.daily_chart
        value["daily_chart"] = {"month": daily.month, "currency": daily.currency, "focus": list(daily.focus),
                                "comparisons": [{"label": line.label, "values": list(line.values)} for line in daily.comparisons]}
    if insight.calendar is not None:
        calendar = insight.calendar
        value["calendar"] = {"currency": calendar.currency, "month": calendar.month,
                             "days": [{"inflow": day.inflow, "outflow": day.outflow,
                                       "transactions": list(day.transactions)} for day in calendar.days]}
    chart = insight.chart
    if chart is not None:
        value["chart"] = {
            "currency": chart.currency, "months": list(chart.months),
            "series": [{
                "id": row.id, "label": row.label, "values": list(row.values),
                **({"contributors": [[asdict(item) for item in bucket] for bucket in row.contributors]}
                   if row.contributors else {}),
            } for row in chart.series],
        }
    return value


def read_insight(value, *, include_chart=False, include_contributors=False, include_daily=False, include_calendar=False):
    required = {"title", "value"}
    allowed = required | ({"detail", "chart"} if include_chart else {"detail"})
    if include_calendar:
        allowed.add("calendar")
    if include_daily:
        allowed.add("daily_chart")
    if type(value) is not dict or not required <= value.keys() <= allowed:
        raise WireError()
    if "calendar" in value:
        calendar = value["calendar"]
        if (type(calendar) is not dict or calendar.keys() != {"currency", "month", "days"}
                or {"chart", "daily_chart"}.intersection(value) or type(calendar["days"]) is not list or len(calendar["days"]) > 31):
            raise WireError()
        days = []
        for day in calendar["days"]:
            if type(day) is not dict or day.keys() != {"inflow", "outflow", "transactions"} or type(day["transactions"]) is not list:
                raise WireError()
            days.append(CalendarDay(day["inflow"], day["outflow"], tuple(day["transactions"])))
        return Insight(value["title"], value["value"], value.get("detail", ""),
                       calendar=TransactionCalendar(calendar["currency"], calendar["month"], tuple(days)))
    if "daily_chart" in value:
        daily = value["daily_chart"]
        if type(daily) is not dict or daily.keys() != {"currency", "month", "focus", "comparisons"} or "chart" in value:
            raise WireError()
        if type(daily["focus"]) is not list or len(daily["focus"]) > 31 or type(daily["comparisons"]) is not list or len(daily["comparisons"]) > 6:
            raise WireError()
        lines = []
        for line in daily["comparisons"]:
            if type(line) is not dict or line.keys() != {"label", "values"} or type(line["values"]) is not list or len(line["values"]) > 31:
                raise WireError()
            lines.append(DailyComparisonLine(line["label"], tuple(line["values"])))
        return Insight(value["title"], value["value"], value.get("detail", ""), daily_chart=DailyComparisonChart(
            daily["currency"], daily["month"], tuple(daily["focus"]), tuple(lines)))
    chart = value.get("chart")
    if "chart" not in value:
        return Insight(**value)
    if (type(chart) is not dict or chart.keys() != {"currency", "months", "series"}
            or type(chart["months"]) is not list or type(chart["series"]) is not list
            or len(chart["series"]) > MAX_CHART_SERIES):
        raise WireError()
    series = []
    required_series = {"id", "label", "values"}
    allowed_series = required_series | {"contributors"} if include_contributors else required_series
    for row in chart["series"]:
        if type(row) is not dict or not required_series <= row.keys() <= allowed_series or type(row["values"]) is not list:
            raise WireError()
        contributors = row.get("contributors", [])
        if (type(contributors) is not list or len(contributors) > len(chart["months"])
                or any(type(bucket) is not list or len(bucket) > MAX_INSIGHT_CONTRIBUTORS for bucket in contributors)):
            raise WireError()
        series.append(ChartSeries(
            row["id"], row["label"], tuple(row["values"]),
            tuple(tuple(SpendingContributor(**item) for item in bucket) for bucket in contributors),
        ))
    return Insight(value["title"], value["value"], value.get("detail", ""),
                   StackedMonthlyChart(chart["currency"], tuple(chart["months"]), tuple(series)))
