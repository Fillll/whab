"""Compare the scoped spending reducer with the public register on fictional ledgers."""

from types import SimpleNamespace

import pytest

from whab.domain.categories import category_group_id
from whab.domain.errors import StoreError
from whab.domain.money import MAX_SAFE_INTEGER
from whab.plugins import SpendingCategory, SpendingMonth
from whab.services.ledger import InsightRangeTooLarge, LedgerService
from whab.services.transaction_tags import Selection

DATES = ("2039-12-31", "2040-02-29")


def accounts(store):
    store.db.executemany(
        "INSERT INTO accounts(workspace,id,name,institution,type,balance,source,currency,on_budget)"
        " VALUES(?,?,?,'Synthetic','depository',0,'manual',?,?)",
        [("personal", "a", "Wallet", "USD", 1), ("personal", "b", "Tracked", "USD", 0),
         ("personal", "e", "Euros", "EUR", 1), ("demo", "a", "Sample", "USD", 1)],
    )


@pytest.fixture
def activity(store):
    accounts(store)
    store.db.executemany(
        "INSERT INTO categories(workspace,id,name,group_name,target,kind) VALUES('personal',?,?,?,0,?)",
        [("meal", "Meal", "Garden", "expense"), ("bus", "Bus", "Trips", "expense"),
         ("rail", "Rail", "Trips", "expense"), ("income", "Pay", "Garden", "income"),
         ("move", "Move", "Garden", "transfer"), ("initial", "Start", "Garden", "opening_balance")],
    )
    rows = [
        ("before", "2039-12-30", "a", "meal", 1), ("first", DATES[0], "a", "meal", 450),
        ("later", DATES[0], "a", "rail", 99), ("refund", DATES[0], "a", "meal", -65),
        ("offset1", DATES[0], "a", "bus", -70), ("offset2", DATES[0], "a", "bus", 70),
        ("pending", DATES[0], "a", "meal", 200), ("deleted", DATES[0], "a", "meal", 200),
        ("inferred", DATES[0], "a", "meal", 17), ("paired", DATES[0], "a", "meal", 100),
        ("card", DATES[0], "a", "move", 200), ("opening", DATES[0], "a", "initial", 200),
        ("salary", DATES[0], "a", "income", -500), ("deposit", DATES[0], "a", None, -200),
        ("tracking", DATES[1], "b", "meal", -15), ("expense", DATES[1], "a", None, 700),
        ("euro", DATES[1], "e", None, 70), ("after", "2040-03-01", "a", "bus", 400),
    ]
    store.db.executemany(
        "INSERT INTO transactions(workspace,id,date,account_id,category_id,amount,merchant,note,source,"
        "pending,deleted,is_transfer,inferred_transfer) VALUES('personal',?,?,?,?,?,'Fictional','Test memo','manual',?,?,?,?)",
        [(*row, row[0] == "pending", row[0] == "deleted", row[0] == "paired", row[0] == "inferred") for row in rows],
    )
    store.db.execute("INSERT INTO transactions(workspace,id,date,account_id,amount,merchant,source)"
                     " VALUES('demo','expense','2040-02-29','a',1500,'Sample','demo')")
    return store


def read(store, *, workspace="personal", currency="USD", dates=DATES, **filters):
    return LedgerService(store).insight_spending(
        workspace, dates[0][:7], dates[1][:7], currency, include_off_budget=True, date_bounds=dates, **filters,
    )


@pytest.mark.parametrize("filters", [
    {}, {"account_ids": ["b"]}, {"account_ids": ["a", "a"]}, {"workspace": "demo"}, {"currency": "EUR"},
    {"dates": ("2040-02-29", "2040-02-29")}, {"dates": ("2040-01-01", "2040-01-31")},
    {"category_ids": [None]}, {"category_ids": ["meal", None]}, {"group_ids": [category_group_id("Trips")]},
    {"category_ids": ["rail"], "group_ids": [category_group_id("Garden")]},
    {"tag_selection": Selection(set())}, {"tag_selection": Selection({"refund", "expense", "offset1"})},
    {"tag_selection": Selection({"tracking", "later", "expense"}, True), "category_ids": ["meal", None]},
])
def test_totals_match_register_including_order_and_empty_months(activity, filters):
    paged = SimpleNamespace(transaction_register_page=activity.transaction_register_page)
    assert read(activity, **filters) == read(paged, **filters)


def test_only_compact_amounts_cross_storage_boundary_and_reads_are_fresh(activity, monkeypatch):
    monkeypatch.setattr(activity, "transaction_register_page", lambda *_: pytest.fail("Materialized register"))
    sql = []
    activity.db.set_trace_callback(sql.append)
    actual = read(activity)
    activity.db.set_trace_callback(None)
    assert actual == (
        SpendingMonth("2039-12", 0, (SpendingCategory("meal", 402), SpendingCategory("rail", 99))),
        SpendingMonth("2040-01", 0, ()),
        SpendingMonth("2040-02", 700, (SpendingCategory("meal", -15),)),
    )
    selection = [q for q in sql if "FROM transactions t" in q]
    assert len(selection) == 2 and "LIMIT 1 OFFSET 30000" in selection[0] and "LIMIT 30000" in selection[1]
    assert all(word not in " ".join(selection) for word in ("merchant", "note", "category_agent", "t.*"))
    activity.db.execute("UPDATE transactions SET amount=-100 WHERE workspace='personal' AND id='refund'")
    assert read(activity)[0].categories[0].amount_cents == 367


@pytest.mark.parametrize("filters, message", [
    ({"account_ids": ["e"]}, "account"), ({"category_ids": ["income"]}, "category"),
    ({"category_ids": ["unknown"]}, "category"), ({"group_ids": ["gone"]}, "category group"),
])
def test_invalid_filters_still_rejected_on_empty_data(activity, filters, message):
    with pytest.raises(StoreError, match=message):
        read(activity, dates=("2040-01-01", "2040-01-31"), **filters)


def test_guard_applies_before_tags_categories_pending_and_transfers(store):
    accounts(store)
    store.db.execute("""
        WITH RECURSIVE sequence(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM sequence WHERE n<30001)
        INSERT INTO transactions(workspace,id,date,account_id,amount,merchant,source,pending,is_transfer)
        SELECT 'personal','x'||n,'2040-02-29',CASE WHEN n=30001 THEN 'b' ELSE 'a' END,
               25,'Fictional','manual',n%2=0,n%3=0 FROM sequence""")
    filters = {"category_ids": [None], "tag_selection": Selection({"x1"})}
    seen = []
    store.db.set_trace_callback(seen.append)
    with pytest.raises(InsightRangeTooLarge, match="30,000"):
        read(store, **filters)
    store.db.set_trace_callback(None)
    assert not any("t.amount" in query for query in seen)
    assert read(store, account_ids=["a"], **filters)[-1].uncategorized_cents == 25
    store.db.execute("UPDATE transactions SET deleted=1 WHERE id='x30001'")
    assert read(store, **filters)[-1].uncategorized_cents == 25
    with pytest.raises(StoreError, match="limit"):
        store.category_spending_totals("personal", *DATES, "USD", None, None, 30_001)


def test_unrepresentable_buckets_use_existing_exact_host_path(activity):
    def compact():
        return activity.category_spending_totals("personal", *DATES, "USD", None, None, 30_000)

    activity.db.execute("UPDATE transactions SET category_id='missing' WHERE id='later'")
    assert compact() is None
    activity.db.execute("UPDATE transactions SET category_id='meal',amount=? WHERE id='later'", (MAX_SAFE_INTEGER,))
    assert compact() is None
    assert read(activity, category_ids=[None])[-1].uncategorized_cents == 700
