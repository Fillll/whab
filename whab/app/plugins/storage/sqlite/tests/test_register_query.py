"""The old public register stays the oracle for every optimized selection."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from starlette.datastructures import QueryParams
from whab_plugin_sqlite import Store
from whab_plugin_sqlite.register_query import order_by

from whab.domain.categories import category_group_id
from whab.domain.errors import StoreError
from whab.services.ledger import LedgerService
from whab.services.transaction_tags import Selection, TagIndex
from whab.web.transaction_filters import register_columns


def populate(store):
    store.db.executemany(
        "INSERT INTO accounts(workspace,id,name,institution,type,balance,source,currency)"
        " VALUES(?,?,?,'Practice','depository',0,'manual',?)",
        [("personal", "a", "Straße", "USD"), ("personal", "b", "STRASSE", "USD"),
         ("personal", "c", "Alder", "USD"), ("personal", "e", "Euro", "EUR"),
         ("demo", "a", "Separate", "USD")],
    )
    store.db.executemany(
        "INSERT INTO categories(workspace,id,name,group_name,target) VALUES('personal',?,?,?,0)",
        [("books-a", "Books", "École"), ("books-b", "Books", "Hobbies"), ("bus", "Bus", "École")],
    )
    store.db.executemany(
        "INSERT INTO transactions(workspace,id,account_id,date,merchant,amount,category_id,pending,reviewed,note,"
        "deleted,source) VALUES(?,?,?,?,?,?,?,?,?,?,?,'manual')",
        [("personal", f"item-{i:03}", "abce"[i % 4], f"2026-10-{1 + i % 3:02}",
          ("Straße", "STRASSE", "50%_sale", "Café", "東京", "", "Market 'or'")[i % 7],
          (i % 9 - 4) * 100, ("books-a", "books-b", None, "bus", None)[i % 5],
          i % 6 == 0, i % 6 == 1, "Blue_50%" if i % 2 else "groß", i % 17 == 0) for i in range(160)]
        + [("demo", "item-002", "a", "2026-10-03", "Sample only", 1, None, 0, 0, "", 0),
           ("personal", "hidden", "a", "2026-10-03", "Deleted only", 1, None, 0, 0, "", 1)],
    )


@pytest.fixture
def queries(store):
    populate(store)
    legacy = SimpleNamespace(accounts=store.accounts, transaction_register=store.transaction_register,
                             transaction_register_filtered=store.transaction_register_filtered)
    return LedgerService(store, revision="test"), LedgerService(legacy, revision="test")


def columns(query):
    receipts = SimpleNamespace(supported=True, index=lambda ws: {
        "transactionIds": [f"item-{i:03}" for i in range(1, 160, 3)],
    })
    return register_columns(QueryParams(query), "USD", receipts, "personal")


def tags():
    return TagIndex({"tags": [{"id": key, "name": name} for key, name in [
        ("a", "A"), ("aa", "A!"), ("b", "Café"), ("s", "Straße")]],
        "members": {f"item-{i:03}": (["a"], ["b", "a"], ["a", "b"], ["aa"], ["s"], [])[i % 6]
                    for i in range(140)}}, {"item-001", "item-013", "item-152"}, True)


@pytest.mark.parametrize("ordering", [
    [f"{field}:{direction}", "amount:asc" if field != "amount" else "tags:desc"]
    for field in ("date", "amount", "merchant", "category", "account", "reviewed", "note", "tags", "currency")
    for direction in ("asc", "desc")
] + [["reviewed:desc", "tags:asc", "merchant:desc", "category:asc", "date:asc", "amount:desc"]])
def test_every_priority_preserves_complete_paged_results(queries, ordering):
    fast, legacy = queries
    for page in (1, 3, 6, 10000):
        args = {"page": page, "page_size": 17, "sort": ordering, "tag_index": tags()}
        assert fast.transaction_page("personal", "2026-10", "USD", **args) == legacy.transaction_page(
            "personal", "2026-10", "USD", **args,
        )


@pytest.mark.parametrize("query", [
    {"tx_group": category_group_id("École")}, {"tx_group": "missing"}, {"tx_category": "books-b"},
    {"tx_uncategorized": 1}, {"tx_no_categories": 1}, {"tx_no_payees": 1},
    {"tx_min": "-2"}, {"tx_max": "0"}, {"tx_min": "0", "tx_max": "0"},
    {"tx_memo": "GROSS"}, {"tx_memo": "_50%"}, {"tx_payee": ""}, {"tx_except_payee": "Straße"},
    {"tx_receipt": "yes"}, {"tx_receipt": "no"},
    [("tx_payee", "STRASSE"), ("tx_payee", "Market 'or'"), ("tx_payee", "東京")],
    {"tx_group": category_group_id("École"), "tx_category": "books-b", "tx_uncategorized": 1,
     "tx_except_payee": "Café", "tx_receipt": "yes", "tx_min": "-4", "tx_memo": "blue"},
])
def test_filters_before_limit_scope_counts_and_sparse_tags(queries, query):
    fast, legacy = queries
    for extra in ({}, {"review": "needs-review", "sort": ["amount:desc"], "search": "blue"},
                  {"tag_selection": Selection({"item-002", "item-009"}, True), "tag_index": tags(),
                   "sort": ["tags:desc", "merchant:asc"], "account_ids": ["a", "b"], "end_date": "2026-10-02"},
                  {"tag_selection": Selection({"item-006", "item-008"}), "account_ids": []}):
        args = dict(page_size=4, page=3, columns=columns(query), **extra)
        assert fast.transaction_page("personal", None, "USD", **args) == legacy.transaction_page(
            "personal", None, "USD", **args,
        )


def test_rank_only_explicit_tag_candidates_after_exclusions(queries):
    fast, legacy = queries
    index = tags()
    included = index.select(QueryParams("tag=a&tag=subscription&exclude_tag=b"))
    assert not included.exclude and "item-152" in included.ids and "item-001" not in included.ids
    assert set(index.sort_ranks(included)) == included.ids
    assert index.sort_ranks(index.select(QueryParams("exclude_tag=b"))) == index.sort_ranks()
    assert index.sort_ranks(index.select(QueryParams("tag=a&untagged=1"))) == index.sort_ranks()
    args = dict(tag_index=index, tag_selection=included, sort=["tags:desc", "merchant:asc", "amount:desc"],
                columns=columns({"tx_min": "-3"}), page_size=5, page=2)
    actual = fast.transaction_page("personal", None, "USD", **args)
    assert actual["transactions"]
    assert actual == legacy.transaction_page("personal", None, "USD", **args)


def test_large_group_uses_bounded_query_parameters(queries, store):
    fast, legacy = queries
    store.db.executemany(
        "INSERT INTO categories(workspace,id,name,group_name,target) VALUES('personal',?,?,'École',0)",
        [(f"extra-{i}", f"Class {i}") for i in range(64)],
    )
    args = dict(columns=columns({"tx_group": category_group_id("École")}))
    expected = legacy.transaction_page("personal", None, "USD", **args)
    previous = store.db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 32)
    try:
        assert fast.transaction_page("personal", None, "USD", **args) == expected
    finally:
        store.db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, previous)


def test_payee_projection_stays_exact_and_never_loads_financial_rows(queries, store):
    fast, legacy = queries
    seen = []
    store.db.set_trace_callback(seen.append)
    for scope in ({}, {"account_id": "b"}, {"account_ids": ["c", "e"]}, {"account_ids": []},
                  {"start_date": "2026-10-02", "end_date": "2026-10-02"}, {"end_date": "2026-09-30"}):
        actual = fast.transaction_payees("personal", "2026-10", "USD", **scope)
        assert all("t.note" not in query and "t.amount" not in query for query in seen)
        assert actual == legacy.transaction_payees("personal", "2026-10", "USD", **scope)
        assert {"Deleted only", "Sample only"}.isdisjoint(actual)
        seen.clear()
    store.db.set_trace_callback(None)
    assert "Sample only" in fast.transaction_payees("demo", None, "USD")


def test_advanced_sql_only_materializes_requested_rows(queries, store, monkeypatch):
    fast, _ = queries
    monkeypatch.setattr(store, "transaction_register", lambda *_: pytest.fail("Full register"))
    observed = []

    def record(cursor, values):
        row = sqlite3.Row(cursor, values)
        if "accountId" in row.keys():
            observed.append(row["id"])
        return row

    store.db.row_factory = record
    page = fast.transaction_page("personal", None, "USD", sort=["tags:asc", "account:desc"],
                                 columns=columns({"tx_min": "-4"}), tag_index=tags(), page_size=4, page=2)
    assert observed == [row["id"] for row in page["transactions"]]
    assert len(observed) == 4 < page["transactionPage"]["count"]
    with pytest.raises(sqlite3.OperationalError):
        store.db.execute("SELECT whab_tag_rank('item-001')")


@pytest.mark.parametrize("order", [[("unknown", "asc")], [("date", "bad")], [("date", "asc"), ("date", "asc")]])
def test_no_untrusted_order_expressions(store, order):
    with pytest.raises(StoreError, match="ordering"), order_by(store.db, order, {}):
        pytest.fail("Unsafe order")


def test_aggregate_reuse_requires_same_scope_and_committed_snapshot(tmp_path):
    path = tmp_path / "fictional.sqlite"
    with closing(Store(path, environment="sandbox")) as store:
        populate(store)
        service = LedgerService(store)
        statements = []
        store.db.set_trace_callback(statements.append)

        def count(**options):
            return service.transaction_page("personal", None, "USD", page_size=5, **options)["transactionPage"]

        first = count()
        assert count(page=2, sort=["amount:asc"])["total"] == first["total"]
        assert len([sql for sql in statements if sql.startswith("SELECT COUNT(*) AS total")]) == 1
        assert count(search="impossible")["count"] == 0
        assert count(account_ids=[])["total"] == 0
        assert count()["count"] == first["total"]
        store.db.execute("BEGIN")
        store.db.execute("UPDATE transactions SET deleted=1 WHERE workspace='personal'")
        assert count()["total"] == 0
        store.db.execute("ROLLBACK")
        assert count() == first
        # An independent commit invalidates even when this handle's total_changes is unchanged.
        with closing(sqlite3.connect(path, isolation_level=None)) as other:
            other.execute("UPDATE transactions SET reviewed=1 WHERE workspace='personal'")
            assert count()["toReview"] == 0 < first["toReview"]
        store.db.execute("UPDATE transactions SET deleted=1 WHERE workspace='personal' AND id='item-001'")
        assert count()["total"] == first["total"] - 1
    assert store._register_counts is None
