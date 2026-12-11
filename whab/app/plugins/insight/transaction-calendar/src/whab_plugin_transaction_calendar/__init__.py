"""Day-level cash flow from the selected budget, month and currency."""

from calendar import monthrange

from whab.plugins import (
    BudgetSnapshot,
    CalendarDay,
    Capability,
    Insight,
    Plugin,
    PluginContract,
    TransactionCalendar,
)


def insights(snapshot: BudgetSnapshot) -> tuple[Insight, ...]:
    accounts = {account.id for account in snapshot.accounts if account.on_budget}
    excluded = {category.id for category in snapshot.categories if category.kind in {"transfer", "opening_balance"}}
    length = monthrange(int(snapshot.month[:4]), int(snapshot.month[5:]))[1]
    buckets = [[] for _ in range(length)]
    for row in snapshot.transactions:
        if row.account_id in accounts and not row.pending and not row.is_transfer and row.category_id not in excluded:
            buckets[int(row.date[-2:]) - 1].append(row)

    days = []
    for rows in buckets:
        rows.sort(key=lambda row: (-abs(row.amount_cents), row.id))
        days.append(CalendarDay(
            inflow=-sum(min(0, row.amount_cents) for row in rows),
            outflow=sum(max(0, row.amount_cents) for row in rows),
            transactions=tuple(row.id for row in rows),
        ))
    calendar = TransactionCalendar(snapshot.currency, snapshot.month, tuple(days))
    return (Insight("Transaction calendar", "", calendar=calendar),)


plugin = Plugin(
    id="transaction-calendar", display_name="Transaction calendar", insights=insights,
    contract=PluginContract(provides=(Capability("reporting.insights", 5, "additive"),), lifecycle="live"),
)
