"""Grouped selection and signed geometry for the built-in overview."""

from html import unescape

from whab_plugin_web.monthly_chart import overview_plot

from whab.services.ledger import LedgerService


def test_areas_split_sign_changes_and_missing_months():
    net = overview_plot([[100, -50, 0], [200, 50, -75]], "JPY")
    assert len(net["bands"]) == 4
    assert net["bands"][0]["dots"][0][1] < net["zero"] < net["bands"][-1]["dots"][0][1]
    shares = overview_plot([[10000, None, 10000, 0, None], [0, None, 0, 10000, None]], "USD", share=True)
    assert len(shares["bands"]) == 3
    assert [row["amount"] for row in shares["ticks"]] == [0, 2500, 5000, 7500, 10000]
    solo = overview_plot([[0]], "USD", trend=True)
    assert solo["bands"] == [] and solo["points"][0]["y"] == solo["zero"]
    assert solo["trend"].startswith("M")


def test_overview_links_group_choices_and_privacy(store, tmp_path, client_for):
    ledger = LedgerService(store)
    wallet = ledger.add_account("personal", {"name": "Cash & card", "type": "depository", "balance": 0})
    ledger.add_account("personal", {"name": "Tracking", "type": "retirement", "balance": 0})
    category = ledger.add_category("personal", {"name": "Lunch", "group": "Café & dining", "target": 0})
    ledger.add_transaction("personal", {"accountId": wallet, "date": "2026-09-01", "amount": 20050,
                                        "categoryId": category, "merchant": "Test"})
    route = "/budgets/home/insights/2026-09/usd?insight_report=overview"
    with client_for(store, tmp_path) as client:
        page = client.get(route).text
        filters = page.split("data-overview-form")[1].split("</form>")[0]
        assert "On-budget" in filters and "Off-budget" in filters and "Cash &amp; card" in filters
        assert filters.count("data-monthly-filter-select-all") == filters.count("data-monthly-filter-deselect-all") == 2
        assert 'data-private-content="Charts and amounts hidden"' in page
        assert "Spending by group" in page and "Share of spending" in page
        assert "Spending over time" in page and "100%" in page
        link = route + "&overview_group=category&overview_category=uncategorized&overview_category=category:" + category
        detail = unescape(client.get(link).text)
        assert "Spending by category" in detail and "Café & dining / Lunch" in detail
        assert 'aria-label="Previous month"' not in detail and 'name="overview_year"' in detail
        back = detail.split('data-insight-back href="')[1].split('"')[0]
        assert back.count("overview_category=") == 2 and "overview_group=category" in back
        assert "No net spending" in client.get(route + "&overview_category_none=1").text
        invalid = client.get(route + "&overview_account=missing").text
        assert "available for this budget and currency" in invalid and "Share of spending" not in invalid
        assert "data-overview-form" not in client.get(route.split("?")[0]).text


def test_full_year_ticks_preview_and_long_filtered_report(store, tmp_path, client_for):
    service = LedgerService(store)
    account = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    for day in ("2024-02-03", "2024-02-04", "2024-02-05"):
        service.add_transaction("personal", {"accountId": account, "date": day, "amount": 1250,
                                             "merchant": "Shop", "categoryId": None})
    route = "/budgets/home/insights/2024-02/usd"
    with client_for(store, tmp_path) as client:
        gallery = client.get(route).text.split('data-insight-tile="overview"')[1].split("</a>")[0]
        assert "Share of spending" in gallery and "data-area-series" in gallery
        assert 'aria-label="Dec 2023"' in gallery and 'aria-label="Jan 2024"' in gallery
        assert 'data-private-content="Chart and amounts hidden"' in gallery
        query = "?insight_report=overview&overview_period=custom&overview_from=2022-11-11&overview_to=2024-02-04"
        report = unescape(client.get(route + query, headers={"X-WHAB-Page-Fragment": "1"}).text)
        assert report.count('aria-label="Dec 2022"') == report.count('aria-label="Dec 2023"') == 2
        assert report.count('aria-label="Jan 2024"') == 2 and "2022-11-11 – 2024-02-04" in report
        assert "$25.00" in report and "100.00%" in report and report.count('class="overview-scale"') == 2
        back = report.split('data-insight-back href="')[1].split('"')[0]
        gallery = unescape(client.get(back).text).split('data-insight-tile="overview"')[1].split("</a>")[0]
        assert "overview_from=2022-11-11" in gallery and "overview_to=2024-02-04" in gallery
    long_plot = overview_plot([[500] * 120], "EUR")
    assert min(b - a for a, b in zip(long_plot["xs"], long_plot["xs"][1:])) >= 70
