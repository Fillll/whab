"""Consecutive periods share one ledger read without caching financial state."""

from contextlib import contextmanager
from copy import deepcopy

import pytest
from whab_plugin_sqlite.projections import workspace_periods

from whab.domain.errors import StoreError


@pytest.mark.parametrize("workspace", ["demo", "personal"])
def test_workspace_periods_match_single_reads_using_one_snapshot(store, monkeypatch, workspace):
    expected = [store.workspace(workspace, month) for month in ("2026-10", "2026-11", "2026-12")]
    state = store.state(workspace)
    original = deepcopy(state)
    reads = []

    original_snapshot = store._snapshot

    @contextmanager
    def snapshot():
        reads.append(workspace)
        with original_snapshot():
            yield

    monkeypatch.setattr(store, "_snapshot", snapshot)
    monkeypatch.setattr(store, "state", lambda scope: pytest.fail("Projection must not load complete private state."))
    actual = workspace_periods(store, workspace, "2026-10", 3)
    assert reads == [workspace]
    assert actual == expected
    assert state == original
    actual[0]["categories"][0]["name"] = "Changed only in the first projection"
    assert actual[1]["categories"][0]["name"] != actual[0]["categories"][0]["name"]
    if actual[0]["accounts"]:
        actual[0]["accounts"][0]["name"] = "Changed account"
        assert actual[1]["accounts"][0]["name"] != "Changed account"
    assert state == original


def test_later_calls_observe_new_transactions_and_keep_workspace_isolation(store):
    first = workspace_periods(store, "personal", "2026-10", 3)
    account = store.add_account("personal", {"name": "Cash", "type": "depository", "balance": 10000})
    store.add_transaction("personal", {
        "accountId": account, "date": "2026-10-10", "merchant": "Synthetic purchase",
        "amount": 250, "categoryId": "groceries",
    })
    current = workspace_periods(store, "personal", "2026-10", 3)
    assert first[0]["transactions"] == []
    assert current[0]["summary"]["spent"] == 250
    groceries = next(row for row in current[1]["budget"] if row["categoryId"] == "groceries")
    assert groceries["carryover"] == -250
    assert {row["id"] for row in workspace_periods(store, "demo", "2026-10", 1)[0]["accounts"]} != {account}


def test_workspace_periods_preserve_missing_workspace_and_invalid_month_errors(store):
    with pytest.raises(StoreError, match="Invalid workspace"):
        workspace_periods(store, "invalid", "2026-10", 3)
    with pytest.raises(StoreError, match="Invalid month"):
        workspace_periods(store, "personal", "2026-13", 3)


def test_compact_planner_keeps_one_detached_result_for_the_same_snapshot(store, monkeypatch):
    from whab_plugin_sqlite import projections

    from whab.plugins.storage_model import planner_projection

    args = ("personal", "2026-10", 1, "USD")
    original = store.workspace_periods
    reads = []

    def counted(*args):
        reads.append(args)
        return original(*args)

    monkeypatch.setattr(store, "workspace_periods", counted)
    monkeypatch.setattr(projections, "current_month", lambda: "2026-10")
    first = store.budget_planner(*args)
    assert first == planner_projection(original(*args[:3]), "USD")
    first["summary"].clear()
    again = store.budget_planner(*args)
    assert again["summary"]
    again["periods"][0]["summary"].clear()
    assert store.budget_planner(*args)["summary"]
    assert len(reads) == 1
    with pytest.raises(StoreError, match="Period count"):
        store.budget_planner("personal", "2026-10", True, "USD")
    monkeypatch.setattr(projections, "current_month", lambda: "2026-11")
    store.budget_planner(*args)
    assert len(reads) == 3
    assert store.budget_planner("personal", "2026-10", 1, "EUR")["currency"] == "EUR"
    assert len(store.budget_planner("personal", "2026-10", 2, "EUR")["periods"]) == 2
    assert store.budget_planner("personal", "2026-11", 2, "EUR")["month"] == "2026-11"
    store.budget_planner("demo", "2026-11", 2, "EUR")
    store.budget_planner("personal", "2026-11", 2, "EUR")
    assert len(reads) == 8


def test_planner_refreshes_after_local_and_external_writes_and_skips_uncommitted_reads(tmp_path):
    import sqlite3
    from contextlib import closing

    from whab_plugin_sqlite import Store

    with closing(Store(tmp_path / "planner.sqlite", month="2026-10")) as store:
        args = ("personal", "2026-10", 3, "USD")
        account = store.add_account("personal", {"name": "Cash", "type": "depository", "balance": 10000})
        assert store.budget_planner(*args)["uncategorizedSpending"] == 0
        store.add_transaction("personal", {
            "accountId": account, "date": "2026-10-04", "merchant": "Fictional", "amount": 250,
        })
        result = store.budget_planner(*args)
        assert result["uncategorizedSpending"] == result["periods"][0]["uncategorizedSpending"] == 250
        assert result["toReview"] == 1
        assert not result["transactions"] and "Fictional" not in repr(result)
        with closing(sqlite3.connect(store.database_path)) as other, other:
            other.execute("UPDATE accounts SET name=? WHERE id=?", ("External", account))
        assert store.budget_planner(*args)["accounts"][0]["name"] == "External"
        store.db.execute("BEGIN")
        try:
            store.db.execute("UPDATE accounts SET name=? WHERE id=?", ("Temporary", account))
            assert store.budget_planner(*args)["accounts"][0]["name"] == "Temporary"
        finally:
            store.db.execute("ROLLBACK")
        assert store.budget_planner(*args)["accounts"][0]["name"] == "External"
