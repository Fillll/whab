"""Bounded v5 snapshot body inside the checksummed SQLite journal envelope."""

import io
import json
import struct
import zlib

from whab.plugins import StoreError
from whab.plugins.storage_transfer import MAX_LOCAL_TRANSFER_BYTES, read_storage_json

MAGIC = b'WHAB-SQLITE-5\x00\r\n'
MAX_DECODED_BYTES = MAX_LOCAL_TRANSFER_BYTES
# Decoded database length, decoded history length and encoded database length.
# The remainder of the authenticated base is exactly one history stream, if present.
LENGTHS = struct.Struct('>QQQ')
_CHUNK = 64 * 1024


def _oversize():
    raise StoreError('This SQLite budget exceeds the portable database size limit.')


def _history_chunks(history):
    """Stream compact sorted UTF-8 without a full second JSON string."""
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
    block = bytearray()
    for part in encoder.iterencode(history):
        block.extend(part.encode('utf-8'))
        if len(block) >= _CHUNK:
            yield block
            block = bytearray()
    yield block


def bounded_ascii(value, limit, *, sort_keys=False):
    """Preserve v4 text and sorted journal bytes. Reject before buffering excess."""
    encoder = json.JSONEncoder(ensure_ascii=True, sort_keys=sort_keys, allow_nan=False, separators=(',', ':'))
    output = io.BytesIO()
    for part in encoder.iterencode(value):
        if output.tell() + len(part) > limit:
            return None
        output.write(part.encode('ascii'))
    return output.getvalue()


def _compress(output, parts, decoded_limit, encoded_limit):
    compressor = zlib.compressobj(level=3)
    size = 0
    for part in parts:
        size += len(part)
        if size > decoded_limit:
            _oversize()
        output.write(compressor.compress(part))
        if output.tell() > encoded_limit:
            _oversize()
    output.write(compressor.flush())
    if output.tell() > encoded_limit:
        _oversize()
    return size


def pack(database, history, *, limit):
    """Write no second copy of history in SQLite or in a separate archive member."""
    output = io.BytesIO()
    output.write(bytes(LENGTHS.size))
    view = memoryview(database)
    parts = (view[i:i + _CHUNK] for i in range(0, len(view), _CHUNK))
    size = _compress(output, parts, MAX_DECODED_BYTES, limit)
    encoded = output.tell() - LENGTHS.size
    audit = _compress(output, _history_chunks(history), MAX_DECODED_BYTES - size, limit) if history else 0
    output.seek(0)
    output.write(LENGTHS.pack(size, audit, encoded))
    return output.getvalue()


def remaining(raw, offset, journal_bytes):
    database, audit, _ = LENGTHS.unpack_from(raw, offset)
    # A first edit needs a real baseline. Rebuild to measure it, rather than
    # implicitly constructing an uncounted copy of all rows during replay.
    return MAX_DECODED_BYTES - database - audit - journal_bytes if audit else 0


def _inflate(data, size):
    """Bound both incoming chunks and output, including the final zlib trailer."""
    decoder = zlib.decompressobj()
    output = io.BytesIO()
    try:
        for start in range(0, len(data), _CHUNK):
            part = data[start:start + _CHUNK]
            while part:
                output.write(decoder.decompress(part, min(_CHUNK, size - output.tell() + 1)))
                if output.tell() > size or decoder.unused_data:
                    raise ValueError()
                part = decoder.unconsumed_tail
        if not decoder.eof or output.tell() != size:
            raise ValueError()
    except (ValueError, zlib.error):
        raise StoreError('Invalid compressed SQLite snapshot.') from None
    return output.getvalue()


def unpack(body, *, database_limit, journal_bytes):
    """Validate the entire layout before inflation. Decode the audit after SQLite closes."""
    if len(body) < LENGTHS.size:
        raise StoreError('Invalid compact SQLite snapshot lengths.')
    database, audit, encoded = LENGTHS.unpack_from(body)
    end = LENGTHS.size + encoded
    if (not 100 <= database <= database_limit or database + audit + journal_bytes > MAX_DECODED_BYTES
            or not encoded or end > len(body) or bool(audit) != (end < len(body))
            or not audit and journal_bytes):
        raise StoreError('Invalid compact SQLite snapshot lengths.')
    view = memoryview(body)
    return _inflate(view[LENGTHS.size:end], database), view[end:], audit


def read_history(data, size):
    from whab.domain.history import validate_history

    history = read_storage_json(_inflate(data, size), limit=size)
    return validate_history(history)


def check_final_size(database_size, history):
    """Count the actual normalized, replayed audit even for noncanonical input."""
    for block in _history_chunks(history):
        database_size += len(block)
        if database_size > MAX_DECODED_BYTES:
            _oversize()
