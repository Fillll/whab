"""The optional compact read is limited to simple, bounded category reports."""

from types import SimpleNamespace

import pytest

from whab.domain.errors import StoreError
from whab.plugins import SpendingCategory, SpendingMonth
from whab.services.ledger import MAX_REGISTER_ACCOUNTS, InsightRangeTooLarge, LedgerService
from whab.services.transaction_tags import Selection

BOUNDS = ("2040-02-01", "2040-02-29")


def summary(**overrides):
    return {
        "workspace": "personal", "currency": "USD", "accountIds": ["wallet"],
        "categories": [{"id": "food", "parentId": "kitchen", "kind": "expense"}],
        "total": 2, "amounts": [["2040-02", "food", -50], ["2040-02", None, 40]], **overrides,
    }


def report(storage, **options):
    args = {"date_bounds": BOUNDS, "include_off_budget": True, **options}
    return LedgerService(storage).insight_spending("personal", "2040-02", "2040-02", "USD", **args)


def test_exact_bounds_sparse_exclusions_and_host_selection():
    def read(*args):
        assert args == ("personal", *BOUNDS, "USD", ("wallet",), {"ids": ["x"], "exclude": True}, 30_000)
        return summary()

    storage = SimpleNamespace(category_spending_totals=read)
    actual = report(storage, group_ids=["kitchen"], account_ids=["wallet"], tag_selection=Selection({"x"}, True))
    assert actual == (SpendingMonth("2040-02", 0, (SpendingCategory("food", -50),)),)


@pytest.mark.parametrize("change", [
    {"workspace": "demo"}, {"currency": "EUR"}, {"total": 1}, {"total": True}, {"total": 30_001},
    {"total": -1}, {"total": 30_002}, {"accountIds": []}, {"accountIds": ["wallet", "wallet"]},
    {"categories": None}, {"categories": [{"id": "food", "kind": "expense", "parentId": ""}]},
    {"categories": [{"id": "food", "parentId": "kitchen", "kind": "income"}]},
    {"amounts": [["2040-03", "food", 2]]}, {"amounts": [["2040-02", None, -1]]},
    {"amounts": [["2040-02", "food", True]]}, {"amounts": [["2040-02", "food", 1.5]]},
    {"amounts": [["2040-02", "food", 5], ["2040-02", "food", 4]]},
    {"amounts": [["2040-02", "missing", 5]]}, {"amounts": [["2040-02", "food"]]},
])
def test_invalid_projection_never_broadens_read(change):
    storage = SimpleNamespace(category_spending_totals=lambda *_: summary(**change),
                              transaction_register_page=lambda *_: pytest.fail("Retried invalid results"))
    with pytest.raises(StoreError, match="invalid category spending totals"):
        report(storage)


def test_failed_or_over_limit_read_is_final():
    def failed(*_):
        raise StoreError("Fictional read failed.")

    storage = SimpleNamespace(category_spending_totals=failed,
                              transaction_register_page=lambda *_: pytest.fail("Retried failed read"))
    with pytest.raises(StoreError, match="Fictional read failed"):
        report(storage)
    storage.category_spending_totals = lambda *_: {"total": 30_001}
    with pytest.raises(InsightRangeTooLarge, match="30,000"):
        report(storage)


def test_callbacks_contributors_and_nonstandard_selections_stay_on_register(store, monkeypatch):
    def unexpected(*_):
        pytest.fail("This reader needs the ordinary register.")

    monkeypatch.setattr(store, "category_spending_totals", unexpected)
    ledger = LedgerService(store)
    wallet = ledger.add_account("personal", {"name": "Practice", "type": "depository", "balance": 0})
    identifier = ledger.add_transaction("personal", {"accountId": wallet, "date": BOUNDS[0],
                                                    "merchant": "Book shop", "amount": 90, "categoryId": None})
    seen = []
    report(store, on_activity=lambda row: seen.append(row["id"]))
    report(store, on_expense=lambda row, amount: seen.append((row["id"], amount)))
    assert seen == [identifier, (identifier, 90)]
    assert report(store, include_contributors=True)[0].contributors[0].payee == "Book shop"
    assert report(store, include_off_budget=False)[0].uncategorized_cents == 90
    assert report(store, date_bounds=None)[0].uncategorized_cents == 90
    assert report(store, tag_selection=SimpleNamespace(matches=lambda row: False))[0].uncategorized_cents == 0
    assert report(store, tag_selection=Selection({str(i) for i in range(30_001)}, True))[0].uncategorized_cents == 90
    with pytest.raises(StoreError, match="account is unavailable"):
        report(store, account_ids=[str(i) for i in range(MAX_REGISTER_ACCOUNTS + 1)])


@pytest.mark.parametrize("change", [
    {"workspace": "demo"}, {"currency": "EUR"}, {"month": "2040-03"}, {"toReview": False}, {"toReview": -1},
])
def test_report_metadata_must_match_the_requested_scope(change):
    response = {"workspace": "personal", "month": "2040-02", "currency": "USD", "toReview": 0,
                "accounts": [], "categories": [], "categoryGroups": [], "currencies": ["USD"], **change}
    service = LedgerService(SimpleNamespace(category_report_metadata=lambda *_: response))
    with pytest.raises(StoreError, match="invalid category report metadata"):
        service.category_report_metadata("personal", "2040-02", "USD", None)
    assert service.category_report_metadata("personal", "2040-02", "USD", Selection({str(i) for i in range(30_001)})) is None
