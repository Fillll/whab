"""Calendar arithmetic and inclusion rules on a fictional multi-account budget."""

from dataclasses import replace

from whab_plugin_transaction_calendar import insights

from whab.plugins import (
    AccountSnapshot,
    BudgetSnapshot,
    CalendarDay,
    CategorySnapshot,
    TransactionSnapshot,
)


def test_daily_gross_flows_filter_scope_and_rank_every_contributor():
    wallet = AccountSnapshot("wallet", "Wallet", "depository", "checking", 0)
    travel = replace(wallet, id="travel", on_budget=False)
    food = CategorySnapshot("food", "Food", "Household", 0, 0, 0)
    transfer = replace(food, id="xfer", kind="transfer")
    opening = replace(food, id="opening", kind="opening_balance")
    expense = TransactionSnapshot("market", "2024-02-29", "Market", 650, "wallet", "food")
    rows = (expense, replace(expense, id="refund", amount_cents=-450),
            replace(expense, id="uncategorized", amount_cents=50, category_id=None),
            replace(expense, id="prior-day", date="2024-02-01", amount_cents=-1000),
            replace(expense, id="pending", pending=True), replace(expense, id="void-transfer", is_transfer=True),
            replace(expense, id="transfer", category_id="xfer"), replace(expense, id="start", category_id="opening"),
            replace(expense, id="off-budget", account_id="travel"))
    snapshot = BudgetSnapshot("personal", "2024-02", (wallet, travel), (food, transfer, opening), rows, currency="EUR")
    calendar = insights(snapshot)[0].calendar
    assert (calendar.month, calendar.currency, len(calendar.days)) == ("2024-02", "EUR", 29)
    assert calendar.days[0] == CalendarDay(1000, 0, ("prior-day",))
    assert calendar.days[-1] == CalendarDay(450, 700, ("market", "refund", "uncategorized"))
    assert calendar.days[1:-1] == (CalendarDay(0, 0, ()),) * 27
    assert len(insights(replace(snapshot, month="2025-02", transactions=()))[0].calendar.days) == 28
