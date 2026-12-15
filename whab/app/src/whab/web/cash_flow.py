"""Project only the bounded, selected activity needed by version 6 reports."""

from collections import defaultdict
from dataclasses import replace

from starlette.datastructures import QueryParams

from whab.domain.budget import posted_expense_amount, posted_income_amount
from whab.domain.dates import current_month
from whab.domain.money import MAX_SAFE_INTEGER
from whab.plugins import CashFlowLine
from whab.services.ledger import InsightRangeTooLarge
from whab.web.spending_filters import report_dates, spending_filters


def current_gallery_view(snapshot, view, service):
    """Share a single current-month read with Top payees on dated gallery pages."""
    month = current_month()
    if snapshot.month == month:
        return view
    rows = []
    try:
        service.insight_spending(snapshot.workspace, month, month, snapshot.currency,
                                 include_off_budget=True, on_activity=rows.append)
    except InsightRangeTooLarge as error:
        return {"month": month, "transactions": [], "range_error": str(error)}
    return {"month": month, "transactions": rows}


def cash_flow_snapshot(snapshot, view, query, service, *, gallery=False):
    """Account and tag choices set the scope. Keep omitted spending separate from the balance."""
    if gallery:
        query = QueryParams()
    _, options, filters = spending_filters(snapshot, query)
    report_dates(options, query, snapshot.month, default="current" if gallery else "month")
    if view.get("range_error"):
        options["error"] = view["range_error"]
    if "error" in options or filters.get("match_none"):
        return snapshot, options
    accounts = {a.id: a.type for a in snapshot.accounts}
    kinds = {category.id: category.kind for category in snapshot.categories}
    selected = set(filters.get("account_ids", ()))
    categories = set(filters.get("category_ids", ()))
    start, end = options["start"], options["end"]
    totals = defaultdict(int)

    def record(row):
        account = row["accountId"]
        if selected and account not in selected:
            return
        identifier = row["categoryId"]
        kind = kinds.get(identifier, "expense")
        income = posted_income_amount(row, kind, accounts[account])
        if income:
            totals["income", row["merchant"], income < 0] += income
        elif amount := posted_expense_amount(row, kind):
            if categories and identifier not in categories:
                totals["excluded", None, amount < 0] += amount
            else:
                totals["expense", identifier, amount < 0] += amount

    try:
        if start[:7] == end[:7] == view["month"]:
            for row in view["transactions"]:
                if start <= row["date"] <= end:
                    record(row)
        else:
            service.insight_spending(
                snapshot.workspace, start[:7], end[:7], snapshot.currency, date_bounds=(start, end),
                account_ids=filters.get("account_ids", ()), include_off_budget=True, on_activity=record,
            )
        if len(totals) > 30000 or any(abs(value) > MAX_SAFE_INTEGER for value in totals.values()):
            raise InsightRangeTooLarge("Too much cash activity. Choose fewer months or accounts.")
        activity = tuple(CashFlowLine(kind, key, amount) for (kind, key, _), amount in totals.items())
        return replace(snapshot, cash_activity=activity), options
    except InsightRangeTooLarge as error:
        options["error"] = str(error)
        return snapshot, options
