"""Versioned, bounded portable snapshots with checksummed financial changes.

Only sanitized SQLite images enter this envelope. The native database is never
copied. A complete envelope travels inside the ordinary atomic WHAB ZIP save;
there is no sidecar and no acknowledged change waiting for a future snapshot.
"""

import json
from hashlib import sha256

from whab.plugins import StoreError

from . import portable_compact

MAGIC = b'WHAB-SQLITE-4\x00\r\n'
MAGICS = (MAGIC, portable_compact.MAGIC)
MAX_BYTES = 50 * 1024 * 1024
MAX_JOURNAL_BYTES = 4 * 1024 * 1024
MAX_FRAMES = 512
HEADER_BYTES = len(MAGIC) + 8 + 32
FRAME_HEADER_BYTES = 8 + 32
OPERATIONS = frozenset({'edit_transaction', 'edit_transaction_details', 'update_account',
                        'edit_transactions', 'classify_accounts', 'change_transactions',
                        'review_transactions', 'append_transaction_note', 'match_transfers',
                        'void_transactions', 'unvoid_transactions'})


def snapshot(raw, *, magic=MAGIC):
    """Wrap a validated image; older image-only readers reject the new magic."""
    if len(raw) + HEADER_BYTES > MAX_BYTES:
        raise StoreError('This SQLite budget exceeds the portable database size limit.')
    return magic + len(raw).to_bytes(8, 'big') + sha256(raw).digest() + raw


def append(raw, entries, frames, *, limit=MAX_BYTES):
    """Return a complete new envelope, or request compaction for large changes."""
    if not raw.startswith(MAGICS) or frames >= MAX_FRAMES:
        return None
    if not entries or any('snapshot' in entry or entry['operation'] not in OPERATIONS
                          or any(change['path'][0] not in {'accounts', 'transactions'}
                                 or change['before'] is None or change['after'] is None
                                 for change in entry['changes']) for entry in entries):
        return None
    base_end = HEADER_BYTES + int.from_bytes(raw[len(MAGIC):len(MAGIC) + 8], 'big')
    journal_bytes = len(raw) - base_end
    room = min(min(limit, MAX_BYTES) - len(raw), MAX_JOURNAL_BYTES - journal_bytes)
    if raw.startswith(portable_compact.MAGIC):
        room = min(room, portable_compact.remaining(raw, HEADER_BYTES, journal_bytes))
    if room <= FRAME_HEADER_BYTES:
        return None
    payload = portable_compact.bounded_ascii(entries, room - FRAME_HEADER_BYTES, sort_keys=True)
    if payload is None:
        return None
    return b''.join((raw, len(payload).to_bytes(8, 'big'), sha256(payload).digest(), payload))


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate journal field')
        result[key] = value
    return result


def read(raw):
    """Authenticate all bytes and framing before treating any record as data."""
    try:
        if type(raw) is not bytes or not raw.startswith(MAGICS) or not HEADER_BYTES <= len(raw) <= MAX_BYTES:
            raise ValueError()
        size = int.from_bytes(raw[len(MAGIC):len(MAGIC) + 8], 'big')
        end = HEADER_BYTES + size
        if end > len(raw) or len(raw) - end > MAX_JOURNAL_BYTES:
            raise ValueError()
        base = memoryview(raw)[HEADER_BYTES:end]
        if sha256(base).digest() != raw[len(MAGIC) + 8:HEADER_BYTES]:
            raise ValueError()
        if raw.startswith(MAGIC):
            if size < 100 or base[:16] != b'SQLite format 3\x00':
                raise ValueError()
            base = bytes(base)
        entries = []
        frames = 0
        while end < len(raw):
            if len(raw) - end < FRAME_HEADER_BYTES or frames >= MAX_FRAMES:
                raise ValueError()
            size = int.from_bytes(raw[end:end + 8], 'big')
            expected = raw[end + 8:end + FRAME_HEADER_BYTES]
            end += FRAME_HEADER_BYTES
            if not 1 <= size <= MAX_JOURNAL_BYTES or end + size > len(raw):
                raise ValueError()
            payload = raw[end:end + size]
            if sha256(payload).digest() != expected:
                raise ValueError()
            changes = json.loads(payload, object_pairs_hook=_unique,
                                 parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            if type(changes) is not list or not changes:
                raise ValueError()
            entries.extend(changes)
            end += size
            frames += 1
        return base, entries
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise StoreError('This SQLite portable journal is invalid or damaged.') from None
