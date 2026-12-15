"""The plugin pools each payer and nets only matching costs before balancing."""

from whab_plugin_cash_flow import insights

from whab.plugins import BudgetSnapshot, CashFlowLine, CategorySnapshot


def chart(*activity):
    food = CategorySnapshot("food", "Groceries", "Home", 0, 0, 0)
    snapshot = BudgetSnapshot("demo", "2026-01", (), (food,), (), "EUR",
                              cash_activity=tuple(CashFlowLine(*row) for row in activity))
    result, = insights(snapshot)
    assert result.cash_flow.currency == "EUR"
    return [(row.kind, row.key, row.amount_cents) for row in result.cash_flow.lines]


def test_two_sources_refunds_and_category_exclusions_preserve_balance():
    assert chart(("income", "Oak", 850), ("income", "Fir", 600), ("income", "Oak", -250),
                 ("expense", "food", 800), ("expense", "food", -100), ("excluded", None, 400)) == [
        ("expense", "food", 700), ("income", "Fir", 600), ("income", "Oak", 600),
        ("excluded", None, 400), ("surplus", None, 100),
    ]
    assert chart(("income", "Oak", -50), ("expense", "food", -100), ("excluded", None, -20),
                 ("expense", None, 120)) == [
        ("expense", None, 120), ("refund", "food", 100), ("reversal", "Oak", 50),
        ("excluded_refund", None, 20), ("shortfall", None, 50),
    ]


def test_empty_offsetting_and_no_income_periods():
    assert chart() == chart(("expense", None, 550), ("expense", None, -550)) == []
    assert chart(("expense", None, 1)) == [("expense", None, 1), ("shortfall", None, 1)]
    assert chart(("income", "", 550), ("expense", None, 550)) == [
        ("expense", None, 550), ("income", "", 550),
    ]
