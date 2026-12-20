"""Register column selections use saved facts and complete scoped data."""

from types import SimpleNamespace

import pytest
from starlette.datastructures import QueryParams

from whab.domain.categories import category_group_id
from whab.domain.errors import StoreError
from whab.services.ledger import LedgerService
from whab.web.transaction_filters import register_columns


def columns(params, currency="USD", receipts=None):
    return register_columns(QueryParams(params), currency, receipts, "personal")


@pytest.mark.parametrize("query", [
    "tx_min=1.001", "tx_max=1e3", "tx_min=", "tx_max=nan", "tx_min=0&tx_max=-1",
    "tx_min=2&tx_min=1", "tx_no_categories=1&tx_uncategorized=1", "tx_no_payees=1&tx_payee=Cafe",
    "tx_payee=A&tx_except_payee=B", "tx_except_payee=A&tx_no_payees=1",
    "tx_no_categories=no", "tx_uncategorized=0", "tx_group=", "tx_category=%20",
    "tx_receipt=maybe", "tx_receipt=yes", "tx_memo=" + "m" * 1001,
    "tx_payee=" + "p" * 4097, "&".join("tx_payee=Shop" for _ in range(129)),
], ids=lambda query: query[:36])
def test_invalid_selections_fail_instead_of_using_a_broader_query(query):
    with pytest.raises(StoreError):
        columns(query)


def test_scoped_signed_money_and_query_boundaries():
    assert columns("sort=tags:asc") is None
    assert columns("tx_min=-1.09&tx_max=0").minimum == -109
    assert columns("tx_min=0&tx_max=1.01").maximum == 101
    assert columns("tx_min=-109", "JPY").minimum == -109
    with pytest.raises(StoreError):
        columns("tx_max=1.0", "JPY")
    assert len(columns([("tx_payee", str(index)) for index in range(128)]).payees) == 128
    assert columns("tx_receipt=yes", receipts=SimpleNamespace(
        supported=True, index=lambda ws: {"transactionIds": [ws]}
    )).receipt_ids == {"personal"}


def test_whole_group_uses_one_key_even_with_more_children_than_the_worker_limit():
    group = category_group_id("Fictional school")
    categories = [{"id": f"club-{i}", "group": "Fictional school"} for i in range(200)]
    rows = [{"categoryId": item["id"], "merchant": "Club"} for item in categories] + [{"categoryId": None, "merchant": "School"}]
    assert columns({"tx_group": group}).select(rows, categories) == rows[:-1]
    assert columns("tx_group=gone").select(rows, categories) == []
    assert columns("tx_category=gone").select(rows, categories) == []
    assert columns("tx_no_categories=1").select(rows, categories) == []
    assert columns("tx_no_payees=1").select(rows, categories) == []
    assert columns("tx_uncategorized=1").select(rows, categories) == rows[-1:]


def test_full_register_applies_intersection_before_page_count_and_offset(store):
    service = LedgerService(store)
    account = service.add_account("personal", {"name": "Garden", "type": "depository", "balance": 100000})
    another = service.add_account("personal", {"name": "Meadow", "type": "depository", "balance": 100000})
    first = service.add_category("personal", {"group": "Practice one", "name": "Books", "target": 0})
    second = service.add_category("personal", {"group": "Practice two", "name": "Books", "target": 0})
    ids = []
    for i in range(135):
        ids.append(service.add_transaction("personal", {
            "accountId": account if i != 1 else another, "date": "2026-12-02",
            "merchant": "Cafe" if i % 2 else "Bakery", "note": "On STRASSE" if i != 4 else "Station",
            "categoryId": [first, second, None][i % 3], "amount": 100 + i,
        }))
    before = store.export_budget("personal")
    query = [("tx_group", category_group_id("Practice one")), ("tx_uncategorized", "1"),
             ("tx_payee", "Cafe"), ("tx_payee", "Bakery"), ("tx_memo", "Straße"),
             ("tx_min", "-2.34"), ("tx_max", "-2.21")]
    result = service.transaction_page("personal", None, "USD", account, start_date="2026-12-02",
                                      end_date="2026-12-02", columns=columns(query),
                                      page_size=3, page=2, sort=["amount:asc"], search="On", review="needs-review")
    expected = [ids[i] for i in range(134, 120, -1) if i % 3 != 1]
    assert [row["id"] for row in result["transactions"]] == expected[3:6]
    assert result["transactionPage"]["total"] == 134
    assert result["transactionPage"]["count"] == len(expected)
    assert store.export_budget("personal") == before

def test_payee_chooser_requires_same_budget_as_the_register(tmp_path):
    from tests.web.test_household import household_fixture, sign_in_editor

    with household_fixture(tmp_path, SimpleNamespace()) as (app, local, household, path, other):
        service = app.state.ledger_service
        wallet = service.add_account("personal", {"name": "Garden", "type": "depository", "balance": 1000})
        service.add_transaction("personal", {"accountId": wallet, "date": "2026-12-20", "merchant": "Garden shop",
                                             "amount": 250, "categoryId": None})
        url = path + "/transactions/2026-12?tx_receipt=no&sort=tags:asc"
        headers = {"X-WHAB-Transactions-Fragment": "payees"}
        assert local.get(url, headers=headers).json() == {"payees": ["Garden shop"]}
        denied = household.get(url, headers=headers, follow_redirects=False)
        assert denied.status_code != 200 and "Garden shop" not in denied.text
        sign_in_editor(household)
        assert household.get(url, headers=headers).json() == {"payees": ["Garden shop"]}
        assert 'data-merchant="Garden shop"' in household.get(url).text
        for base in (f"/budgets/{other}", "/budgets/demo"):
            denied = household.get(url.replace(path, base), headers=headers, follow_redirects=False)
            assert denied.status_code != 200 and "Garden shop" not in denied.text
