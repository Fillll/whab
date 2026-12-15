"""Read-only Insights for the authenticated local interface, independent of the Web plugin."""

from collections import Counter

from fastapi import HTTPException
from starlette.datastructures import QueryParams

from whab.domain.budget import select_currency, spending_breakdown, uncategorized_spending
from whab.domain.dates import shift_month
from whab.domain.errors import StoreError
from whab.domain.validation import validate_date, validate_month
from whab.plugins.insight_wire import insight_data
from whab.plugins.ui_render import MAX_UI_QUERY_FIELDS
from whab.services.transaction_tags import FILTERS, filtered_insights
from whab.web.cash_flow import cash_flow_snapshot
from whab.web.daily_insight import daily_insight_snapshot
from whab.web.insight_options import spending_filter_choices, visual_insight_snapshot
from whab.web.plugin_snapshot import build_snapshot
from whab.web.spending_overview import spending_overview

_BUILTINS = {"overview": "Spending overview", "categories": "By category", "payees": "Top payees"}
_FILTERS = {"account": "accounts", "group": "category_groups", "category": "categories"}
_REPEATABLE = {*_FILTERS, *("exclude_" + name for name in _FILTERS), "reference"}


def _versions(plugin):
    return {cap.version for cap in plugin.capabilities if cap.name == "reporting.insights"}


def _check(query, allowed):
    # Budget dispatch supplies the personal workspace on addressed API requests.
    if query.get("workspace", "personal") != "personal":
        raise StoreError("Local Insights requires the personal workspace.")
    allowed = allowed | {"workspace"}
    if len(query.multi_items()) > MAX_UI_QUERY_FIELDS:
        raise StoreError("Too many Insights filters. Narrow the selection.")
    for key, value in query.multi_items():
        if key not in allowed or not value.strip() or (key not in _REPEATABLE and key not in FILTERS[:2] and len(query.getlist(key)) != 1):
            raise StoreError("Unexpected, empty or repeated Insights option. Check this report's help.")


def _resolve(rows, text):
    ids = {row["id"] for row in rows if row["id"] == text}
    if not ids:
        ids = {row["id"] for row in rows if row["label"].casefold() == text.casefold()}
    if len(ids) != 1:
        raise StoreError("Unknown or ambiguous filter. Use insights filters and supply an exact ID.")
    return ids.pop()


def _filters(snapshot, query, daily, *, overview=False):
    choices = spending_filter_choices(snapshot, include_off_budget=overview)
    selections = {}
    for key, plural in _FILTERS.items():
        include, exclude = query.getlist(key), query.getlist("exclude_" + key)
        if include and exclude:
            raise StoreError("Choose either inclusion or exclusion for the same filter.")
        if not (include or exclude):
            continue
        rows = choices[plural]
        chosen = {_resolve(rows, text) for text in include or exclude}
        selections[key] = {row["id"] for row in rows} - chosen if exclude else chosen

    if overview:
        if "all_accounts" in query:
            if query["all_accounts"] != "1" or "account" in query:
                raise StoreError("Choose all accounts or include specific accounts.")
            if "exclude_account" not in query:
                yield "overview_account_all", "1"
        elif "exclude_account" in query:
            selections["account"] &= {row.id for row in snapshot.accounts if row.on_budget}
        yield "overview_group", query.get("group_by", "group")
    # Pace and overview groups select children. Group exclusions retain uncategorized spending.
    if "group" in selections and (daily or overview or "exclude_group" in query):
        groups = selections.pop("group")
        members = {row["id"] for row in choices["categories"]
                   if row["group_id"] in groups or (not row["group_id"] and "exclude_group" in query)}
        selections["category"] = members & selections.get("category", members)
    for key, identifiers in selections.items():
        field = "pace_" + key if daily else "insight_" + ("category_group" if key == "group" else key)
        if overview:
            field = "overview_" + key
        if not identifiers:
            yield field + "_none", "1"
        for identifier in sorted(identifiers):
            yield field, identifier


def _pace(query, month):
    references = query.getlist("reference")
    mode = query.get("compare", "previous")
    if (mode == "range") != ("from" in query or "to" in query) or (
            mode == "range" and not {"from", "to"} <= query.keys()):
        raise StoreError("Use --compare range with both --from and --to for a range average.")
    if (mode in {"month", "months", "selected"}) != bool(references) or (mode == "month" and len(references) != 1):
        raise StoreError("Use --reference once for month, or repeat it for months or selected.")
    for reference in references:
        validate_month(reference)
    yield "pace_focus", month
    yield "pace_mode", mode
    if references:
        yield ("pace_reference" if mode == "month" else "pace_selected"), ",".join(references)
    if mode == "range":
        yield "pace_from", query["from"]
        yield "pace_to", query["to"]


def _project(service, snapshot, query, versions):
    if not versions & {2, 3, 4}:
        return snapshot
    daily = 4 in versions
    fields = list(_filters(snapshot, query, daily))
    if daily:
        fields.extend(_pace(query, snapshot.month))
        snapshot, options = daily_insight_snapshot(snapshot, QueryParams(fields), service)
    else:
        for key in ("from", "to", "group_by"):
            if key in query:
                fields.append(("insight_" + key.removesuffix("_by"), query[key]))
        snapshot, options = visual_insight_snapshot(
            snapshot, QueryParams(fields), service, include_contributors="contributors" in query,
        )
    if "error" in options:
        raise StoreError(options["error"])
    return snapshot


def _builtin(report, view):
    accounts = {row["id"]: row for row in view["accounts"]}
    transactions = sorted(view["transactions"], key=lambda row: row["date"], reverse=True)
    spending, payees, purchases = spending_breakdown(view["categories"], accounts, transactions)
    if report == "overview":
        previous = next((row["spent"] for row in view["trend"] if row["month"] == shift_month(view["month"], -1)), None)
        summary = view["summary"]
        return {"summary": summary, "purchases": purchases, "trend": view["trend"],
                "changePercent": (summary["spent"] - previous) / previous * 100 if previous and previous > 0 else None}
    if report == "payees":
        return {"payees": [{"payee": name, "spent": amount} for name, amount in payees]}
    return {"categories": [{"id": row["category"]["id"], "group": row["category"]["group"],
                            "name": row["category"]["name"], "spent": row["spent"]} for row in spending],
            "uncategorized": uncategorized_spending(view)}


def _calendar(calendar, day, snapshot):
    rows = {row.id: row for row in snapshot.transactions}
    accounts = {row.id: row.name for row in snapshot.accounts}
    categories = {row.id: row for row in snapshot.categories}
    for key in ("inflow", "outflow"):
        calendar[key] = sum(bucket[key] for bucket in calendar["days"])
    for index, bucket in enumerate(calendar["days"], 1):
        bucket["date"] = f"{snapshot.month}-{index:02d}"
        identifiers = bucket.pop("transactions")
        bucket["transactionCount"] = len(identifiers)
        if bucket["date"] != day:
            continue
        transactions = []
        totals = Counter()
        for identifier in identifiers:
            row = rows[identifier]
            category = categories.get(row.category_id)
            label = f"{category.group} / {category.name}" if category else "Uncategorized"
            transactions.append({"id": identifier, "payee": row.payee, "accountId": row.account_id,
                                 "account": accounts[row.account_id], "categoryId": row.category_id,
                                 "category": label, "amount": -row.amount_cents})
            if row.amount_cents > 0:
                totals[label] += row.amount_cents
        bucket["transactions"] = transactions
        bucket["categories"] = [{"category": label, "outflow": amount} for label, amount in totals.most_common()]


def _plugin(service, registry, plugin, query, view):
    snapshot = build_snapshot("personal", view)
    if 6 in _versions(plugin):
        snapshot, options = cash_flow_snapshot(snapshot, view, QueryParams(), service)
        if "error" in options:
            raise StoreError(options["error"])
    else:
        snapshot = _project(service, snapshot, query, _versions(plugin))
    results = registry.insights(snapshot, plugin_ids={plugin.id})
    if len(results) != 1 or results[0].plugin_id != plugin.id:
        raise StoreError("Insights changed. Check insights list and retry.")
    result = results[0]
    if result.error:
        raise StoreError(result.error)
    items = [insight_data(row) for row in result.insights]
    for item in items:
        if chart := item.get("chart"):
            chart["totals"] = [sum(row["values"][i] for row in chart["series"]) for i in range(len(chart["months"]))]
            if "contributors" not in query:
                for series in chart["series"]:
                    series.pop("contributors", None)
            else:
                accounts = {row.id: row.name for row in snapshot.accounts}
                categories = {row.id: f"{row.group} / {row.name}" for row in snapshot.categories}
                for series in chart["series"]:
                    for bucket in series.get("contributors", []):
                        for entry in bucket:
                            entry["account"] = accounts.get(entry["account_id"])
                            entry["category"] = categories.get(entry["category_id"], "Uncategorized")
        if daily := item.get("daily_chart"):
            daily["comparisonMonths"] = [row.month for row in snapshot.daily_spending.references]
            through = min(len(daily["focus"]), *(len(line["values"]) for line in daily["comparisons"]))
            daily["throughDay"] = through
            daily["focusTotal"] = daily["focus"][through - 1]
            for line in daily["comparisons"]:
                line["total"] = line["values"][through - 1]
                line["difference"] = daily["focusTotal"] - line["total"]
        if calendar := item.get("calendar"):
            _calendar(calendar, query.get("day"), snapshot)
    return {"plugin": plugin.id, "insights": items}


def read_insights(service, registry, preferences, report, query):
    """One report under the caller's runtime lease. Never mix ledger revisions."""
    revision = service.revision
    available = {row.id: row for row in registry.describe() if row.has_insights}
    if report == "list":
        _check(query, set())
        reports = [{"report": name, "title": label} for name, label in _BUILTINS.items()]
        reports.extend({"report": "plugin", "plugin": row.id, "title": row.display_name,
                        "versions": sorted(_versions(row))} for row in available.values())
        return {"budgetId": service.budget_id, "revision": revision, "data": {"report": report, "reports": reports}}

    allowed = {"month", "currency"}
    if report == "plugin":
        plugin = available.get(query.get("plugin"))
        if not plugin:
            raise StoreError("This Insights plugin is not enabled for this budget. Check insights list.")
        allowed.add("plugin")
        versions = _versions(plugin)
        if versions & {2, 3, 4}:
            allowed.update(_REPEATABLE - {"reference"}, {"from", "to"})
        if versions & {2, 3}:
            allowed.add("group_by")
        if 3 in versions:
            allowed.add("contributors")
        if 4 in versions:
            allowed.update({"compare", "reference"})
        if 5 in versions:
            allowed.add("day")
    elif report == "overview":
        allowed.update(_REPEATABLE - {"reference"}, {"group_by", "all_accounts"})
    elif report not in _BUILTINS and report != "filters":
        raise StoreError("Unknown report. Check insights list.")
    if report != "filters":
        allowed.update(FILTERS)
    _check(query, allowed)
    month = query.get("month")
    if "group_by" in allowed and "to" in query:
        month = month or query["to"]
    if "day" in query:
        validate_date(query["day"])
        month = month or query["day"][:7]
        if month != query["day"][:7]:
            raise StoreError("Choose a day in the requested month.")
    if month is not None:
        validate_month(month)
        if not "1900-01" <= month <= "2200-12":
            raise StoreError("Choose a month between 1900-01 and 2200-12.")
    if query.get("contributors", "1") != "1":
        raise StoreError("Use --contributors to include transaction detail.")
    currency = query.get("currency") or preferences.currency("personal")
    view = select_currency(service.workspace("personal", month), currency)
    data = {"report": report, **{key: view[key] for key in ("month", "currency", "currencyMinorUnits")}}
    reader = service
    if any(key in query for key in FILTERS):
        selection = service.tags.index("personal").select(query)
        view, reader = filtered_insights(service, view, selection)
    if report == "filters":
        data.update(spending_filter_choices(build_snapshot("personal", view)))
    elif report == "plugin":
        data.update(_plugin(reader, registry, plugin, query, view))
    else:
        data.update(_builtin(report, view))
        if report == "overview":
            snapshot = build_snapshot("personal", view)
            fields = QueryParams(list(_filters(snapshot, query, False, overview=True)))
            options, chart = spending_overview(snapshot, view, fields, reader)
            if "error" in options:
                raise StoreError(options["error"])
            data.update(breakdown=chart, accounts=options["accounts"])
    if revision != service.revision:
        raise HTTPException(409, "Budget changed during the report. Run the read again.")
    return {"budgetId": service.budget_id, "revision": revision, "data": data}
