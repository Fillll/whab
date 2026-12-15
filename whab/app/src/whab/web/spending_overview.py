"""Date-bounded Spending overview shared by the Web and local readers."""

from collections import defaultdict

from whab.domain.dates import shift_month
from whab.services.ledger import InsightRangeTooLarge
from whab.web.insight_options import spending_filter_choices
from whab.web.spending_filters import report_dates, spending_filters


def _series(months, spending, choices, group_by):
    labels = {row["id"]: row["label"] for row in choices["category_groups"]}
    categories = {}
    for row in choices["categories"]:
        key = row["group_id"] if group_by == "group" and row["group_id"] else row["id"]
        labels.setdefault(key, row["label"])
        categories[row["id"]] = key

    amounts = defaultdict(lambda: [0] * len(months))
    for index, period in enumerate(spending):
        for item in period.categories:
            amounts[categories["category:" + item.category_id]][index] += item.amount_cents
        if period.uncategorized_cents:
            amounts["uncategorized"][index] = period.uncategorized_cents

    def order(key):
        return -sum(map(abs, amounts[key])), labels[key].casefold(), key

    series = [{"id": key, "label": labels[key], "amounts": amounts[key], "sharesBps": []}
              for key in sorted(amounts, key=order) if any(amounts[key])]
    totals = []
    for index in range(len(months)):
        totals.append(sum(row["amounts"][index] for row in series))
        positive = sum(max(0, row["amounts"][index]) for row in series)
        # Round cumulative boundaries so the displayed stack always closes at 100%.
        cumulative = boundary = 0
        for row in series:
            cumulative += max(0, row["amounts"][index])
            end = (cumulative * 10000 + positive // 2) // positive if positive else 0
            row["sharesBps"].append(end - boundary if positive else None)
            boundary = end
    return {"groupBy": group_by, "months": months, "series": series, "totals": totals}


def overview_preview(snapshot, service, *, monthly_loaded):
    """Reuse gallery history from Monthly spending, even when it is empty or over the limit."""
    spending = snapshot.spending
    if not monthly_loaded and snapshot.accounts:
        try:
            spending = service.insight_spending(snapshot.workspace, max("1900-01", shift_month(snapshot.month, -5)),
                                                snapshot.month, snapshot.currency)
        except InsightRangeTooLarge:
            return None
    if not spending:
        return None
    return _series([row.month for row in spending], spending, spending_filter_choices(snapshot), "group")


def spending_overview(snapshot, view, query, service):
    """Default to the budget scope. Only an explicit selection includes tracked accounts."""
    choices, options, filters = spending_filters(snapshot, query)
    report_dates(options, query, snapshot.month, default="last6")
    if "error" in options:
        return options, None
    start, end = options["start"], options["end"]
    months = [start[:7]]
    while months[-1] < end[:7]:
        months.append(shift_month(months[-1], 1))
    spending = ()
    purchases = defaultdict(int)

    def count(row, amount):
        if amount > 0:
            purchases[row["date"][:7]] += 1

    if not filters.pop("match_none", False):
        try:
            spending = service.insight_spending(
                snapshot.workspace, months[0], months[-1], snapshot.currency, include_off_budget=True,
                date_bounds=(start, end), on_expense=count, **filters,
            )
        except InsightRangeTooLarge:
            options["error"] = "More than 30,000 transactions in this range. Choose fewer accounts or a shorter range."
            return options, None

    chart = _series(months, spending, choices, options["group_by"])
    options["range_purchases"] = sum(purchases.values())
    chart["purchases"] = purchases[months[-1]]
    previous = chart["totals"][-2] if len(months) > 1 else 0
    chart["changePercent"] = (chart["totals"][-1] - previous) / previous * 100 if previous > 0 else None
    return options, chart
