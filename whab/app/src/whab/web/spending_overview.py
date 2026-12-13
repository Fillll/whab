"""The six-month Spending overview shared by the Web and local readers."""

from collections import defaultdict

from whab.domain.budget import posted_expense_amount
from whab.domain.dates import shift_month
from whab.services.ledger import InsightRangeTooLarge
from whab.web.insight_options import compact_filters, spending_filter_choices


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


def spending_overview(snapshot, view, query, service):
    """Default to the budget scope. Only an explicit selection includes tracked accounts."""
    choices = spending_filter_choices(snapshot, include_off_budget=True)
    options, filters = compact_filters(choices, query, "overview")
    options["account_groups"] = [
        {"name": name, "accounts": accounts} for name in ("On-budget", "Off-budget")
        if (accounts := [row for row in choices["accounts"] if row["group_id"] == name])
    ]
    group_by = query.get("overview_group", "group")
    options["group_by"] = group_by
    if group_by not in ("group", "category") or len(query.getlist("overview_group")) > 1:
        options["error"] = "Choose groups or categories."
    explicit_all = query.getlist("overview_account_all")
    if explicit_all and (explicit_all != ["1"] or "account_ids" in filters or options["account_none"]):
        options["error"] = "Choose all accounts or a selection."
    elif not explicit_all and not options["account_none"] and "account_ids" not in filters:
        options["account_ids"] = [a.id for a in snapshot.accounts if a.on_budget]
        if options["account_ids"]:
            filters["account_ids"] = tuple(options["account_ids"])
        else:
            filters["match_none"] = options["account_none"] = True

    if "error" in options:
        return options, None
    months = [m for i in range(-5, 1) if (m := shift_month(snapshot.month, i)) >= "1900-01"]
    spending = ()
    if not filters.pop("match_none", False):
        try:
            spending = service.insight_spending(snapshot.workspace, months[0], snapshot.month, snapshot.currency,
                                                include_off_budget=True, **filters)
        except InsightRangeTooLarge:
            options["error"] = "More than 30,000 transactions in six months. Choose fewer accounts."
            return options, None

    chart = _series(months, spending, choices, group_by)
    selected = set(filters.get("account_ids", ()))
    categories = set(filters.get("category_ids", ()))
    kinds = {row.id: row.kind for row in snapshot.categories}
    chart["purchases"] = sum(
        1 for row in view["transactions"]
        if (not selected or row["accountId"] in selected)
        and (not categories or row["categoryId"] in categories)
        and posted_expense_amount(row, kinds.get(row["categoryId"], "expense")) > 0
    ) if spending else 0
    previous = chart["totals"][-2] if len(months) > 1 else 0
    chart["changePercent"] = (chart["totals"][-1] - previous) / previous * 100 if previous > 0 else None
    return options, chart
