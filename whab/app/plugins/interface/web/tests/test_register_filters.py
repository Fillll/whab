"""Public register reads, bookmarks and presentation in a fictional budget."""

import json
import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from tests.receipt_images import png

ADDRESS = "/budgets/home/transactions/2026-11"
FRAGMENT = "X-WHAB-Transactions-Fragment"


def names(response):
    assert response.status_code == 200
    return [unescape(value) for value in re.findall(r'data-merchant="([^"]+)"', response.text)]


def account(store, name="Garden", currency="USD"):
    return store.add_account("personal", {"name": name, "currency": currency, "type": "depository", "balance": 0})


def add(store, wallet, name, *, category=None, amount=200, day="2026-11-01"):
    return store.add_transaction("personal", {
        "accountId": wallet, "date": day, "merchant": name, "amount": amount, "categoryId": category,
    })


def test_full_choices_scoped_and_repeated_filters_survive_direct_stream_and_sidebar_summary(client, store):
    wallet = account(store)
    other = account(store, "Forest")
    add(store, other, "Wrong account")
    add(store, wallet, "Earlier", day="2026-10-31")
    add(store, account(store, "Euro", "EUR"), "Wrong currency")
    for index in range(153):
        add(store, wallet, f"Market {index:03}", category="groceries" if index % 2 else None)
    params = [("accounts", wallet), ("sort", "tags:desc"), ("sort", "merchant:asc"),
              ("tx_category", "groceries"), ("tx_category", "unavailable"), ("tx_uncategorized", "1")]
    first = client.get(ADDRESS, params=params)
    assert names(first) == [f"Market {i:03}" for i in range(100)]
    assert 'data-stream-count="153"' in first.text and 'data-filter-group="' in first.text
    assert re.findall(r'data-column-filter="(\w+)"', first.text) == [
        "date", "account", "receipt", "merchant", "category", "tags", "note", "amount", "currency", "reviewed",
    ]
    assert first.text.count("data-transaction-sort=") == 9
    assert 'data-transaction-sort="receipt"' not in first.text
    assert 'data-private-amount name="tx_min"' in first.text and 'data-private-amount name="tx_max"' in first.text
    next_url = unescape(re.search(r'data-stream-next="([^"]+)"', first.text)[1])
    assert parse_qs(urlsplit(next_url).query)["tx_category"] == ["groceries", "unavailable"]
    second = client.get(next_url, headers={FRAGMENT: "1"})
    assert names(second) == [f"Market {i:03}" for i in range(100, 153)]
    omitted = client.get(ADDRESS, params=[*params, ("tx_except_payee", "Market 000"), ("tx_except_payee", "Market 152")])
    assert 'data-stream-count="151"' in omitted.text
    assert names(omitted)[0] == "Market 001"
    assert 'data-column-filter="merchant" data-filter-active' in omitted.text
    params.extend([("tx_payee", "Market 151"), ("tx_payee", "Market 152")])
    options = client.get(ADDRESS, params=params, headers={FRAGMENT: "payees"})
    assert options.headers["cache-control"] == "no-store"
    assert options.json() == {"payees": [f"Market {i:03}" for i in range(153)]}
    for headers in ({FRAGMENT: "1"}, {FRAGMENT: "summary"}, {"X-WHAB-Page-Fragment": "1"}):
        response = client.get(ADDRESS, params=params, headers=headers)
        context = json.loads(unescape(re.search(r'data-page-context="([^"]+)"', response.text)[1]))
        canonical = context["canonicalUrl"]
        query = parse_qs(urlsplit(canonical).query)
        assert query["tx_category"] == ["groceries", "unavailable"]
        assert query["tx_payee"] == ["Market 151", "Market 152"]
        assert query["sort"] == ["tags:desc", "merchant:asc"]
        assert names(response) == ([] if headers.get(FRAGMENT) == "summary" else query["tx_payee"])
    assert names(client.get(canonical)) == ["Market 151", "Market 152"]
    assert client.get(ADDRESS, params={"account": "missing"}, headers={FRAGMENT: "payees"}).status_code == 404
    assert client.get(ADDRESS, params=[("tx_payee", "A")] * 129).status_code == 400
    assert client.get(ADDRESS, params={"tx_category": "x" * 4097}).status_code == 400


def test_receipt_presence_uses_only_the_optional_index_and_zero_results_keep_controls(client, store, monkeypatch):
    wallet = account(store)
    first = add(store, wallet, "School")
    add(store, wallet, "Garden")
    result = client.put(f"/api/transactions/{first}/receipt?workspace=personal",
                        content=png(), headers={"content-type": "image/png"})
    assert result.status_code == 200
    receipts = client.app.state.receipt_service

    def unrelated(*args):
        raise AssertionError("A presence filter must not read files")

    monkeypatch.setattr(receipts.store, "get_receipt", unrelated)
    assert names(client.get(ADDRESS + "?tx_receipt=yes")) == ["School"]
    assert names(client.get(ADDRESS + "?tx_receipt=no")) == ["Garden"]
    empty = client.get(ADDRESS + "?tx_receipt=no&tx_payee=School&sort=tags:asc")
    assert not names(empty)
    assert 'data-column-filter="receipt" data-filter-active' in empty.text
    assert "data-clear-register-filters" in empty.text and "No matching transactions" in empty.text
    monkeypatch.setattr(receipts, "supported", False)
    assert 'data-column-filter="receipt"' not in client.get(ADDRESS).text
    assert client.get(ADDRESS + "?tx_receipt=yes").status_code == 400


def test_alphabetical_tag_sort_intersects_with_saved_category_without_changing_assignments(client, store):
    wallet = account(store)
    one = store.add_category("personal", {"name": "Books", "group": "Study", "target": 0})
    two = store.add_category("personal", {"name": "Books", "group": "Travel", "target": 0})
    first = add(store, wallet, "A & B", category=one, amount=301)
    second = add(store, wallet, "Paper", category=two, amount=302)
    third = add(store, wallet, "Market", amount=303)
    add(store, wallet, "Untagged", amount=400)

    def tags(action, **fields):
        response = client.post("/api/transaction-tags", json={"workspace": "personal", "action": action, **fields})
        assert response.status_code == 200

    for tag in ("Work", "Art", "School"):
        tags("create", name=tag)
    for identifier, labels in [(first, ["Work", "Art"]), (second, ["Art", "Work"]), (third, ["School"])]:
        tags("assign", transactionIds=[identifier], tags=labels)
    before = store.export_budget("personal")
    response = client.get(ADDRESS + "?sort=tags:asc&sort=amount:asc")
    assert names(response) == ["Paper", "A & B", "Market", "Untagged"]
    assert "Edit tags for A &amp; B, Art, Work" in response.text
    assert names(client.get(ADDRESS + "?sort=tags:desc&sort=amount:desc")) == ["Market", "A & B", "Paper", "Untagged"]
    assert names(client.get(ADDRESS + f"?tx_category={one}&tag=Work&tag=School")) == ["A & B"]
    assert names(client.get(ADDRESS + "?tag=Work&tag=School&exclude_tag=Art")) == ["Market"]
    assert names(client.get(ADDRESS + "?tx_uncategorized=1&untagged=1")) == ["Untagged"]
    assert names(client.get(ADDRESS + "?tx_min=-3.02&tx_max=-3.01&sort=amount:desc")) == ["A & B", "Paper"]
    assert names(client.get(ADDRESS + "?tx_no_payees=1")) == []
    assert store.export_budget("personal") == before
