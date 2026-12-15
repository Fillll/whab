"""Rank net posted expense activity by the ledger's exact payee labels."""

from collections import defaultdict

from whab.domain.budget import posted_expense_amount
from whab.services.ledger import InsightRangeTooLarge
from whab.web.spending_filters import report_dates, spending_filters


def _rank(amounts):
    names = sorted((name for name in amounts if amounts[name] > 0),
                   key=lambda name: (-amounts[name], name.casefold(), name))
    rows = [{"id": "payee:" + name, "label": name, "amount": amounts[name]} for name in names[:5]]
    if len(names) > 5:
        rows.append({"id": "remainder", "label": "Other", "amount": sum(amounts[name] for name in names[5:]),
                     "count": len(names) - 5})
    return {"rows": rows, "credits": sum(value for value in amounts.values() if value < 0)}


def payee_spending(snapshot, view, query, service, *, gallery=False):
    """Avoid a second register read when the active month already covers the request."""
    _, options, filters = spending_filters(snapshot, query, prefix="payee", all_accounts=True)
    anchor = snapshot.month
    if gallery:
        year = query.get("payee_year", anchor[:4])
        number = query.get("payee_month", anchor[5:])
        if (len(query.getlist("payee_year")) > 1 or len(query.getlist("payee_month")) > 1 or
                not year.isascii() or not year.isdigit() or len(year) != 4 or not "1900" <= year <= "2200" or
                number not in {f"{n:02d}" for n in range(1, 13)}):
            options["error"] = "Choose a valid month and year."
        else:
            anchor = f"{year}-{number}"
    options["anchor"] = anchor
    report_dates(options, query, anchor, default="current" if gallery else "month", prefix="payee")
    amounts = defaultdict(int)
    if "error" in options or filters.pop("match_none", False):
        return options, _rank(amounts)
    start, end = options["start"], options["end"]

    def record(row, amount):
        amounts[row["merchant"]] += amount

    if view.get("range_error"):
        options["error"] = view["range_error"]
    elif start[:7] == end[:7] == view.get("month", snapshot.month):
        accounts = set(filters.get("account_ids", ()))
        categories = set(filters.get("category_ids", ()))
        kinds = {item.id: item.kind for item in snapshot.categories}
        for row in view["transactions"]:
            identifier = row["categoryId"]
            if (not accounts or row["accountId"] in accounts) and (not categories or identifier in categories):
                if start <= row["date"] <= end:
                    record(row, posted_expense_amount(row, kinds.get(identifier, "expense")))
    else:
        try:
            service.insight_spending(
                snapshot.workspace, start[:7], end[:7], snapshot.currency, date_bounds=(start, end),
                include_off_budget=True, on_expense=record, **filters,
            )
        except InsightRangeTooLarge as error:
            options["error"] = str(error)
            amounts.clear()
    return options, _rank(amounts)
