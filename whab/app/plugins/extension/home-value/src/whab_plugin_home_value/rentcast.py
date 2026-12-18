"""One RentCast value lookup; the address and key never reach logs or errors."""

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from threading import get_ident

import httpx

from whab.plugins import StoreError

URL = "https://api.rentcast.io/v1/avm/value"
MAX_BYTES = 1024 * 1024
MAX_DOLLARS = 10**12
UNREACHABLE = "RentCast could not be reached. The last value was kept."
_NOT_FOUND = "RentCast found no estimate for this address. Check the address and try again."
_REFUSED = "RentCast refused the key. Check the key and your RentCast plan."
_FAILURES = {
    400: _NOT_FOUND, 404: _NOT_FOUND, 401: _REFUSED, 403: _REFUSED,
    429: "RentCast is limiting requests. Try again later.",
}


class DetailsError(StoreError):
    """RentCast answered, and asking again with the same key and address won't help."""


@dataclass(frozen=True, slots=True)
class Estimate:
    """Integer US cents, with a likely range when RentCast supplies a usable one."""

    value: int
    low: int | None
    high: int | None


@contextmanager
def _unlogged():
    """httpx logs each full URL, which holds the address; drop only this thread's records."""
    logger, owner = logging.getLogger("httpx"), get_ident()

    def other_threads(record):
        return record.thread != owner

    logger.addFilter(other_threads)
    try:
        yield
    finally:
        logger.removeFilter(other_threads)


def _cents(amount):
    if type(amount) not in (int, float) or not 0 < amount <= MAX_DOLLARS:
        return None
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1), ROUND_HALF_UP)) or None


def _read(client, address, key):
    with client.stream("GET", URL, params={"address": address},
                       headers={"X-Api-Key": key, "Accept": "application/json"}) as response:
        if response.status_code != 200:
            message = _FAILURES.get(response.status_code, UNREACHABLE)
            raise (DetailsError if message in (_NOT_FOUND, _REFUSED) else StoreError)(message)
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw += chunk
            if len(raw) > MAX_BYTES:
                raise StoreError(UNREACHABLE)
        return json.loads(raw)


def fetch_estimate(address: str, key: str, *, client: httpx.Client | None = None) -> Estimate:
    if client is None:
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as owned:
            return fetch_estimate(address, key, client=owned)
    try:
        with _unlogged():
            body = _read(client, address, key)
    except StoreError:
        raise
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        raise StoreError(UNREACHABLE) from None
    body = body if type(body) is dict else {}
    value, low, high = (_cents(body.get(name)) for name in ("price", "priceRangeLow", "priceRangeHigh"))
    if value is None:
        raise StoreError("RentCast returned no usable estimate. The last value was kept.")
    if low is None or high is None or low > high:
        low = high = None
    return Estimate(value, low, high)
