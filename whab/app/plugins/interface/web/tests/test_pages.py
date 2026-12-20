"""Bundled Web pages, visual assets and escaped user content."""

import re

from whab import __version__
from whab.plugins import Insight, Plugin


def test_all_pages_render_and_escape_user_content(client):
    for page in ("budget", "transactions", "insights", "accounts"):
        response = client.get(f"/budgets/demo/{page}/2026-10/usd")
        assert response.status_code == 200
        assert "Sample data" in response.text
        assert "/static/app.js" in response.text
        assert "WHAB · We Have A Budget" in response.text
        assert f"We Have A Budget · {__version__}" in response.text
        assert 'id="whab-context"' in response.text
    assert client.app.version == __version__
    name = '<script>alert("x")</script>'
    assert (
        client.post(
            "/api/accounts",
            json={"workspace": "personal", "name": name, "type": "depository", "balance": 10000},
        ).status_code
        == 200
    )
    text = client.get("/budgets/home/accounts/current-month/usd").text
    assert name not in text
    assert "&lt;script&gt;" in text
    assert "Sandbox mode" in text


def test_extension_insights_render_and_escape_content(store, tmp_path, client_for):
    def insights(_snapshot):
        return (Insight("<b>Heading</b>", "<script>value</script>"),)

    def fail(_snapshot):
        raise RuntimeError("FICTIONAL_SECRET_DO_NOT_EXPOSE")

    with client_for(
        store,
        tmp_path,
        Plugin("test", "Test report", insights=insights),
        Plugin("broken", "Broken report", insights=fail),
    ) as client:
        route = "/budgets/demo/insights/2026-10/usd"
        response = client.get(route, params={"insight_report": "plugin:test"})
        assert response.status_code == 200
        assert 'class="plugin-metrics"' in response.text
        assert "&lt;script&gt;value&lt;/script&gt;" in response.text
        assert "<script>value</script>" not in response.text
        assert "could not be generated" not in response.text
        broken = client.get(route, params={"insight_report": "plugin:broken"})
        assert broken.status_code == 200
        assert "could not be generated" in broken.text
        assert "FICTIONAL_SECRET" not in broken.text


def test_default_formats_and_only_children_in_category_choices(client):
    import re

    # Formatting covers the pending sample dated today as well as seeded history.
    text = client.get("/budgets/demo/transactions/2026-10/usd?all_dates=true").text
    assert re.search(r'data-transaction-detail="date" value="2026-10-\d{2}"', text)
    assert 'aria-label="Date for new transaction"' in text
    assert 'type="date" name="date"' in text
    assert 'aria-label="Budget currency"' not in text
    assert '<optgroup label="Everyday" data-filter-group="' in text
    category_selects = re.findall(r'<select name="categoryId"[^>]*>(.*?)</select>', text, re.S)
    assert category_selects
    assert all('<option value="Everyday"' not in select for select in category_selects)
    assert '"KWD": 3' in text
    assert '"JPY": 0' in text
    assert 'name="currency"' in text
    assert 'data-transaction-detail="amount"' in text
    assert 'value="-64.25"' in text and 'value="8200.00"' in text
    assert '−$' not in text and '+$' not in text
    assert 'Parent category<input name="group"' in text
    assert 'Child category name' in text
    date_filters = re.findall(r'<input type="date"[^>]*name="([^"]+)"', text)
    assert date_filters == ["start_date", "end_date"]
    assert 'type="month"' not in text


def test_pages_keep_currency_totals_and_categories_separate(client):
    accounts = {}
    categories = {}
    for currency, balance, target in (("USD", 123456, 50000), ("JPY", 2345, 600), ("KWD", 4567, 1000)):
        response = client.post(
            "/api/accounts",
            json={"workspace": "personal", "name": f"{currency} wallet", "type": "depository",
                  "balance": balance, "currency": currency},
        )
        assert response.status_code == 200
        accounts[currency] = response.json()["accountId"]
        response = client.post(
            "/api/categories",
            json={"workspace": "personal", "name": f"{currency} food", "group": "Living",
                  "target": target, "currency": currency},
        )
        assert response.status_code == 200
        categories[currency] = next(
            row["id"] for row in client.get("/api/workspace?workspace=personal&month=2026-10").json()["categories"]
            if row["name"] == f"{currency} food"
        )
        assert client.post(
            "/api/transactions",
            json={"workspace": "personal", "accountId": accounts[currency], "date": "2026-10-05",
                  "merchant": f"{currency} market", "amount": target, "categoryId": categories[currency]},
        ).status_code == 200

    for currency, money, sidebar_amount, amount_input in (("USD", "$735", "$735", "0.00"), ("JPY", "JPY 1,745", "JPY 1,745", "0"), ("KWD", "KWD 4", "KWD 4", "0.000")):
        text = client.get(f"/budgets/home/budget/2026-10/{currency.lower()}").text
        assert f'<span data-private-amount>{sidebar_amount}</span></small>' in text
        account_details = client.get(f"/budgets/home/accounts/2026-10/{currency.lower()}").text
        assert f'<strong><span data-private-amount data-private-currency="{currency}">{money}</span></strong>' in account_details
        assert f'{currency} food' in text and f'{currency} wallet' in text
        assert f'value="{amount_input}"' in text
        assert f'/2026-10/{currency.lower()}' in text
        assert 'aria-label="Budget currency"' not in text
        for other in accounts.keys() - {currency}:
            assert f'{other} wallet' in text and f'{other} food' not in text
        transactions = client.get(
            f"/budgets/home/transactions/2026-10/{currency.lower()}"
        ).text
        assert f"{currency} market" in transactions
        assert '<optgroup label="Living" data-filter-group="' in transactions
        assert '2026-10-05' in transactions


def test_empty_selected_currency_remains_selected_when_switching_workspaces(client):
    text = client.get("/budgets/demo/budget/2026-10/eur").text
    assert 'aria-label="Budget currency"' not in text
    assert "All amounts in EUR" in text
    ready = re.search(
        r'<tr class="budget-overview-row budget-ready-row"[^>]*>(.*?)</tr>', text, re.S,
    )[1]
    assert [
        re.sub(r'<[^>]*>', '', re.sub(r'<details\b[^>]*>.*?</details>', "", value, flags=re.S)).strip()
        for value in re.findall(r'<td[^>]*>(.*?)</td>', ready, re.S)
    ] == ["0"] * 3
    assert '/2026-10/eur' in text
    assert 'name="currency" value="EUR"' in text


def test_accounts_present_budget_scope_types_and_net_worth_with_reclassification(client):
    accounts = {}
    for name, kind, subtype, balance, on_budget in (
        ("Everyday cash", "depository", "checking", 50000, True),
        ("Long term investments", "investment", "brokerage", 250000, False),
        ("Retirement reserve", "retirement", "401k", 350000, False),
        ("Home financing", "loan", "mortgage", 100000, False),
        ("Fixed deposit", "deposit", "cd", 200000, False),
    ):
        response = client.post("/api/accounts", json={
            "workspace": "personal", "name": name, "type": kind, "subtype": subtype,
            "balance": balance, "onBudget": on_budget,
        })
        assert response.status_code == 200
        accounts[name] = response.json()["accountId"]
    text = client.get("/budgets/home/accounts/2026-10/usd").text
    assert 'aria-label="On-budget accounts"' in text
    assert 'aria-label="Off-budget accounts"' in text
    assert 'aria-label="Account totals in USD"' in text
    assert '<dt>Assets · USD</dt><dd><span data-private-amount>$8,500</span></dd>' in text
    assert '<dt>Liabilities · USD</dt><dd><span data-private-amount>-$1,000</span></dd>' in text
    assert '<dt>Net worth · USD</dt><dd><span data-private-amount>$7,500</span></dd>' in text
    assert '401(k)' in text and 'Brokerage' in text and 'Mortgage' in text
    assert 'Certificate of deposit (CD)' in text
    assert 'name="onBudget" data-boolean-value' in text
    assert 'data-inline-account="' + accounts["Long term investments"] + '"' in text
    assert 'value="brokerage" data-account-type="investment" selected>Brokerage' in text
    assert 'Budget scope applies to all transactions' in text
    assert 'data-on-budget="false" data-liability="true" disabled hidden>Loan' in text
    assert client.patch("/api/accounts/" + accounts["Everyday cash"], json={
        "workspace": "personal", "type": "depository", "onBudget": False,
        "subtype": "savings",
    }).status_code == 200
    text = client.get("/budgets/home/accounts/2026-10/usd").text
    row = text.split('data-inline-account="' + accounts["Everyday cash"] + '"', 1)[1].split('</form>', 1)[0]
    assert 'value="false" selected>Off-budget' in row and 'value="savings" data-account-type="depository" selected>Savings' in row
    assert '<dt>Net worth · USD</dt><dd><span data-private-amount>$7,500</span></dd>' in text


def test_off_budget_transactions_remain_visible_and_marked_excluded(client):
    response = client.post("/api/accounts", json={
        "workspace": "personal", "name": "Investment reserve", "type": "investment",
        "subtype": "brokerage", "balance": 100000, "onBudget": False,
    })
    assert response.status_code == 200
    assert client.post("/api/transactions", json={
        "workspace": "personal", "accountId": response.json()["accountId"],
        "date": "2026-10-05", "merchant": "Investment fee", "amount": 500,
        "categoryId": None,
    }).status_code == 200
    text = client.get("/budgets/home/transactions/2026-10/usd").text
    assert "Investment fee" in text
    assert "Off-budget · excluded from budget" in text
    insights = client.get("/budgets/home/insights/2026-10/usd", params={"insight_report": "payees"}).text
    assert "Investment fee" in insights and "All accounts" in insights
    assert "Investment fee" not in client.get(
        "/budgets/home/insights/2026-10/usd", params={"insight_report": "payees", "payee_account_none": "1"},
    ).text
    overview = client.get("/budgets/home/insights/2026-10/usd", params={"insight_report": "overview"}).text
    assert "No net spending for these accounts" in overview


def test_portable_budget_name_labels_personal_pages_and_preserves_demo(client):
    import re

    name = "Household & travel"
    response = client.post("/api/budget/new", json={"name": name})
    assert response.status_code == 200
    personal = client.get(response.json()["url"]).text
    breadcrumb = re.search(r'<div class="breadcrumb">(.*?)</div>', personal, re.S)[1]
    assert "Household &amp; travel" in breadcrumb
    scope = re.search(r'<p class="settings-budget-scope">(.*?)</p>', personal, re.S)[1]
    assert '<span>This budget</span>' in scope
    assert '<strong>Household &amp; travel</strong>' in scope
    assert 'data-budget-copy hidden' in personal
    assert 'aria-label="Saved copies"' in personal
    demo = client.get("/budgets/demo/budget/current-month/usd").text
    breadcrumb = re.search(r'<div class="breadcrumb">(.*?)</div>', demo, re.S)[1]
    assert "Demo budget" in breadcrumb and "Household" not in breadcrumb
    scope = re.search(r'<p class="settings-budget-scope">(.*?)</p>', demo, re.S)[1]
    assert '<span>This budget</span>' in scope
    assert '<strong>Demo budget</strong>' in scope and "Household" not in scope


def test_receipt_picker_offers_only_jpeg_png_and_pdf_in_that_order(client):
    import re

    text = client.get('/budgets/demo/transactions/2026-10/usd').text
    assert re.search(r'data-receipt-file accept="image/jpeg,image/png,application/pdf"', text)
    assert 'JPEG, PNG or PDF · up to 5 MiB' in text
    assert 'Receipt file<input' in text
    assert 'data-receipt-pdf target="_blank" rel="noopener noreferrer" hidden>Open PDF receipt</a>' in text
    assert 'image/webp' not in text and 'JPEG, PNG or WebP' not in text


def test_subscription_overview_and_management_share_insights_navigation(store, tmp_path, client_for):
    from whab_plugin_ai_credentials.plugin import plugin as credentials
    from whab_plugin_subscriptions.plugin import plugin as subscriptions

    with client_for(store, tmp_path, credentials, subscriptions) as client:
        gallery = client.get("/budgets/home/insights/2026-10/usd")
        assert 'data-insight-tile="subscriptions"' in gallery.text and 'data-subscription-preview' in gallery.text
        assert 'data-month-picker' not in gallery.text
        detail = client.get("/budgets/home/insights/2026-10/usd?insight_report=subscriptions")
        assert 'data-subscription-insight' in detail.text and 'data-insight-back' in detail.text
        assert detail.text.count("data-month-picker") == 1 and "Manage subscriptions" in detail.text
        for key in ("category", "payee", "account", "cadence"):
            assert f'data-monthly-filter="{key}"' in detail.text
        target = "/budgets/my-budget/insights/2026-10/usd?insight_report=subscriptions&subscription_view=manage"
        manage = client.get(target)
        legacy = client.get("/budgets/home/subscriptions/2026-10/usd")
        for page in (gallery, detail, manage, legacy):
            assert page.status_code == 200
            nav = page.text.split('<nav aria-label="Main navigation">')[1].split("</nav>")[0]
            assert len(nav.split('aria-current="page"')) == 2
            assert 'title="Insights"' in nav and 'data-subscriptions-job-badge' in nav
            assert 'aria-label="Subscriptions"' not in nav and '/subscriptions/' not in nav
            assert '<span>Insights</span>' in page.text.split('class="breadcrumb"')[1].split('</div>')[0]
        link = target.replace("&", "&amp;")
        assert f'href="{link}">Manage subscriptions</a>' in detail.text
        assert 'data-subscriptions-mount' not in detail.text
        for page in (manage, legacy):
            assert f'href="{link}" aria-current="page"' in page.text
            assert 'data-subscriptions-mount' in page.text and 'data-subscription-insight' not in page.text
            assert page.text.count("data-month-picker") == 1 and page.text.split('</main>')[0].count('<h1') == 1
            assert 'aria-label="Next month"' not in page.text and 'aria-label="Previous month"' not in page.text
            assert page.text.index("data-month-picker") > page.text.index('class="insight-report-tools"')
            assert 'data-insight-back' in page.text
        partial = client.get(target, headers={"X-WHAB-Page-Fragment": "1"})
        assert 'data-subscriptions-mount' in partial.text and 'data-page-fragment' in partial.text
        assert 'subscriptions-workspace-cache' not in partial.text
        assert 'data-subscriptions-mount' not in client.get(target + "&insight_report=overview").text


def test_subscriptions_disabled_page_explains_how_to_enable(client):
    unavailable = client.get("/budgets/home/insights/2026-10/usd?insight_report=subscriptions")
    assert "data-subscription-insight" not in unavailable.text and "unavailable" in unavailable.text
    response = client.get("/budgets/home/subscriptions/2026-10/usd")
    assert response.status_code == 200
    assert 'Enable the Subscriptions plugin' in response.text
