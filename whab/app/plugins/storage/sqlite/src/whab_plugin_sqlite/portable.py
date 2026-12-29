"""SQLite-owned portable images, rebuilt from validated ledger data only."""

import sqlite3
from collections.abc import Mapping

from whab.plugins import StoreError, receipt_media_type

from .store import Store

MAX_DATABASE_BYTES = 50 * 1024 * 1024
_FILENAME = "budget.sqlite"
_FORMAT_VERSION = 3
# Runtime query indexes are optional in saved images. Compare any that
# are present with the trusted schema before omitting them from comparison.
_ADDITIVE_INDEXES = (
    "tx_register", "tx_register_account", "tx_account_history", "tx_tag_counts",
    "tx_uncategorized", "tx_uncategorized_recent", "tx_confirmed_transfer_account", "tx_transfer_peer",
)
_ROW_LIMITS = {"accounts": 1000, "categories": 10000, "transactions": 250000, "budget": 250000, "future_funding": 250000, "rollover_modes": 250000, "transaction_receipts": 10000, "budget_history": 1}


def _schema(connection):
    return [
        tuple(row)
        for row in connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
        )
    ]



def _without_additive_columns(schema):
    """Recognize only the exact new additive columns without schema products."""
    return [(*row[:3], row[3].replace(", closed INTEGER NOT NULL DEFAULT 0", "")) if row[1] == 'accounts'
            else (*row[:3], row[3].replace(", closed_account_cursors TEXT", "")) if row[1] == 'items'
            else (*row[:3], row[3].replace(", category_groups TEXT", "")) if row[1] == "meta"
            else (*row[:3], row[3].replace(", kind TEXT", "")) if row[1] == "categories"
            else (*row[:3], row[3].replace(", voided INTEGER", "").replace(", provider_deleted INTEGER NOT NULL DEFAULT 0", "")) if row[1] == "transactions"
            else row for row in schema]


def _incremental_image(store, workspace, cached):
    stamp, raw, previous = cached
    heads = getattr(store, '_history_heads', {})
    current_stamp = (store.db.total_changes, store.db.execute("PRAGMA data_version").fetchone()[0])
    if stamp == current_stamp:
        return raw
    if getattr(store, '_history_stamp', None) != current_stamp or workspace not in heads:
        return None
    journal = heads[workspace].get('history')
    result = _build_image(raw, previous, journal, getattr(store, '_portable_history_positions', {}).get(workspace, {}))
    if result is None:
        return None
    raw, hints = result
    store._portable_history_positions[workspace] = hints
    return raw


def _build_image(raw, previous, journal, hints):
    """Append audited changes to a sanitized snapshot, compacting when bounded."""
    from .portable_journal import append
    entries = journal.get('entries', []) if journal else []
    if previous is None and journal and any(
        not row['stale'] and row['source'] not in {'manual', 'demo'}
        for row in journal['baseline']['accounts']
    ):
        # A legacy provider ledger without audit history has no verified
        # pre-detachment baseline in its saved image. Establish one once before
        # appending later edits; a frame alone cannot reconstruct stale flags.
        return None
    # A verified sanitized base without audit entries is the initial baseline.
    # Replay creates that same baseline from its validated financial snapshot;
    # the first financial edit needs only its entry, not a second full image.
    positions = [-1] if previous is None else [i for i, entry in enumerate(entries) if entry['hash'] == previous]
    if len(positions) != 1:
        return None
    frames = hints.get('frames', 0)
    result = append(raw, entries[positions[0] + 1:], frames, limit=MAX_DATABASE_BYTES)
    if result is None:
        return None
    return result, {'frames': frames + 1}




def _file_hash(raw, cached=None):
    """Reuse independently computed SHA state only for an identical prefix."""
    from hashlib import sha256
    if cached is not None and cached[0] is raw:
        return cached
    if cached is not None and len(cached) == 3 and raw.startswith(cached[0]):
        state = cached[2].copy()
        state.update(memoryview(raw)[len(cached[0]):])
    else:
        state = sha256(raw)
    return raw, state.hexdigest(), state


def _prepared_delta(cached, journal, hints, cached_digest):
    result = _build_image(cached[1], cached[2], journal, hints)
    if result is None or len(result[0]) > MAX_DATABASE_BYTES:
        return None
    raw, hints = result
    cached_digest = _file_hash(cached[1], cached_digest)
    base = cached_digest[1]
    # _build_image only returns the immutable base plus an audited suffix;
    # compaction returns None. Keep that local construction evidence instead of
    # scanning the full prefix again for hashing, diffing and commit promotion.
    offset = len(cached[1])
    suffix = raw[offset:]
    state = cached_digest[2].copy()
    state.update(suffix)
    digest = (raw, state.hexdigest(), state)
    patch = {'name': _FILENAME, 'base': base, 'digest': digest[1], 'size': len(raw),
             'chunks': [[offset, suffix]]}
    return raw, hints, patch, digest


def _changed_pages(previous, raw):
    if previous is raw:
        return []
    if raw.startswith(previous):
        return [[len(previous), raw[len(previous):]]]
    return [[offset, raw[offset:offset + 4096]] for offset in range(0, len(raw), 4096)
            if raw[offset:offset + 4096] != previous[offset:offset + 4096]]


def evidence_with_prepared_image(store, metadata, transaction):
    """Overlap independent SHA work without accessing the source DB in a thread."""
    selected = transaction.get('selected')
    workspace = selected[0] if selected is not None else None
    cached = getattr(store, '_portable_images', {}).get(workspace)
    journal = transaction['history_after'].get(workspace, {}).get('history')
    if cached is None or cached[0] != transaction['before_stamp'] or journal is None:
        return store._current_evidence(metadata)
    from concurrent.futures import ThreadPoolExecutor
    hints = dict(getattr(store, '_portable_history_positions', {}).get(workspace, {}))
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(_prepared_delta, cached, journal, hints, getattr(store, '_portable_file_digest', None))
        evidence = store._current_evidence(metadata)
        try:
            prepared = pending.result()
        except Exception:
            # This disposable optimization cannot change native commit behavior.
            prepared = None
    if prepared is not None:
        transaction['prepared_portable'] = (workspace, prepared)
    return evidence


def promote_prepared_image(store, transaction, stamp):
    prepared = transaction.get('prepared_portable')
    if prepared is None or stamp[1] != transaction['before_stamp'][1]:
        return
    workspace, (raw, hints, patch, digest) = prepared
    head = transaction['history_after'][workspace]['history']['entries'][-1]['hash']
    store._portable_images[workspace] = (stamp, raw, head)
    store._portable_history_positions[workspace] = hints
    store._portable_file_digest = digest
    store._prepared_portable_changes = (workspace, stamp, patch)


def export_file_changes(store, workspace, previous):
    with store._snapshot():
        stamp = (store.db.total_changes, store.db.execute("PRAGMA data_version").fetchone()[0])
        prepared = getattr(store, '_prepared_portable_changes', None)
        if (prepared is not None and prepared[:2] == (workspace, stamp) and type(previous) is dict
                and previous == {_FILENAME: prepared[2]['base']}):
            return {'patches': [prepared[2]]}
    old = getattr(store, '_portable_images', {}).get(workspace)
    cached_digest = getattr(store, '_portable_file_digest', None)
    if old is not None and (cached_digest is None or cached_digest[0] is not old[1]):
        cached_digest = _file_hash(old[1], cached_digest)
    files = export_files(store, workspace)
    raw = files[_FILENAME]
    store._portable_file_digest = _file_hash(raw, cached_digest)
    current_digest = store._portable_file_digest[1]
    if (type(previous) is not dict or previous.keys() != {_FILENAME} or old is None
            or previous[_FILENAME] != cached_digest[1]):
        return {'files': files}
    chunks = _changed_pages(old[1], raw)
    return {'patches': [{'name': _FILENAME, 'base': previous[_FILENAME], 'digest': current_digest,
                         'size': len(raw), 'chunks': chunks}]}


def _retained_images(store, workspace):
    # Public receipt reads remain limited to active register rows. Portable files
    # also retain private images attached to explicitly voided archive records.
    return [tuple(row) for row in store.db.execute(
        'SELECT r.transaction_id,r.image FROM transaction_receipts r JOIN transactions t '
        'ON t.workspace=r.workspace AND t.id=r.transaction_id WHERE r.workspace=? '
        'AND (t.deleted=0 OR t.voided=1) ORDER BY r.transaction_id', (workspace,),
    )]


def _image_bytes(db):
    return db.execute('PRAGMA page_size').fetchone()[0] * db.execute('PRAGMA page_count').fetchone()[0]


def _wrap_database(db, snapshot, *, compact):
    from whab.plugins import replay_portable_entries

    from . import portable_compact, portable_journal

    limit = min(MAX_DATABASE_BYTES, portable_journal.MAX_BYTES) - portable_journal.HEADER_BYTES
    history = snapshot.get('history')
    if not compact:
        # Preserve v4 whenever the complete, vacuumed image fits. Avoid inserting
        # an audit that cannot fit by itself, or serializing an oversized image.
        if history:
            record = portable_compact.bounded_ascii(history, limit)
            if record is not None:
                db.execute("INSERT INTO budget_history(workspace,record) VALUES('personal',CAST(? AS TEXT))", (record,))
            else:
                compact = True
            del record
        if not compact:
            db.execute('VACUUM')
            if _image_bytes(db) <= limit:
                return portable_journal.snapshot(db.serialize())
            # This is the disposable clean database. The validated audit travels
            # in full in v5, never in both the database and the side stream.
            db.execute('DELETE FROM budget_history')
    db.execute('VACUUM')
    if _image_bytes(db) > MAX_DATABASE_BYTES:
        raise StoreError("This SQLite budget exceeds the portable database size limit.")
    if history:
        detached = {**snapshot, 'accounts': [
            {**row, 'stale': row['stale'] or row['source'] not in {'manual', 'demo'}}
            for row in snapshot['accounts']
        ]}
        replay_portable_entries(detached, [], trusted_base=True, detach_external_accounts=True)
    body = portable_compact.pack(db.serialize(), history, limit=limit)
    return portable_journal.snapshot(body, magic=portable_compact.MAGIC)


def export_files(store, workspace, *, compact=False):
    """Serialize a fresh database that has never contained connection credentials."""
    with store._snapshot():
        stamp = (store.db.total_changes, store.db.execute("PRAGMA data_version").fetchone()[0])
        cached = getattr(store, '_portable_images', {}).get(workspace)
        if cached is not None and not compact:
            raw = _incremental_image(store, workspace, cached)
            if raw is not None and len(raw) > MAX_DATABASE_BYTES:
                raw = None
            if raw is not None:
                journal = getattr(store, '_history_heads', {}).get(workspace, {}).get('history')
                head = journal['entries'][-1]['hash'] if journal and journal['entries'] else cached[2]
                store._portable_images[workspace] = (stamp, raw, head)
                return {_FILENAME: raw}
        snapshot = store.export_budget(workspace)
        images = _retained_images(store, workspace)
    clean = Store(":memory:", month=snapshot["budgetStartMonth"], _authority=False)
    try:
        # Portable images are data containers. Rebuild runtime-only indexes when
        # restoring into a live Store rather than storing and compressing them.
        for name in _ADDITIVE_INDEXES:
            clean.db.execute(f"DROP INDEX {name}")
        # Store.export_budget already validated every record and reference. Use
        # the same private population path as public restore in this fresh DB.
        # Keep the audit outside the temporary database until the format is
        # chosen. Native incremental padding is never part of a portable image.
        ledger = {key: value for key, value in snapshot.items() if key != 'history'}
        clean._mutate("personal", lambda state: clean._restore_validated_snapshot(state, ledger))
        for transaction_id, image in images:
            receipt_media_type(image)
            clean.db.execute("INSERT INTO transaction_receipts(workspace,transaction_id,image) VALUES('personal',?,?)", (transaction_id, image))
        # The image belongs to this budget; demo seeding is supplied by the host
        # installation and must not travel as a second ledger inside its payload.
        for table in ("meta", *_ROW_LIMITS):
            clean.db.execute(f"DELETE FROM {table} WHERE workspace <> 'personal'")
        # Strip native-only metadata after populating the trusted fresh ledger.
        # New portable images retain the schema used before bank sync setup.
        clean.db.execute("ALTER TABLE items DROP COLUMN sync_settings")
        clean.db.execute("ALTER TABLE items DROP COLUMN closed_account_cursors")
        from .transaction_voids import retains_voids
        from .transfer_pairs import retains_pairs
        version = _FORMAT_VERSION if retains_voids(snapshot) else 2 if retains_pairs(snapshot) else 1
        if version < 3:
            clean.db.execute("ALTER TABLE transactions DROP COLUMN voided")
            clean.db.execute("ALTER TABLE transactions DROP COLUMN provider_deleted")
        clean.db.execute(f"PRAGMA user_version={version}")
        raw = _wrap_database(clean.db, snapshot, compact=compact)
        journal = snapshot.get('history')
        head = journal['entries'][-1]['hash'] if journal and journal['entries'] else None
        if not hasattr(store, '_portable_images'):
            store._portable_images = {}
        store._portable_images[workspace] = (stamp, raw, head)
        if not hasattr(store, '_portable_history_positions'):
            store._portable_history_positions = {}
        store._portable_history_positions[workspace] = {'frames': 0}
        store._prepared_portable_changes = None
        store._portable_file_digest = None
        return {_FILENAME: raw}
    finally:
        clean.close()


def _validate_rows(connection, *, legacy_accounts, legacy_tables):
    meta = connection.execute("SELECT workspace FROM meta").fetchall()
    if len(meta) != 1 or meta[0][0] != "personal":
        raise StoreError("SQLite budget images must contain exactly one personal ledger.")
    for table, limit in _ROW_LIMITS.items():
        if table in legacy_tables:
            continue
        count, foreign = connection.execute(
            f"SELECT COUNT(*),COALESCE(SUM(workspace <> 'personal'),0) FROM {table}"
        ).fetchone()
        if count > limit or foreign:
            raise StoreError("SQLite budget records exceed the supported bounds.")
    if (
        connection.execute("SELECT 1 FROM items LIMIT 1").fetchone()
        or connection.execute("SELECT 1 FROM workspace_imports LIMIT 1").fetchone()
        or connection.execute(
            "SELECT 1 FROM accounts WHERE item_id IS NOT NULL OR mask IS NOT NULL LIMIT 1"
        ).fetchone()
    ):
        raise StoreError("SQLite budget images cannot contain banking connections or credentials.")
    for table, columns in (
        ("accounts", "active,balance_unknown" if legacy_accounts else "active,balance_unknown,on_budget"),
        ("transactions", "pending,reviewed,is_transfer,category_edited,deleted,inferred_transfer"),
    ):
        for row in connection.execute(f"SELECT {columns} FROM {table}"):
            if any(type(value) is not int or value not in (0, 1) for value in row):
                raise StoreError("SQLite budget flags must be integer booleans.")
    for column in ('voided', 'provider_deleted'):
        if column in {row["name"] for row in connection.execute("PRAGMA table_info(transactions)")}:
            if any((row[0] is not None or column != "voided") and (type(row[0]) is not int or row[0] not in (0, 1)) for row in connection.execute(f"SELECT {column} FROM transactions")):
                raise StoreError("SQLite budget flags must be integer booleans.")
    for column in ('name_overridden', 'closed'):
        if column in {row["name"] for row in connection.execute("PRAGMA table_info(accounts)")}:
            if any(type(row[0]) is not int or row[0] not in (0, 1) for row in connection.execute(f"SELECT {column} FROM accounts")):
                raise StoreError("SQLite budget flags must be integer booleans.")


def read_files(files, *, with_receipts=False):
    """Treat untrusted SQLite rows as data; never execute their schema or migrations."""
    if not isinstance(files, Mapping) or set(files) != {_FILENAME}:
        raise StoreError("This SQLite budget requires exactly one budget.sqlite payload.")
    raw = files[_FILENAME]
    from . import portable_compact, portable_journal
    if type(raw) is bytes and raw.startswith(portable_journal.MAGICS):
        from whab.plugins import replay_portable_entries
        base, entries = portable_journal.read(raw)
        compact = raw.startswith(portable_compact.MAGIC)
        if compact:
            journal_bytes = len(raw) - portable_journal.HEADER_BYTES - len(base)
            image, audit, size = portable_compact.unpack(
                base, database_limit=MAX_DATABASE_BYTES, journal_bytes=journal_bytes)
            database_size = len(image)
            snapshot, images = _read_image(image, compact=True)
            del image
            if size:
                snapshot['history'] = portable_compact.read_history(audit, size)
        else:
            snapshot, images = _read_image(base)
        if entries or compact:
            snapshot = replay_portable_entries(snapshot, entries, trusted_base=True,
                                               detach_external_accounts=True)
        if compact and 'history' in snapshot:
            portable_compact.check_final_size(database_size, snapshot['history'])
        retained = {row['id'] for row in snapshot['transactions'] if not row['deleted'] or row.get('voided')}
        if any(identifier not in retained for identifier, _ in images):
            raise StoreError('Receipt images must belong to an active or explicitly voided transaction.')
        return (snapshot, images) if with_receipts else snapshot
    snapshot, images = _read_image(raw)
    return (snapshot, images) if with_receipts else snapshot


def _read_image(raw, *, compact=False):
    if (
        type(raw) is not bytes or not raw or len(raw) > MAX_DATABASE_BYTES
        or not raw.startswith(b"SQLite format 3\x00")
    ):
        raise StoreError("This SQLite budget payload is invalid or exceeds the size limit.")
    reader = Store(":memory:", month="2026-10", _authority=False)
    try:
        expected_schema = _without_additive_columns(_schema(reader.db))
        optional_indexes = {row[1]: row for row in expected_schema if row[1] in _ADDITIVE_INDEXES}
        expected_schema = [row for row in expected_schema if row[1] not in optional_indexes]
        # Earlier format-1 images predate account scope. Keep their exact trusted
        # schema allowlisted and infer defaults while reading their data only.
        legacy_schema = [
            (*row[:3], row[3].replace(
                ", on_budget INTEGER NOT NULL DEFAULT 1, subtype TEXT", ""
            )) if row[1] == "accounts" else row
            for row in expected_schema
        ]
        # Each planning table is additive. Preserve the exact prior schemas for
        # every combination without executing any stored SQL or migrations.
        compatible_schemas = [
            [row for row in schema if row[2] not in omitted]
            for schema in (expected_schema, legacy_schema)
            # Bank setup metadata is native-only; older credential-free images
            # retain their exact earlier items schema, including an empty table.
            for schema in (schema, [
                (*row[:3], row[3].replace(", sync_settings TEXT", "")) if row[1] == "items" else row
                for row in schema
            ])
            for schema in (schema, [
                (*row[:3], row[3].replace(
                    ", bank_website TEXT, name_overridden INTEGER NOT NULL DEFAULT 0", ""
                )) if row[1] == "accounts" else row
                for row in schema
            ])
            for schema in (schema, [
                (*row[:3], row[3].replace(", original_details TEXT", "")) if row[1] == "transactions" else row
                for row in schema
            ])
            for schema in (schema, [
                (*row[:3], row[3].replace(", category_agent TEXT", "")) if row[1] == "transactions" else row
                for row in schema
            ])
            for schema in (schema, [
                (*row[:3], row[3].replace(", transfer_peer_id TEXT", "")) if row[1] == "transactions" else row
                for row in schema
            ])
            for omitted in ((), ("future_funding",), ("rollover_modes",), ("future_funding", "rollover_modes"))
            for omitted in (omitted, (*omitted, "transaction_receipts"))
            for omitted in (omitted, (*omitted, "budget_history"))
        ]
        reader.db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        reader.db.execute("PRAGMA trusted_schema=OFF")
        reader.db.execute("PRAGMA query_only=ON")
        reader.db.deserialize(raw)
        actual_schema = _schema(reader.db)
        # Optional indexes may be absent. Validate every present definition once
        # instead of expanding all combinations of runtime-only indexes.
        if any(row[1] in optional_indexes and row != optional_indexes[row[1]] for row in actual_schema):
            raise StoreError("This SQLite budget has an unsupported database schema.")
        normalized_schema = [row for row in actual_schema if row[1] not in optional_indexes]
        if (
            reader.db.execute("PRAGMA user_version").fetchone()[0] not in {1, 2, _FORMAT_VERSION}
            or _without_additive_columns(normalized_schema) not in compatible_schemas
        ):
            raise StoreError("This SQLite budget has an unsupported database schema.")
        if [row[0] for row in reader.db.execute("PRAGMA quick_check")] != ["ok"]:
            raise StoreError("This SQLite budget database is damaged.")
        _validate_rows(
            reader.db,
            legacy_accounts="on_budget" not in {row["name"] for row in reader.db.execute("PRAGMA table_info(accounts)")},
            legacy_tables=set(_ROW_LIMITS) - {row[1] for row in actual_schema if row[0] == "table"},
        )
        if compact and reader.db.execute('SELECT 1 FROM budget_history LIMIT 1').fetchone():
            raise StoreError('A compact SQLite budget must carry history only in its audit stream.')
        snapshot = reader.export_budget()
        images = []
        if any(row[1] == "transaction_receipts" for row in actual_schema):
            transactions = {row["id"] for row in snapshot["transactions"] if not row["deleted"] or row.get("voided")}
            for transaction_id, image in reader.db.execute("SELECT transaction_id,image FROM transaction_receipts ORDER BY transaction_id"):
                if transaction_id not in transactions:
                    raise StoreError("Receipt images must belong to an active or explicitly voided transaction.")
                receipt_media_type(image)
                images.append((transaction_id, image))
        return snapshot, images
    except sqlite3.Error:
        raise StoreError("This SQLite budget database is invalid or damaged.") from None
    finally:
        reader.close()


def _semantic(snapshot):
    """Compare portable records independently of SQLite row order/connections."""
    return {
        **snapshot,
        "accounts": sorted([
            {**account, "stale": account["stale"] or account["source"] not in {"manual", "demo"}}
            for account in snapshot["accounts"]
        ], key=lambda account: account["id"]),
        "categories": sorted(snapshot["categories"], key=lambda category: category["id"]),
        "transactions": sorted(snapshot["transactions"], key=lambda transaction: transaction["id"]),
        "assignments": sorted(snapshot["assignments"], key=lambda assignment: (assignment["month"], assignment["categoryId"])),
        "futureFunding": sorted(snapshot["futureFunding"], key=lambda funding: (funding["month"], funding["currency"])),
        "rolloverModes": sorted(snapshot["rolloverModes"], key=lambda rollover: (rollover["month"], rollover["currency"])),
    }


def prepare_files(store, files, *, existing):
    snapshot, images = read_files(files, with_receipts=True)
    if existing:
        with store._snapshot():
            # Any personal account proves this is not a pristine replacement
            # cache. The input image was independently validated above; avoid
            # materializing unrelated transactions just to preserve this cache.
            if store.db.execute("SELECT 1 FROM accounts WHERE workspace='personal' LIMIT 1").fetchone():
                return
            state = store._read_state("personal")
            try:
                receipt = store._workspace_import_receipt(state, "portable-budget-files", "restore")
            except StoreError:
                return
        if receipt is not None:
            return
    elif _semantic(store.export_budget()) == _semantic(snapshot) and images == _retained_images(store, "personal"):
        return
    # read_files already validated this detached snapshot and its full history.
    store._mutate("personal", lambda state: store._restore_validated_snapshot(state, snapshot, images))
