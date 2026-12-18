"""RentCast requests, money conversion and failures, over a fictional transport."""

import logging
from urllib.parse import quote, quote_plus

import httpx
import pytest
from whab_plugin_home_value.rentcast import DetailsError, Estimate, fetch_estimate

from whab.plugins import StoreError

ADDRESS = "12 Example St, Springfield, IL 62701"
KEY = "fictional-rentcast-key"
UNUSABLE = "RentCast returned no usable estimate. The last value was kept."
NOT_FOUND = "RentCast found no estimate for this address. Check the address and try again."
REFUSED = "RentCast refused the key. Check the key and your RentCast plan."
LIMITED = "RentCast is limiting requests. Try again later."
UNREACHABLE = "RentCast could not be reached. The last value was kept."


def lookup(reply):
    handler = reply if callable(reply) else lambda request: reply
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return fetch_estimate(ADDRESS, KEY, client=client)


def test_request_and_money():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"price": 405000, "priceRangeLow": 372000, "priceRangeHigh": 438000})

    assert lookup(handler) == Estimate(40500000, 37200000, 43800000)
    request, = seen
    assert (request.method, request.url.scheme, request.url.host, request.url.path) == (
        "GET", "https", "api.rentcast.io", "/v1/avm/value")
    assert dict(request.url.params) == {"address": ADDRESS}
    assert request.headers["X-Api-Key"] == KEY


def test_cents_round_half_up():
    assert lookup(httpx.Response(200, json={"price": 1000.125})).value == 100013


@pytest.mark.parametrize("extra", [
    {}, {"priceRangeLow": 372000}, {"priceRangeLow": 438000, "priceRangeHigh": 372000},
    {"priceRangeLow": "low", "priceRangeHigh": 438000},
])
def test_unusable_range_is_left_out(extra):
    assert lookup(httpx.Response(200, json={"price": 405000, **extra})) == Estimate(40500000, None, None)


@pytest.mark.parametrize("body", [
    "{}", "[]", *('{"price": %s}' % value for value in ("null", "0", "-1", "true", '"405000"', "NaN", "1e400", "1e30")),
])
def test_unusable_price(body):
    with pytest.raises(StoreError) as failure:
        lookup(httpx.Response(200, text=body))
    assert str(failure.value) == UNUSABLE


def timeout(request):
    raise httpx.ReadTimeout("SECRET-BODY " + str(request.url), request=request)


@pytest.mark.parametrize("reply,message", [
    *((httpx.Response(code, text="SECRET-BODY"), message) for code, message in (
        (400, NOT_FOUND), (404, NOT_FOUND), (401, REFUSED), (403, REFUSED), (429, LIMITED),
        (500, UNREACHABLE), (504, UNREACHABLE), (200, UNREACHABLE))),
    (httpx.Response(302, headers={"Location": "https://elsewhere.example.org/SECRET-BODY"}), UNREACHABLE),
    (httpx.Response(200, content=b'"' + b"x" * (1024 * 1024) + b'"'), UNREACHABLE),
    (httpx.Response(200, content=b"\xff\xfe"), UNREACHABLE),
    (timeout, UNREACHABLE),
])
def test_failures_use_our_words(reply, message):
    with pytest.raises(StoreError) as failure:
        lookup(reply)
    assert str(failure.value) == message
    # A traceback must not print the provider's own error beside ours.
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None or failure.value.__suppress_context__


@pytest.mark.parametrize("code,lasting", [
    (400, True), (404, True), (401, True), (403, True), (429, False), (500, False), (504, False),
])
def test_only_a_refused_key_or_address_needs_new_details(code, lasting):
    with pytest.raises(StoreError) as failure:
        lookup(httpx.Response(code))
    assert isinstance(failure.value, DetailsError) is lasting


def test_nothing_private_is_logged(caplog):
    caplog.set_level(logging.DEBUG)
    lookup(httpx.Response(200, json={"price": 405000}))
    with pytest.raises(StoreError):
        lookup(httpx.Response(500))
    written = " ".join(record.getMessage() for record in caplog.records)
    for private in (ADDRESS, quote(ADDRESS), quote_plus(ADDRESS), "Springfield", KEY):
        assert private not in written
    # Other requests in the same process keep their ordinary logging.
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200))) as client:
        client.get("https://example.org/ordinary")
    assert "https://example.org/ordinary" in caplog.text


def test_owned_client_is_private_and_bounded(monkeypatch):
    created = []
    original = httpx.Client

    def client(**options):
        created.append(options)
        return original(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"price": 1})))

    monkeypatch.setattr(httpx, "Client", client)
    assert fetch_estimate(ADDRESS, KEY) == Estimate(100, None, None)
    assert created == [{"timeout": 15, "follow_redirects": False, "trust_env": False}]
