"""Portable readers accept exact older index sets while rejecting changed SQL."""

import sqlite3
from itertools import combinations

import pytest
from whab_plugin_sqlite import Store
from whab_plugin_sqlite.portable import read_files
from whab_plugin_sqlite.portable_journal import append, snapshot
from whab_plugin_sqlite.portable_journal import read as read_journal

from whab.plugins import StoreError

INDEXES = ("tx_register", "tx_register_account", "tx_account_history")
MISSING_INDEXES = [subset for count in range(4) for subset in combinations(INDEXES, count)]


@pytest.fixture
def portable_payload(store):
    account = store.add_account("personal", {"name": "Synthetic cash", "type": "depository", "balance": 10000})
    store.add_transaction("personal", {
        "accountId": account, "date": "2026-10-01", "merchant": "Synthetic purchase",
        "amount": 100, "categoryId": "groceries", "note": "Retained annotation",
    })
    payload = store.export_budget_files()
    # New exports omit runtime indexes. Reconstruct the exact current index set
    # so this fixture still exercises every historical subset and changed SQL.
    connection = sqlite3.connect(":memory:")
    try:
        connection.deserialize(read_journal(payload["budget.sqlite"])[0])
        connection.execute("ALTER TABLE items ADD COLUMN sync_settings TEXT")
        for name in INDEXES:
            sql = store.db.execute("SELECT sql FROM sqlite_schema WHERE name=?", (name,)).fetchone()[0]
            connection.execute(sql)
        connection.commit()
        return {"budget.sqlite": connection.serialize()}
    finally:
        connection.close()


def alter(payload, statements):
    connection = sqlite3.connect(":memory:")
    try:
        connection.deserialize(payload["budget.sqlite"])
        for statement in statements:
            connection.execute(statement)
        connection.commit()
        return {"budget.sqlite": connection.serialize()}
    finally:
        connection.close()


@pytest.mark.parametrize("missing_bank_settings", [False, True])
@pytest.mark.parametrize("missing_indexes", MISSING_INDEXES)
@pytest.mark.parametrize("missing_tables", [(), ("future_funding", "rollover_modes", "transaction_receipts")])
def test_exact_historical_and_partial_index_schemas_restore_without_migrating_input(
    store, portable_payload, missing_indexes, missing_tables, missing_bank_settings,
):
    files = alter(portable_payload, [
        *(["ALTER TABLE items DROP COLUMN sync_settings"] if missing_bank_settings else []),
        *(f"DROP INDEX {name}" for name in missing_indexes),
        *(f"DROP TABLE {name}" for name in missing_tables),
    ])
    before = files["budget.sqlite"]
    expected = store.export_budget()
    assert read_files(files) == expected
    target = Store(":memory:", month="2026-10")
    try:
        target.restore_budget_files("personal", files)
        assert target.export_budget() == expected
        assert {row[0] for row in target.db.execute(
            "SELECT name FROM sqlite_schema WHERE type='index'",
        )} >= set(INDEXES)
    finally:
        target.close()
    assert files["budget.sqlite"] == before


@pytest.mark.parametrize("name,sql", [
    ("tx_register", "CREATE INDEX tx_register ON transactions(workspace,amount) WHERE deleted=0"),
    ("tx_register", "CREATE INDEX tx_register ON transactions(workspace,date DESC,id DESC) WHERE deleted=1"),
    ("tx_register_account", "CREATE INDEX tx_register_account ON transactions(account_id,workspace,date DESC,id DESC) WHERE deleted=0"),
    ("tx_account_history", "CREATE INDEX tx_account_history ON transactions(workspace,merchant)"),
])
@pytest.mark.parametrize("omit_others", [False, True])
def test_known_index_names_cannot_allow_modified_index_sql(portable_payload, name, sql, omit_others):
    omitted = INDEXES if omit_others else (name,)
    files = alter(portable_payload, [*(f"DROP INDEX {index}" for index in omitted), sql])
    with pytest.raises(StoreError, match="unsupported database schema"):
        read_files(files)


def test_omitting_additive_indexes_does_not_allow_other_schema_changes(portable_payload):
    for change in (
        "DROP INDEX tx_month", "CREATE INDEX untrusted ON transactions(amount)",
        "CREATE TRIGGER untrusted AFTER UPDATE ON transactions BEGIN DELETE FROM accounts; END",
    ):
        files = alter(portable_payload, [*(f"DROP INDEX {index}" for index in INDEXES), change])
        with pytest.raises(StoreError, match="unsupported database schema"):
            read_files(files)


def test_new_portable_exports_keep_bank_setup_metadata_native_only(store):
    files = store.export_budget_files()
    connection = sqlite3.connect(':memory:')
    try:
        connection.deserialize(read_journal(files['budget.sqlite'])[0])
        assert 'sync_settings' not in {row[1] for row in connection.execute('PRAGMA table_info(items)')}
        assert connection.execute('SELECT COUNT(*) FROM items').fetchone()[0] == 0
        assert read_files(files) == store.export_budget()
    finally:
        connection.close()


# Frozen SQLite 1.34 / 1.35 definition, independent of the installed schema.
TAG_COUNTS = "CREATE INDEX tx_tag_counts ON transactions(workspace,account_id,date,id,reviewed,pending) WHERE deleted=0"


@pytest.mark.parametrize("indexed", [False, True], ids=["sqlite-1.33", "sqlite-1.34"])
def test_tag_index_is_optional_in_raw_images_and_journal_bases(store, indexed):
    account = store.add_account("personal", {"name": "Practice", "type": "depository", "balance": 4500})
    tx = store.add_transaction("personal", {
        "accountId": account, "date": "2026-10-03", "merchant": "Fictional shop",
        "amount": 875, "categoryId": "groceries",
    })
    initial = store.export_budget()
    base, _ = read_journal(store.export_budget_files()["budget.sqlite"])
    files = alter({"budget.sqlite": base}, ["DROP INDEX IF EXISTS tx_tag_counts", *([TAG_COUNTS] if indexed else [])])
    assert read_files(files) == initial
    store.edit_transaction("personal", tx, note="Journal edit", reviewed=True)
    expected = store.export_budget()
    entries = expected["history"]["entries"][len(initial["history"]["entries"]):]
    assert len(entries) == 1
    framed = append(snapshot(files["budget.sqlite"]), entries, 0)
    assert read_files({"budget.sqlite": framed}) == expected
    with pytest.raises(StoreError):
        read_files({"budget.sqlite": framed[:-1]})


@pytest.mark.parametrize("definition", [
    TAG_COUNTS.replace("reviewed,pending", "pending,reviewed"),
    TAG_COUNTS.replace("deleted=0", "deleted=1"),
    "CREATE INDEX tx_tag_counts ON accounts(workspace,id)",
])
def test_wrong_tag_index_is_rejected_even_in_a_checksummed_base(store, portable_payload, definition):
    before = store.export_budget()
    raw = alter(portable_payload, ["DROP INDEX IF EXISTS tx_tag_counts", definition])["budget.sqlite"]
    for body in (raw, snapshot(raw)):
        with pytest.raises(StoreError, match="unsupported database schema"):
            store.prepare_budget_files("personal", {"budget.sqlite": body}, existing=True)
    assert store.export_budget() == before
