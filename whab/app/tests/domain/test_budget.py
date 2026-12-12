"""Budget projections operate on plain records without opening SQLite or HTTP."""

from copy import deepcopy

import pytest

from whab.domain.budget import (
    calculate_workspace,
    ensure_assignment_allowed,
    register_activity,
    select_currency,
)
from whab.domain.errors import StoreError
from whab.domain.money import MAX_SAFE_INTEGER


@pytest.fixture
def state():
    return {
        "budgetStartMonth": "2026-08",
        "accounts": {
            "cash": {"id": "cash", "type": "depository", "balance": 100000, "stale": False}
        },
        "categories": {
            "groceries": {
                "id": "groceries",
                "name": "Groceries",
                "group": "Everyday",
                "target": 20000,
            }
        },
        "transactions": {},
        "budget": {},
    }


def transaction(transaction_id, date, amount, *, pending=False, transfer=False):
    return {
        "id": transaction_id,
        "accountId": "cash",
        "date": date,
        "merchant": "Fixture grocer",
        "amount": amount,
        "categoryId": "groceries",
        "pending": pending,
        "reviewed": False,
        "source": "manual",
        "note": "",
        "isTransfer": transfer,
        "categoryEdited": False,
    }


def test_month_activity_matches_projection_without_historical_balances(state):
    state["transactions"] = {
        "history": transaction("history", "2026-08-20", 75000),
        "pending": transaction("pending", "2026-09-02", 500, pending=True),
        "transfer": transaction("transfer", "2026-09-03", 4000, transfer=True),
        "groceries": transaction("groceries", "2026-09-04", 1200),
        "refund": transaction("refund", "2026-09-05", -99),
        "income": {**transaction("income", "2026-09-06", -3500), "categoryId": None},
    }
    view = calculate_workspace(state, "2026-09")
    totals = register_activity(view, "2026-09")
    assert totals == {"income": 3500, "spent": 1101}
    assert totals == {key: view["summary"][key] for key in totals}
    view["transactions"].append(transaction("overflow", "2026-09-30", MAX_SAFE_INTEGER))
    with pytest.raises(StoreError, match="supported range"):
        register_activity(view, "2026-09")


def test_rollover_and_refund_preserve_money_without_mutating_state(state):
    state["budget"] = {"2026-08": {"groceries": 20000}, "2026-09": {"groceries": 10000}}
    state["transactions"] = {
        "purchase": transaction("purchase", "2026-08-10", 7000),
        "refund": transaction("refund", "2026-09-10", -500),
    }
    state["accounts"]["cash"]["balance"] = 93500
    before = deepcopy(state)
    view = calculate_workspace(state, "2026-09")
    category = view["budget"][0]
    assert (category["carryover"], category["spent"], category["available"]) == (13000, -500, 23500)
    assert view["summary"]["readyToAssign"] == 70000
    assert "categoryEdited" not in view["transactions"][0]
    assert state == before


def test_history_pending_and_transfers_do_not_consume_new_envelopes(state):
    state["budgetStartMonth"] = "2026-10"
    state["budget"] = {"2026-10": {"groceries": 20000}}
    state["transactions"] = {
        "history": transaction("history", "2024-11-01", 800000),
        "pending": transaction("pending", "2026-10-01", 6425, pending=True),
        "transfer": transaction("transfer", "2026-10-02", 6000, transfer=True),
    }
    view = calculate_workspace(state, "2026-10")
    assert view["budget"][0]["available"] == 20000
    assert view["summary"]["spent"] == 0
    assert view["summary"]["readyToAssign"] == 86000
    assert view["summary"]["fundingCapacity"] == 80000
    assert calculate_workspace(state, "2024-11")["summary"]["spent"] == 800000
    with pytest.raises(StoreError, match="before the budget start"):
        ensure_assignment_allowed(state, "groceries", "2024-11", 100, "2026-10")


def test_stale_cash_card_debt_and_negative_envelopes_do_not_invent_funding(state):
    state["accounts"]["old"] = {"id": "old", "type": "depository", "balance": 50000, "stale": True}
    state["accounts"]["card"] = {"id": "card", "type": "credit", "balance": 20000}
    state["categories"]["fun"] = {"id": "fun", "name": "Fun", "group": "Life", "target": 0}
    state["budget"] = {"2026-10": {"groceries": 10000}}
    spent = transaction("expense", "2026-10-01", 5000)
    spent["categoryId"] = "fun"
    state["transactions"]["expense"] = spent
    view = calculate_workspace(state, "2026-10")
    assert view["summary"]["available"] == 5000
    assert view["summary"]["readyToAssign"] == 75000
    assert view["summary"]["fundingCapacity"] == 70000
    state["accounts"]["card"]["balanceUnknown"] = True
    assert calculate_workspace(state, "2026-10")["summary"]["fundingCapacity"] == 0


def test_future_assignments_are_reserved_but_deficit_reductions_are_allowed(state):
    state["budget"] = {"2026-10": {"groceries": 20000}, "2026-11": {"groceries": 30000}}
    with pytest.raises(StoreError, match="exceeds available money"):
        ensure_assignment_allowed(state, "groceries", "2026-10", 85000, "2026-10")
    state["accounts"]["cash"]["balance"] = 0
    ensure_assignment_allowed(state, "groceries", "2026-10", 0, "2026-10")


def test_previous_overspending_is_outstanding_category_debt_entering_the_month(state):
    state["categories"].update({
        "fun": {"id": "fun", "name": "Fun", "group": "Life", "target": 0},
        "travel": {"id": "travel", "name": "Travel", "group": "Goals", "target": 0},
    })
    state["accounts"]["tracking"] = {
        "id": "tracking", "type": "investment", "balance": 50000,
    }
    state["budget"] = {
        "2026-07": {"groceries": 99999},
        "2026-08": {"groceries": 2000, "fun": 10000},
        "2026-09": {"groceries": 1000},
        "2026-10": {"groceries": 5000},
    }
    rows = [
        transaction("history", "2026-07-01", 99999),
        transaction("purchase", "2026-08-10", 6500),
        transaction("refund", "2026-09-10", -500),
        transaction("pending", "2026-09-15", 99999, pending=True),
        transaction("transfer", "2026-09-16", 99999, transfer=True),
        {**transaction("deleted", "2026-09-17", 99999), "deleted": True},
        {**transaction("tracking", "2026-09-18", 99999), "accountId": "tracking"},
        {**transaction("trip", "2026-08-20", 4000), "categoryId": "travel"},
        {**transaction("trip-refund", "2026-09-20", -1000), "categoryId": "travel"},
        transaction("current-spend", "2026-10-01", 9000),
        transaction("current-refund", "2026-10-02", -800),
    ]
    state["transactions"] = {row["id"]: row for row in rows}
    before = deepcopy(state)
    view = calculate_workspace(state, "2026-10")
    assert view["summary"]["previousOverspending"] == 6000
    assert {row["categoryId"]: row["carryover"] for row in view["budget"]} == {
        "groceries": -3000, "fun": 10000, "travel": -3000,
    }
    # The monthly display preserves its allocation identity. Independent cash
    # capacity reserves positive envelopes without offsetting category debt.
    assert view["summary"]["readyToAssign"] == 99200
    assert view["summary"]["fundingCapacity"] == 90000
    assert view["summary"]["spent"] == 8200
    assert calculate_workspace(state, "2026-09")["summary"]["previousOverspending"] == 8500
    assert calculate_workspace(state, "2026-08")["summary"]["previousOverspending"] == 0
    assert calculate_workspace(state, "2026-07")["summary"]["previousOverspending"] == 0
    assert state == before


def test_next_month_row_crosses_the_year_while_funding_protects_all_future_months(state):
    state["budget"] = {
        "2026-12": {"groceries": 2000},
        "2027-01": {"groceries": 3000},
        "2027-02": {"groceries": 4000},
    }
    december = calculate_workspace(state, "2026-12")
    assert december["summary"]["assignedNextMonth"] == 0
    assert december["summary"]["readyToAssign"] == 98000
    assert calculate_workspace(state, "2027-01")["summary"]["assignedNextMonth"] == 0
    assert calculate_workspace(state, "2027-02")["summary"]["assignedNextMonth"] == 0
    # Future category plans no longer count as an implicit transfer. Edits
    # still preserve the capacity of the affected later months.
    ensure_assignment_allowed(state, "groceries", "2026-12", 93000, "2026-12")
    with pytest.raises(StoreError, match="exceeds available money"):
        ensure_assignment_allowed(state, "groceries", "2026-12", 93001, "2026-12")


@pytest.mark.parametrize("month", ["1900-01", "2200-12"])
def test_monthly_section_totals_support_public_month_boundaries(state, month):
    view = calculate_workspace(state, month)
    assert view["summary"]["previousOverspending"] == 0
    assert view["summary"]["assignedNextMonth"] == 0


def test_next_month_summary_rejects_an_unsafe_aggregate(state):
    state["categories"]["fun"] = {"id": "fun", "name": "Fun", "group": "Life", "target": 0}
    state["budget"] = {"2026-10": {"groceries": MAX_SAFE_INTEGER, "fun": 1}}
    with pytest.raises(StoreError, match="totals exceed"):
        calculate_workspace(state, "2026-10")


@pytest.fixture
def multicurrency_state(state):
    """Three currencies with different precision and independently funded envelopes."""
    state["accounts"] = {}
    state["categories"] = {}
    state["budget"] = {"2026-08": {}, "2026-09": {}}
    fixtures = (
        ("USD", 100000, 20000, 20000, 10000, 7000, -500, 12000),
        ("EUR", 50000, 7000, 8000, 6000, 2000, 2500, 9000),
        ("JPY", 3000, 200, 400, 300, 100, 200, 1000),
    )
    for code, cash, debt, prior_budget, assigned, prior_spend, spent, income in fixtures:
        account_id = f"cash-{code}"
        category_id = f"groceries-{code}"
        state["accounts"][account_id] = {
            "id": account_id, "type": "depository", "balance": cash, "currency": code,
        }
        state["accounts"][f"card-{code}"] = {
            "id": f"card-{code}", "type": "credit", "balance": debt, "currency": code,
        }
        state["categories"][category_id] = {
            "id": category_id, "name": "Groceries", "group": "Everyday",
            "target": assigned, "currency": code,
        }
        state["budget"]["2026-08"][category_id] = prior_budget
        state["budget"]["2026-09"][category_id] = assigned
        for label, date, amount, category in (
            ("prior", "2026-08-10", prior_spend, category_id),
            ("spend", "2026-09-10", spent, category_id),
            ("income", "2026-09-15", -income, None),
        ):
            key = f"{label}-{code}"
            row = transaction(key, date, amount)
            row.update(accountId=account_id, categoryId=category)
            state["transactions"][key] = row
    return state


def test_multiple_currencies_keep_cash_debt_income_and_rollover_separate(multicurrency_state):
    before = deepcopy(multicurrency_state)
    view = calculate_workspace(multicurrency_state, "2026-09")
    assert view["currencies"] == ["EUR", "JPY", "USD"]
    assert view["summariesByCurrency"] == {
        "USD": {"income": 12000, "classifiedIncome": 0, "unclassifiedIncome": 12000, "openingFunding": 0, "transferFunding": 0, "spent": -500, "assigned": 10000,
                "available": 23500, "readyToAssign": 56500,
                "previousOverspending": 0, "balanceCarryover": 0, "assignedNextMonth": 0,
                "carriedIn": 54500, "carriedInUnassigned": 54500,
                "carriedInSetAside": 0, "fundingCapacity": 56500},
        "EUR": {"income": 9000, "classifiedIncome": 0, "unclassifiedIncome": 9000, "openingFunding": 0, "transferFunding": 0, "spent": 2500, "assigned": 6000,
                "available": 9500, "readyToAssign": 33500,
                "previousOverspending": 0, "balanceCarryover": 0, "assignedNextMonth": 0,
                "carriedIn": 30500, "carriedInUnassigned": 30500,
                "carriedInSetAside": 0, "fundingCapacity": 33500},
        "JPY": {"income": 1000, "classifiedIncome": 0, "unclassifiedIncome": 1000, "openingFunding": 0, "transferFunding": 0, "spent": 200, "assigned": 300,
                "available": 400, "readyToAssign": 2400,
                "previousOverspending": 0, "balanceCarryover": 0, "assignedNextMonth": 0,
                "carriedIn": 1700, "carriedInUnassigned": 1700,
                "carriedInSetAside": 0, "fundingCapacity": 2400},
    }
    assert view["summary"] == view["summariesByCurrency"]["USD"]
    by_currency = {row["currency"]: row for row in view["budget"]}
    assert {code: (row["carryover"], row["available"]) for code, row in by_currency.items()} == {
        "USD": (13000, 23500), "EUR": (6000, 9500), "JPY": (300, 400),
    }
    for code, income, spent in (("USD", 12000, -500), ("EUR", 9000, 2500), ("JPY", 1000, 200)):
        assert view["trendsByCurrency"][code][-1] == {
            "month": "2026-09", "income": income, "spent": spent, "openingFunding": 0, "transferFunding": 0,
        }
    assert multicurrency_state == before


def test_monthly_section_totals_keep_currencies_separate(multicurrency_state):
    multicurrency_state["budget"]["2026-08"]["groceries-EUR"] = 0
    multicurrency_state["budget"]["2026-08"]["groceries-JPY"] = 0
    multicurrency_state["budget"]["2026-10"] = {
        "groceries-USD": 30000, "groceries-EUR": 8000, "groceries-JPY": 500,
    }
    multicurrency_state["budget"]["2026-11"] = {"groceries-USD": 40000}
    view = calculate_workspace(multicurrency_state, "2026-09")
    assert {
        code: (row["previousOverspending"], row["assignedNextMonth"])
        for code, row in view["summariesByCurrency"].items()
    } == {"USD": (0, 0), "EUR": (2000, 0), "JPY": (100, 0)}


def test_later_transactions_reconstruct_only_their_own_currency_cash(multicurrency_state):
    view = calculate_workspace(multicurrency_state, "2026-08")
    assert {code: row["readyToAssign"] for code, row in view["summariesByCurrency"].items()} == {
        "USD": 54500, "EUR": 30500, "JPY": 1700,
    }


def test_unknown_credit_and_stale_cash_restrict_only_their_own_currency(multicurrency_state):
    multicurrency_state["accounts"]["card-EUR"]["balanceUnknown"] = True
    multicurrency_state["accounts"]["stale-USD"] = {
        "id": "stale-USD", "type": "depository", "balance": 999999,
        "stale": True, "currency": "USD",
    }
    view = calculate_workspace(multicurrency_state, "2026-09")
    assert {code: row["fundingCapacity"] for code, row in view["summariesByCurrency"].items()} == {
        "USD": 56500, "EUR": 0, "JPY": 2400,
    }


def test_assignment_reserves_only_future_assignments_in_the_same_currency(multicurrency_state):
    multicurrency_state["budget"]["2026-10"] = {
        "groceries-USD": 30000, "groceries-EUR": 900000, "groceries-JPY": 500,
    }
    # USD has 56,500 unassigned and reserves 30,000 for October: an increase
    # of 26,500 is funded, regardless of the separate EUR oversubscription.
    ensure_assignment_allowed(multicurrency_state, "groceries-USD", "2026-09", 36500, "2026-09")
    with pytest.raises(StoreError, match="exceeds available money"):
        ensure_assignment_allowed(multicurrency_state, "groceries-USD", "2026-09", 36501, "2026-09")
    ensure_assignment_allowed(multicurrency_state, "groceries-JPY", "2026-09", 2200, "2026-09")
    with pytest.raises(StoreError, match="exceeds available money"):
        ensure_assignment_allowed(multicurrency_state, "groceries-JPY", "2026-09", 2201, "2026-09")
    # A reduction remains allowed when that same currency is overallocated.
    ensure_assignment_allowed(multicurrency_state, "groceries-EUR", "2026-09", 0, "2026-09")


def test_account_and_category_currency_mismatch_is_rejected(multicurrency_state):
    multicurrency_state["transactions"]["spend-USD"]["categoryId"] = "groceries-EUR"
    with pytest.raises(StoreError, match="currency must match"):
        calculate_workspace(multicurrency_state, "2026-09")


@pytest.mark.parametrize(("code", "places"), [("USD", 2), ("EUR", 2), ("JPY", 0)])
def test_currency_selection_scopes_every_projection(multicurrency_state, code, places):
    view = calculate_workspace(multicurrency_state, "2026-09")
    before = deepcopy(view)
    selected = select_currency(view, code)
    assert register_activity(selected, "2026-09") == {
        key: selected["summary"][key] for key in ("spent", "income")
    }
    assert selected["currency"] == code
    assert selected["currencyMinorUnits"] == places
    assert {row["id"] for row in selected["accounts"]} == {f"cash-{code}", f"card-{code}"}
    assert {row["id"] for row in selected["categories"]} == {f"groceries-{code}"}
    assert {row["id"] for row in selected["transactions"]} == {f"spend-{code}", f"income-{code}"}
    assert {row["categoryId"] for row in selected["budget"]} == {f"groceries-{code}"}
    assert [row["id"] for group in selected["categoryGroups"] for row in group["children"]] == [
        f"groceries-{code}"
    ]
    assert selected["summary"] == view["summariesByCurrency"][code]
    assert selected["trend"] == view["trendsByCurrency"][code]
    assert view == before


def test_currency_without_records_has_an_empty_projection(multicurrency_state):
    view = select_currency(calculate_workspace(multicurrency_state, "2026-09"), "KWD")
    assert view["currency"] == "KWD"
    assert view["currencyMinorUnits"] == 3
    assert "KWD" in view["currencies"]
    assert all(view[key] == [] for key in ("accounts", "categories", "categoryGroups",
                                         "transactions", "budget"))
    assert set(view["summary"].values()) == {0}
    assert view["summary"]["previousOverspending"] == view["summary"]["assignedNextMonth"] == 0
    assert view["trend"] == [
        {"month": month, "income": 0, "spent": 0, "openingFunding": 0, "transferFunding": 0}
        for month in ("2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09")
    ]


def test_select_currency_rejects_invalid_currency(multicurrency_state):
    with pytest.raises(StoreError, match="ISO 4217"):
        select_currency(calculate_workspace(multicurrency_state, "2026-09"), "ZZZ")


def test_category_projection_reads_history_independently_of_category_count(state, monkeypatch):
    """Guard the large-ledger bottleneck without a machine-dependent time limit."""
    from whab.domain import budget

    reads = 0

    class CountedTransaction(dict):
        def __getitem__(self, key):
            nonlocal reads
            reads += key == "categoryId"
            return super().__getitem__(key)

    public_transaction = budget.public_transaction
    monkeypatch.setattr(budget, "public_transaction", lambda row, **kwargs: CountedTransaction(public_transaction(row, **kwargs)))
    state["categories"] = {
        f"category-{index}": {
            "id": f"category-{index}", "name": f"Category {index}", "group": "Everyday", "target": 0,
        }
        for index in range(100)
    }
    state["budget"] = {
        "2026-08": dict.fromkeys(state["categories"], 500),
        "2026-09": dict.fromkeys(state["categories"], 200),
    }
    state["transactions"] = {
        f"{category}-{label}": {
            **transaction(f"{category}-{label}", date, amount), "categoryId": category,
        }
        for category in state["categories"]
        for label, date, amount in (
            ("purchase", "2026-08-01", 100),
            ("refund", "2026-08-02", -20),
            ("current", "2026-09-01", 30),
        )
    }
    view = calculate_workspace(state, "2026-09")
    assert len(view["budget"]) == 100
    assert all((row["carryover"], row["spent"], row["available"]) == (420, 30, 590)
               for row in view["budget"])
    assert reads < 12 * len(state["transactions"])


@pytest.mark.parametrize("opening, expected", [(False, 17200), (True, 17000)])
def test_account_boundary_reads_each_later_transaction_once(state, opening, expected):
    """Multiple account snapshots must not multiply reconstruction work."""
    from whab.domain.budget import _net_account_funds

    reads = 0

    class CountedTransaction(dict):
        def __getitem__(self, key):
            nonlocal reads
            reads += key == "accountId"
            return super().__getitem__(key)

    state["accounts"] = {
        "cash": {"id": "cash", "type": "depository", "balance": 10000},
        "savings": {"id": "savings", "type": "depository", "balance": 5000},
        "card": {"id": "card", "type": "credit", "balance": 3000},
        "stale": {"id": "stale", "type": "depository", "balance": 99999, "stale": True},
        "unknown": {"id": "unknown", "type": "depository", "balance": 99999, "balanceUnknown": True},
        "off-budget": {"id": "off-budget", "type": "investment", "balance": 99999},
    }
    rows = [
        {**transaction("purchase", "2026-10-01", 1000), "accountId": "cash"},
        {**transaction("savings", "2026-10-02", 2000), "accountId": "savings"},
        {**transaction("card", "2026-10-03", 2200), "accountId": "card"},
        {**transaction("current", "2026-09-01", -200), "accountId": "cash"},
        transaction("past", "2026-08-01", 99999),
        transaction("pending", "2026-10-01", 99999, pending=True),
        {**transaction("deleted", "2026-10-01", 99999), "deleted": True},
        {**transaction("stale", "2026-10-01", 99999), "accountId": "stale"},
        {**transaction("unknown", "2026-10-01", 99999), "accountId": "unknown"},
        {**transaction("tracking", "2026-10-01", 99999), "accountId": "off-budget"},
    ]
    state["transactions"] = {row["id"]: CountedTransaction(row) for row in rows}
    assert _net_account_funds(state, "2026-09", "USD", opening=opening) == expected
    assert reads <= len(rows)


def test_projection_validates_category_records_independently_of_history_size(state, monkeypatch):
    from whab.domain import categories

    validations = []
    validate = categories.validate_child_category

    def counted_validation(category):
        validations.append(category["id"])
        return validate(category)

    monkeypatch.setattr(categories, "validate_child_category", counted_validation)
    state["transactions"] = {
        f"history-{index}": transaction(f"history-{index}", "2026-08-01", 10)
        for index in range(1000)
    }
    state["budget"] = {"2026-08": {"groceries": 20000}, "2026-09": {"groceries": 5000}}
    view = calculate_workspace(state, "2026-09")
    assert view["budget"][0]["carryover"] == 10000
    assert view["budget"][0]["available"] == 15000
    assert len(validations) <= 3 * len(state["categories"])


def test_only_selected_month_rows_become_public_transactions_in_stable_order(state, monkeypatch):
    from whab.domain import budget

    projected = []
    public_transaction = budget.public_transaction

    def selected_transaction(row, **kwargs):
        assert row["date"].startswith("2026-09")
        projected.append(row["id"])
        return public_transaction(row, **kwargs)

    monkeypatch.setattr(budget, "public_transaction", selected_transaction)
    state["transactions"] = {
        row["id"]: row for row in (
            transaction("past", "2026-08-01", 100),
            transaction("a", "2026-09-10", 20),
            transaction("future", "2026-10-01", 100),
            transaction("z", "2026-09-10", 30, pending=True),
            transaction("later", "2026-09-11", 40, transfer=True),
            {**transaction("deleted", "2026-09-12", 999), "deleted": True},
        )
    }
    before = deepcopy(state)
    view = calculate_workspace(state, "2026-09")
    assert set(projected) == {"a", "z", "later"}
    assert [row["id"] for row in view["transactions"]] == ["later", "z", "a"]
    assert view["summary"]["spent"] == 20
    assert state == before


def test_optional_transaction_fields_still_use_public_defaults(state):
    state["transactions"] = {"income": {
        "id": "income", "accountId": "cash", "date": "2026-09-01", "amount": -1000,
        "pending": False,
    }}
    view = calculate_workspace(state, "2026-09")
    assert view["summary"]["income"] == 1000
    row = view["transactions"][0]
    assert all(row[key] is None for key in (
        "merchant", "merchantLogo", "categoryId", "reviewed", "source", "note", "isTransfer", "inferredTransfer",
    ))


@pytest.mark.parametrize("category_id", ["missing", "category-group:parent", [], 123])
@pytest.mark.parametrize("deleted", [False, True])
def test_projection_preserves_invalid_transaction_category_errors(state, category_id, deleted):
    state["transactions"] = {"invalid": {
        **transaction("invalid", "2026-08-01", 100), "categoryId": category_id, "deleted": deleted,
    }}
    with pytest.raises(StoreError, match="Category not found. Only child categories can be assigned."):
        calculate_workspace(state, "2026-09")


@pytest.mark.parametrize("category_id", ["missing", "category-group:parent", 123])
def test_projection_preserves_invalid_assignment_category_errors(state, category_id):
    state["budget"] = {"2026-08": {category_id: 100}}
    with pytest.raises(StoreError, match="Category not found. Only child categories can be assigned."):
        calculate_workspace(state, "2026-09")
