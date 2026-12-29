"""Fictional, scaled portable capacity cases. No large ledgers or live providers."""

import json
import random
import sqlite3
import zlib
from contextlib import closing
from hashlib import sha256

import pytest
from whab_plugin_sqlite import Store, portable
from whab_plugin_sqlite import portable_compact as compact
from whab_plugin_sqlite import portable_journal as journal

from tests.receipt_images import png
from whab.plugins import StoreError

NAME = 'budget.sqlite'


@pytest.fixture
def ledger(tmp_path):
    with closing(Store(tmp_path / 'fictional.sqlite', month='2026-10')) as store:
        account = store.add_account('personal', {'name': 'Paper', 'type': 'depository', 'balance': 10000})
        tx = store.add_transaction('personal', {
            'accountId': account, 'date': '2026-10-01', 'merchant': 'Pencils', 'amount': 120,
        })
        store.save_receipt('personal', tx, png())
        yield store, tx


def body(raw):
    return journal.read(raw)[0]


def envelope(payload):
    return {NAME: journal.snapshot(bytes(payload), magic=compact.MAGIC)}


@pytest.mark.parametrize('edits,low,high', [(13, 51, 55), (16, 65, 68)])
def test_cold_rebuild_beyond_limit_then_append_compact_restore_and_reopen(
    ledger, tmp_path, monkeypatch, edits, low, high,
):
    store, tx = ledger
    # Scale one MiB to two KiB. Even the audit alone crosses the old image cap.
    unit = 2048
    for i in range(edits):
        store.edit_transaction('personal', tx, note=f'{i} ' + '🌿' * 880)
    expected = store.export_budget()
    ordinary = store.export_budget_files()[NAME]
    assert ordinary.startswith(journal.MAGIC) and len(ordinary) > 50 * unit
    monkeypatch.setattr(portable, 'MAX_DATABASE_BYTES', 50 * unit)
    monkeypatch.setattr(journal, 'MAX_BYTES', 50 * unit)
    monkeypatch.setattr(compact, 'MAX_DECODED_BYTES', 128 * unit)
    with pytest.raises(StoreError, match='size limit'):
        journal.snapshot(ordinary[journal.HEADER_BYTES:])
    with closing(Store(tmp_path / 'fictional.sqlite', month='2026-10')) as cold:
        first = cold.export_budget_files()[NAME]
        assert first.startswith(compact.MAGIC) and len(first) < 50 * unit
        size, audit, _ = compact.LENGTHS.unpack_from(body(first))
        assert low * unit < audit < high * unit
        assert size <= 50 * unit
        assert portable.read_files({NAME: first}, with_receipts=True) == (expected, [(tx, png())])
        cold.edit_transaction('personal', tx, note='Latest receipt')
        final = cold.export_budget_files()[NAME]
        assert final.startswith(first) and len(journal.read(final)[1]) == 1
        expected = cold.export_budget()
        assert portable.read_files({NAME: final}) == expected
        # Force the ordinary frame cap, without changing any ledger facts.
        monkeypatch.setattr(journal, 'MAX_FRAMES', 1)
        cold.edit_transaction('personal', tx, note='After compaction')
        files = cold.export_budget_files()
        assert files[NAME].startswith(compact.MAGIC) and journal.read(files[NAME])[1] == []
        expected = cold.export_budget()
    path = tmp_path / 'restored.sqlite'
    with closing(Store(path, month='2026-10')) as target:
        demo = target.export_budget('demo')
        target.restore_budget_files('personal', files)
        target.prepare_budget_files('personal', files, existing=True)
        assert target.export_budget() == expected and target.export_budget('demo') == demo
    with closing(Store(path, month='2026-10')) as target:
        assert target.export_budget() == expected
        assert target.get_receipt('personal', tx) == png()


def test_compact_with_no_history_rebuilds_first_audited_edit(ledger):
    store, tx = ledger
    store.db.execute("DELETE FROM budget_history WHERE workspace='personal'")
    raw = store.export_compact_budget_files('personal')[NAME]
    assert 'history' not in portable.read_files({NAME: raw})
    store.edit_transaction('personal', tx, note='First')
    final = store.export_budget_files()
    assert not final[NAME].startswith(raw)
    assert portable.read_files(final) == store.export_budget()


def test_escaped_non_ascii_history_is_capped_without_changing_small_v4_text(ledger, monkeypatch):
    store, tx = ledger
    store.edit_transaction('personal', tx, note='Café · 冬 🌿')
    snapshot = store.export_budget()
    escaped = json.dumps(snapshot['history'], ensure_ascii=True, separators=(',', ':'))
    files = store.export_budget_files()
    assert files[NAME].startswith(journal.MAGIC)
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(body(files[NAME]))
        text = db.execute('SELECT record FROM budget_history').fetchone()[0]
        assert text == escaped
    assert portable.read_files(files) == snapshot
    assert compact.bounded_ascii(snapshot['history'], len(escaped)) == escaped.encode()
    assert compact.bounded_ascii(snapshot['history'], len(escaped) - 1) is None

    # A small UTF-8 audit can exceed the v4 ceiling once its emoji are escaped.
    expanded = {'entries': ['🌿' * 1000] * 30}
    assert len(json.dumps(expanded, ensure_ascii=False).encode()) < 140000
    encoder = json.JSONEncoder.iterencode
    consumed = []

    def track(self, value):
        for part in encoder(self, value):
            consumed.append(len(part))
            yield part

    monkeypatch.setattr(json.JSONEncoder, 'iterencode', track)
    assert compact.bounded_ascii(expanded, 140000) is None
    assert 140000 < sum(consumed) < 220000


@pytest.mark.parametrize('which', ['encoded', 'journal', 'decoded'])
def test_appended_payload_stops_early_at_each_remaining_bound(ledger, monkeypatch, which):
    store, tx = ledger
    raw = store.export_compact_budget_files('personal')[NAME]
    database, audit, _ = compact.LENGTHS.unpack_from(body(raw))
    store.edit_transaction('personal', tx, note='First frame')
    first = store.export_budget_files()[NAME]
    store.edit_transaction('personal', tx, note='Café 🌿')
    second = store.export_budget_files()[NAME]
    entries = journal.read(second)[1][-1:]
    plain = json.dumps(entries, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()
    frame = len(plain).to_bytes(8, 'big') + sha256(plain).digest() + plain
    assert second == first + frame
    owner, attribute, bound = {
        'encoded': (journal, 'MAX_BYTES', len(second)),
        'journal': (journal, 'MAX_JOURNAL_BYTES', len(second) - len(raw)),
        'decoded': (compact, 'MAX_DECODED_BYTES', database + audit + len(second) - len(raw)),
    }[which]
    monkeypatch.setattr(owner, attribute, bound)
    assert journal.append(first, entries, 1) == second
    monkeypatch.setattr(owner, attribute, bound - 1)
    assert journal.append(first, entries, 1) is None
    # Touching the last entry during JSON encoding would be an error. The
    # preceding eligible entries alone already exceed the remaining bytes.
    last = {**entries[0], 'unencodable': object()}
    assert journal.append(first, entries * 10 + [last], 1) is None
    monkeypatch.setattr(owner, attribute, bound - len(plain))
    assert journal.append(first, [last], 1) is None


def test_history_free_image_above_database_limit_stays_pending(ledger, tmp_path, monkeypatch):
    from whab.budgets.session import BudgetSession

    store, tx = ledger
    store.db.execute("DELETE FROM budget_history WHERE workspace='personal'")
    session = BudgetSession.create(tmp_path / 'budget', 'sandbox', 'Paper')
    session.bind(store)
    before = session.path.read_bytes()
    prior = session.files.copy()
    raw = store.export_budget_files()[NAME]
    assert 'history' not in portable.read_files({NAME: raw})
    monkeypatch.setattr(portable, 'MAX_DATABASE_BYTES', len(body(raw)) - 1)
    session.checkpoint()
    assert session.status == 'pending' and session.path.read_bytes() == before
    assert session.files == prior and store.get_receipt('personal', tx) == png()
    with pytest.raises(StoreError, match='size limit'):
        store.export_compact_budget_files('personal')


def test_appended_frames_consume_both_limits_and_reject_corruption(ledger, monkeypatch):
    store, tx = ledger
    raw = store.export_compact_budget_files('personal')[NAME]
    database, audit, _ = compact.LENGTHS.unpack_from(body(raw))
    store.edit_transaction('personal', tx, note='New')
    full = store.export_budget_files()[NAME]
    assert full.startswith(raw)
    entry = journal.read(full)[1]
    limit = database + audit + len(full) - len(raw)
    monkeypatch.setattr(compact, 'MAX_DECODED_BYTES', limit)
    assert portable.read_files({NAME: full}) == store.export_budget()
    assert journal.append(raw, entry, 0) == full
    for broken in (full[:-1], full[:-1] + bytes([full[-1] ^ 1]), full + full[len(raw):]):
        with pytest.raises(StoreError):
            portable.read_files({NAME: broken})
    monkeypatch.setattr(compact, 'MAX_DECODED_BYTES', limit - 1)
    assert journal.append(raw, entry, 0) is None
    with pytest.raises(StoreError, match='lengths'):
        portable.read_files({NAME: full})


def test_lengths_checked_before_inflation_and_no_nested_images(ledger, monkeypatch):
    store, _ = ledger
    raw = store.export_compact_budget_files('personal')[NAME]
    data = body(raw)
    size, audit, encoded = compact.LENGTHS.unpack_from(data)
    with monkeypatch.context() as patch:
        def forbidden(*args):
            pytest.fail('Invalid framing must fail before allocating decoded bytes')

        patch.setattr(compact, '_inflate', forbidden)
        for layout in ((99, audit, encoded), (portable.MAX_DATABASE_BYTES + 1, audit, encoded),
                       (size, 2**64 - 1, encoded), (size, audit, 0), (size, audit, len(data)),
                       (size, 0, encoded), (size, audit, len(data) - compact.LENGTHS.size)):
            bad = compact.LENGTHS.pack(*layout) + data[compact.LENGTHS.size:]
            with pytest.raises(StoreError, match='lengths'):
                portable.read_files(envelope(bad))
        with pytest.raises(StoreError, match='lengths'):
            portable.read_files(envelope(b'tiny'))
        with pytest.raises(StoreError, match='damaged'):
            portable.read_files({NAME: raw[:-1] + bytes([raw[-1] ^ 1])})
    with pytest.raises(StoreError, match='invalid'):
        portable.read_files(envelope(compact.pack(raw, None, limit=len(raw) * 2)))


def test_exact_stream_lengths_trailers_and_checksums(ledger):
    store, _ = ledger
    data = body(store.export_compact_budget_files('personal')[NAME])
    size, audit, encoded = compact.LENGTHS.unpack_from(data)
    for layout in ((size - 1, audit, encoded), (size + 1, audit, encoded),
                   (size, audit - 1, encoded), (size, audit + 1, encoded),
                   (size, audit, encoded - 1), (size, audit, encoded + 1)):
        with pytest.raises(StoreError):
            portable.read_files(envelope(compact.LENGTHS.pack(*layout) + data[compact.LENGTHS.size:]))
    for tail in (b'x', zlib.compress(b'')):
        with pytest.raises(StoreError):
            portable.read_files(envelope(bytes(data) + tail))
    with pytest.raises(StoreError):
        portable.read_files(envelope(data[:-1]))
    with pytest.raises(StoreError):
        compact.read_history(zlib.compress(b'{"a":1,"a":2}'), 13)


def test_imported_last_id_named_baseline_cannot_select_the_initial_state(ledger):
    from whab.domain.history import digest, snapshot_at, validate_history

    store, tx = ledger
    store.edit_transaction('personal', tx, note='Latest')
    snapshot = store.export_budget()
    audit = snapshot['history']
    last = audit['entries'][-1]
    last['id'] = 'baseline'
    last['hash'] = digest({k: v for k, v in last.items() if k != 'hash'})
    assert validate_history(audit, final_snapshot=snapshot) == audit
    assert snapshot_at(audit, 'baseline') == audit['baseline']
    data = body(store.export_compact_budget_files('personal')[NAME])
    image, _, _ = compact.unpack(data, database_limit=portable.MAX_DATABASE_BYTES, journal_bytes=0)
    files = envelope(compact.pack(image, audit, limit=journal.MAX_BYTES))
    assert portable.read_files(files, with_receipts=True) == (snapshot, [(tx, png())])


def test_reject_dual_history_or_a_valid_history_for_another_ledger(ledger):
    store, tx = ledger
    ordinary = body(store.export_budget_files()[NAME])
    data = body(store.export_compact_budget_files('personal')[NAME])
    image, _, _ = compact.unpack(data, database_limit=portable.MAX_DATABASE_BYTES, journal_bytes=0)
    with closing(sqlite3.connect(':memory:')) as db:
        db.deserialize(image)
        assert db.execute('SELECT COUNT(*) FROM budget_history').fetchone()[0] == 0
    store.edit_transaction('personal', tx, note='Different')
    other = store.export_budget()['history']
    for base, error in ((ordinary, 'only in its audit'), (image, 'detached audit')):
        with pytest.raises(StoreError, match=error):
            portable.read_files(envelope(compact.pack(base, other, limit=journal.MAX_BYTES)))
    store.db.execute("UPDATE transactions SET note='Untracked' WHERE id=?", (tx,))
    with pytest.raises(StoreError, match='detached audit'):
        store.export_compact_budget_files('personal')


def test_incompressible_content_and_decode_limits_fail_closed(ledger, monkeypatch):
    store, _ = ledger
    before = store.export_budget()
    data = body(store.export_compact_budget_files('personal')[NAME])
    size, audit, _ = compact.LENGTHS.unpack_from(data)
    monkeypatch.setattr(compact, 'MAX_DECODED_BYTES', size + audit - 1)
    with pytest.raises(StoreError, match='size limit'):
        store.export_compact_budget_files('personal')
    with pytest.raises(StoreError, match='size limit'):
        compact.check_final_size(size, before['history'])
    entropy = random.Random(42).randbytes(80000)
    with pytest.raises(StoreError, match='size limit'):
        compact.pack(entropy, None, limit=4096)
    with pytest.raises(StoreError, match='size limit'):
        compact.pack(b'a' * 1000, None, limit=compact.LENGTHS.size + 3)
    assert store.export_budget() == before
