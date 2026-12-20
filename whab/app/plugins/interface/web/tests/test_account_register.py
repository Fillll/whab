"""Account links select a scoped, all-date register rather than account management."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest


def register_rows(text):
    return re.findall(r'<tr class="transaction-row"(.*?)</tr>', text, re.S)


def test_sidebar_accounts_open_all_dates_and_keep_account_management_separate(client, store):
    first = store.add_account("personal", {
        "name": "First wallet", "type": "depository", "balance": 10000,
    })
    second = store.add_account("personal", {
        "name": "Second wallet", "type": "investment", "balance": 20000, "onBudget": False,
    })
    for identifier, month, merchant in (
        (first, "2026-09", "Earlier first purchase"),
        (first, "2026-10", "Current first purchase"),
        (second, "2026-09", "Other account purchase"),
    ):
        store.add_transaction("personal", {
            "accountId": identifier, "date": month + "-05", "merchant": merchant,
            "amount": 500, "categoryId": None,
        })
    management = client.get("/budgets/home/accounts/2026-10/usd").text
    account_links = re.findall(r'<a class="sidebar-account" href="([^"]+)"', management)
    assert len(account_links) == 2
    address = urlsplit(unescape(account_links[0]))
    assert address.path == "/budgets/my-budget/first-wallet/transactions/current-month"
    assert parse_qs(address.query) == {"all_dates": ["true"]}
    assert 'href="/budgets/my-budget/accounts"' in management
    register = client.get(unescape(account_links[0])).text
    rows = register_rows(register)
    assert len(rows) == 2
    assert any("Earlier first purchase" in row for row in rows)
    assert any("Current first purchase" in row for row in rows)
    assert all("Other account purchase" not in row for row in rows)
    assert re.search(r'<h1\b[^>]*>First wallet</h1>', register)
    assert f'<option value="{first}" selected>First wallet</option>' in register
    assert 'id="transaction-period-toggle"' in register and 'data-period-label>All</span>' in register
    assert 'id="transaction-count" class="transaction-count" role="status">2 transactions</span>' in register
    assert re.search(r'<a class="sidebar-account"[^>]*href="[^"]*/first-wallet/transactions/current-month\?all_dates=true"[^>]*aria-current="page"', register)
    monthly = client.get(f"/budgets/home/transactions/2026-10/usd?account={first}").text
    assert len(register_rows(monthly)) == 1
    assert "Earlier first purchase" not in monthly
    assert 'id="transaction-count" class="transaction-count" role="status">1 transaction</span>' in monthly
    off_budget = client.get(unescape(account_links[1])).text
    assert "Other account purchase" in off_budget
    assert re.search(r'<h1\b[^>]*>Second wallet</h1>', off_budget)


def test_account_register_is_currency_and_budget_scoped_and_can_show_all_accounts(client, store):
    usd = store.add_account("personal", {
        "name": "Dollar wallet", "type": "depository", "balance": 10000,
    })
    eur = store.add_account("personal", {
        "name": "Euro wallet", "type": "depository", "balance": 10000, "currency": "EUR",
    })
    for identifier, merchant in ((usd, "Dollar purchase"), (eur, "Euro purchase")):
        store.add_transaction("personal", {
            "accountId": identifier, "date": "2026-09-05", "merchant": merchant,
            "amount": 100, "categoryId": None,
        })
    for query in ("all_dates=true", f"all_dates=true&account={eur}", "all_dates=true&account=unknown"):
        response = client.get("/budgets/home/transactions/2026-10/usd?" + query)
        assert response.status_code == 200
        assert "Dollar purchase" in response.text and "Euro purchase" not in response.text
        assert re.search(r'<h1\b[^>]*>Transactions</h1>', response.text)
    euro = client.get(f"/budgets/home/transactions/2026-10/eur?all_dates=true&account={eur}")
    assert "Euro purchase" in euro.text and "Dollar purchase" not in euro.text
    demo = client.get(f"/budgets/demo/transactions/2026-10/usd?all_dates=true&account={usd}")
    assert demo.status_code == 200
    assert "Dollar purchase" not in demo.text and "Euro purchase" not in demo.text
    assert re.search(r'<h1\b[^>]*>Transactions</h1>', demo.text)
    assert client.get("/budgets/home/transactions/2026-10/usd?all_dates=invalid").status_code == 400


def test_empty_account_register_explains_the_selected_account(client, store):
    identifier = store.add_account("personal", {
        "name": "Empty <wallet>", "type": "depository", "balance": 0,
    })
    text = client.get(
        f"/budgets/home/transactions/current-month/usd?account={identifier}&all_dates=true"
    ).text
    assert re.search(r'<h1\b[^>]*>Empty &lt;wallet&gt;</h1>', text)
    assert "This account has no transactions." in text
    assert not register_rows(text)


def test_account_register_skips_envelope_projection_and_reuses_category_choices(client, store, monkeypatch):
    account = store.add_account("personal", {"name": "Fast account", "type": "depository", "balance": 0})
    for index in range(12):
        store.add_transaction("personal", {
            "accountId": account, "date": "2026-10-05", "merchant": f"Synthetic {index}",
            "amount": 100, "categoryId": "groceries",
        })
    def unrelated(*args, **kwargs):
        raise AssertionError("Transaction pages must not calculate envelope histories")
    monkeypatch.setattr(store, "workspace", unrelated)
    monkeypatch.setattr(store, "state", unrelated)
    text = client.get(
        f"/budgets/home/transactions/2026-10/usd?account={account}&all_dates=true",
        headers={"X-WHAB-Transactions-Fragment": "1"},
    ).text
    assert len(register_rows(text)) == 12
    assert text.count('<template data-transaction-categories>') == 1
    assert text.count('<optgroup label="Everyday" data-filter-group="') == 1
    assert text.count('data-category-options-lazy') == 13
    options = re.search(r'<template data-transaction-categories>(.*?)</template>', text, re.S)[1]
    assert '<option value="groceries" data-filter-name="Groceries" data-category-kind="expense">Everyday ⟩ Groceries</option>' in options
    for row in register_rows(text):
        category = re.search(r'<select name="categoryId"[^>]*>(.*?)</select>', row, re.S)[1]
        assert len(re.findall(r'<option\b', category)) == 2
        assert '<option data-category-kind="expense" value="groceries" selected>Everyday ⟩ Groceries</option>' in category


def test_large_register_searches_unrendered_transactions_and_preserves_page_filters(client, store):
    account = store.add_account("personal", {"name": "Large wallet", "type": "depository", "balance": 0})
    for index in range(205):
        store.add_transaction("personal", {
            "accountId": account, "date": "2026-10-05", "merchant": f"Purchase {index:03}",
            "amount": 100, "categoryId": None,
        })
    path = f"/budgets/home/transactions/2026-10/usd?account={account}&all_dates=true"
    first = client.get(path).text
    assert len(register_rows(first)) == 100
    assert 'id="transaction-count" class="transaction-count" role="status">205 transactions</span>' in first
    assert 'aria-label="Transaction pages"' not in first and "Page 1 of 3" not in first
    assert 'data-stream-next="' in first and 'data-stream-revision="' in first
    assert "100 loaded" in first
    # The same scoped address supplies bounded chunks without visible page controls.
    loaded = list(register_rows(first))
    revisions = [re.search(r'data-stream-revision="([^"]+)"', first)[1]]
    next_url = re.search(r'data-stream-next="([^"]*)"', first)[1]
    while next_url:
        chunk = client.get(unescape(next_url), headers={"X-WHAB-Transactions-Fragment": "1", "X-WHAB-Transactions-Sidebar": "omit"}).text
        batch = register_rows(chunk)
        assert len(batch) <= 100 and 'aria-label="Transaction pages"' not in chunk
        loaded.extend(batch)
        revisions.append(re.search(r'data-stream-revision="([^"]+)"', chunk)[1])
        next_url = re.search(r'data-stream-next="([^"]*)"', chunk)[1]
    identifiers = [re.search(r'data-transaction-id="([^"]+)"', row)[1] for row in loaded]
    assert len(identifiers) == len(set(identifiers)) == 205
    assert all(row.count("data-audit-open") == 1 and "data-audit-open" in row.split('class="account-cell"')[0]
               for row in loaded)

    # A sidebar switch opens a smaller window, then uses that same offset
    # for every continuation. Deep links retain their original page boundaries.
    size = "X-WHAB-Transactions-Page-Size"
    compact = client.get(path, headers={"X-WHAB-Page-Fragment": "1", size: "40"})
    assert size in compact.headers["Vary"]
    batches = []
    while True:
        assert 'data-stream-size="40"' in compact.text
        batches.append(re.findall(r'<tr class="transaction-row" data-transaction-id="([^"]+)"', compact.text))
        next_url = unescape(re.search(r'data-stream-next="([^"]*)"', compact.text)[1])
        if not next_url:
            break
        compact = client.get(next_url, headers={
            "X-WHAB-Transactions-Fragment": "1", "X-WHAB-Transactions-Sidebar": "omit", size: "40",
        })
    assert list(map(len, batches)) == [40, 40, 40, 40, 40, 5]
    assert [key for batch in batches for key in batch] == identifiers
    bookmarked = client.get(path + "&tx_page=2", headers={size: "40"})
    assert identifiers[100] in register_rows(bookmarked.text)[0]
    for invalid in ("0", "200", "bad"):
        result = client.get(path, headers={"X-WHAB-Page-Fragment": "1", size: invalid})
        assert len(register_rows(result.text)) == 100 and 'data-stream-size=' not in result.text
    assert len(set(revisions)) == 1
    assert 'data-transaction-paged="true"' in first
    last = client.get(path + "&tx_page=999").text
    assert len(register_rows(last)) == 5 and "Page 3 of 3" not in last
    assert "5 loaded" in last
    # A query matches the complete account history, including rows absent from page one.
    offscreen = re.search(r'data-merchant="(Purchase \d+)"', register_rows(last)[0])[1]
    searched = client.get(path + "&q=" + offscreen.replace(" ", "+") + "&tx_page=3").text
    assert len(register_rows(searched)) == 1 and offscreen in register_rows(searched)[0]
    assert "1 of 205 transactions" in searched
    assert f'id="transaction-search" value="{offscreen}"' in searched
    assert 'transaction-search-toggle has-search' in searched
    assert 'method="get"' in searched and 'name="all_dates" value="true"' in searched
    assert 'name="tx_page"' not in searched
    missing = client.get(path + "&q=unfindable").text
    assert not register_rows(missing) and "No matching transactions" in missing
    assert "0 of 205 transactions" in missing


@pytest.mark.parametrize("headers", [{}, {"X-WHAB-Transactions-Fragment": "1"}])
def test_account_column_stays_editable_for_single_and_multiple_selected_accounts(client, store, headers):
    first = store.add_account("personal", {
        "name": "Daily <wallet> & savings", "type": "depository", "balance": 0,
    })
    path = "/budgets/home/transactions/2026-10/usd"
    assert 'scope="col" class="account-cell"' in client.get(path, headers=headers).text
    second = store.add_account("personal", {
        "name": "Reserve wallet", "type": "depository", "balance": 0,
    })
    for account, merchant in ((first, "First purchase"), (second, "Second purchase")):
        store.add_transaction("personal", {
            "accountId": account, "date": "2026-10-05", "merchant": merchant,
            "amount": 100, "categoryId": None,
        })
    for query in ("", f"?accounts={first}&accounts={second}", f"?accounts={first}&accounts={second}&q=First"):
        text = client.get(path + query, headers=headers).text
        assert re.search(r'<th[^>]*class="date-cell".*?</th>\s*<th[^>]*class="account-cell"', text, re.S)
        assert 'data-transaction-sort="date"' in text and 'data-transaction-sort="account"' in text
        rows = register_rows(text)
        assert len(rows) == (1 if "q=First" in query else 2)
        for row in rows:
            expected = "Daily &lt;wallet&gt; &amp; savings" if "First purchase" in row else "Reserve wallet"
            assert re.search(r'class="date-cell">.*?data-audit-open.*?<input[^>]*value="2026-10-05"[^>]*>'
                             r'\s*</div>\s*</td>\s*<td class="account-cell"', row, re.S)
            assert f'title="{expected}"' in row
            assert re.search(r'<option[^>]* selected>' + re.escape(expected) + r'</option>', row)
            assert "Daily <wallet>" not in row
    for query in (f"?account={first}", f"?accounts={first}"):
        text = client.get(path + query, headers=headers).text
        assert 'scope="col" class="account-cell"' in text
        assert '<td class="account-cell"' in text
        assert len(register_rows(text)) == 1
        assert text.count('data-audit-open') == 1
