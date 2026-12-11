"""Explicit allowlist between the ledger's private state and the public plugin API."""

from whab.domain.accounts import is_on_budget
from whab.domain.budget import select_currency
from whab.domain.dates import shift_month
from whab.plugins import AccountSnapshot, BudgetSnapshot, CategorySnapshot, TransactionSnapshot


def build_snapshot(workspace, data):
    data = select_currency(data, data.get("currency", "USD"))
    budget = {row["categoryId"]: row for row in data["budget"]}
    return BudgetSnapshot(
        workspace=workspace,
        month=data["month"],
        currency=data.get("currency", "USD"),
        accounts=tuple(
            AccountSnapshot(
                id=a["id"],
                name=a["name"],
                type=a["type"],
                subtype=a.get("subtype") or "",
                balance_cents=a["balance"],
                stale=bool(a.get("stale")),
                balance_unknown=bool(a.get("balanceUnknown")),
                on_budget=is_on_budget(a),
                closed=a.get("closed", False),
            )
            for a in data["accounts"]
        ),
        categories=tuple(
            CategorySnapshot(
                id=c["id"],
                name=c["name"],
                group=c["group"],
                assigned_cents=budget.get(c["id"], {}).get("assigned", 0),
                activity_cents=budget.get(c["id"], {}).get("spent", 0),
                available_cents=budget.get(c["id"], {}).get("available", 0),
                kind=c.get("kind", "expense"),
            )
            for c in data["categories"]
        ),
        transactions=tuple(
            TransactionSnapshot(
                id=t["id"],
                date=t["date"],
                payee=t["merchant"],
                amount_cents=t["amount"],
                account_id=t["accountId"],
                category_id=t["categoryId"],
                pending=t["pending"],
                is_transfer=bool(t.get("isTransfer")),
                reviewed=t["reviewed"],
            )
            for t in data["transactions"]
        ),
    )


def prior_calendar_previews(workspace, data, service, registry, plugin_ids):
    """Project three preceding months without sending historical register rows to the UI."""
    previews = {identifier: [] for identifier in plugin_ids}
    months = [shift_month(data["month"], offset) for offset in (-3, -2, -1)]
    months = [month for month in months if month >= "1900-01"]
    if not months:
        return previews
    for period in service.workspace_periods(workspace, months[0], len(months)):
        snapshot = build_snapshot(workspace, {**period, "currency": data["currency"]})
        for result in registry.insights(snapshot, plugin_ids=plugin_ids):
            for item in result.insights:
                if item.calendar is not None:
                    previews[result.plugin_id].append({
                        "month": snapshot.month,
                        "inflows": [day.inflow for day in item.calendar.days],
                        "outflows": [day.outflow for day in item.calendar.days],
                    })
    return previews
