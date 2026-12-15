"""One net total per expense category or parent, shared by all category views."""

from collections import defaultdict

from whab.domain.budget import posted_expense_amount
from whab.services.ledger import InsightRangeTooLarge
from whab.web.spending_filters import report_dates, spending_filters


def _rows(snapshot, amounts, group_by):
    totals = defaultdict(int)
    labels = {"uncategorized": "Uncategorized"}
    totals["uncategorized"] = amounts.get(None, 0)
    for category in snapshot.categories:
        if category.kind != "expense":
            continue
        if group_by == "group":
            key = category.parent_id
            labels[key] = category.group
        else:
            key = "category:" + category.id
            labels[key] = f"{category.group} / {category.name}"
        totals[key] += amounts.get(category.id, 0)
    return [{"id": key, "label": labels[key], "amount": value} for key, value in totals.items() if value]


def category_preview(snapshot, view):
    """Use the gallery's loaded month without another history read."""
    on_budget = {a.id for a in snapshot.accounts if a.on_budget}
    kinds = {c.id: c.kind for c in snapshot.categories}
    amounts = defaultdict(int)
    for row in view["transactions"]:
        if row["accountId"] in on_budget:
            identifier = row["categoryId"]
            amounts[identifier] += posted_expense_amount(row, kinds.get(identifier, "expense"))
    return _rows(snapshot, amounts, "group")


def category_spending(snapshot, query, service):
    _, options, filters = spending_filters(snapshot, query)
    report_dates(options, query, snapshot.month)
    options["view"] = query.get("overview_view", "linear")
    if options["view"] not in ("linear", "treemap", "pie") or len(query.getlist("overview_view")) > 1:
        options["error"] = "Choose one chart type."
    if "error" in options or filters.pop("match_none", False):
        return options, []
    start, end = options["start"], options["end"]
    try:
        spending = service.insight_spending(
            snapshot.workspace, start[:7], end[:7], snapshot.currency, include_off_budget=True,
            date_bounds=(start, end), **filters,
        )
    except InsightRangeTooLarge as error:
        options["error"] = str(error)
        return options, []
    amounts = defaultdict(int)
    for period in spending:
        amounts[None] += period.uncategorized_cents
        for item in period.categories:
            amounts[item.category_id] += item.amount_cents
    return options, _rows(snapshot, amounts, options["group_by"])
