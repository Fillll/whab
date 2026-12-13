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
        previous = detail.split('aria-label="Previous month" href="')[1].split('"')[0]
        assert previous.count("overview_category=") == 2 and "overview_group=category" in previous
        assert "No net spending" in client.get(route + "&overview_category_none=1").text
        invalid = client.get(route + "&overview_account=missing").text
        assert "available for this budget and currency" in invalid and "Share of spending" not in invalid
        assert "data-overview-form" not in client.get(route.split("?")[0]).text
