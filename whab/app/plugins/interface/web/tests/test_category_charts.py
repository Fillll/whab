"""By category has three accessible views of one series and a lightweight preview."""

from html import unescape

import pytest
from whab_plugin_web.spending_chart import spending_plot

from whab.services.ledger import LedgerService


def test_proportional_geometry_credits_ties_and_empty():
    values = [{"id": str(i), "label": label, "amount": amount}
              for i, (label, amount) in enumerate(zip("JHFABCD", [52, 23, 10, 10, 1, 0, -5], strict=True))]
    plot = spending_plot(values)
    assert plot["net"] == 91 and plot["total"] == 96
    assert [r["label"] for r in plot["rows"]] == list("JHAFBD")
    assert sum(r["tenths"] for r in plot["positive"]) == 1000
    for row in plot["positive"]:
        share = row["amount"] / 96
        assert row["width"] * row["height"] == pytest.approx(10000 * share)
        assert row["end"] - row["start"] == pytest.approx(100 * share)
        assert row["length"] == pytest.approx(row["amount"] * 100 / 52)
        assert row["x"] + row["width"] <= 100.00001 and row["y"] + row["height"] <= 100.00001
    assert "x" not in values[0]
    assert spending_plot(values[-1:])["positive"] == []
    assert spending_plot([])["rows"] == []


def test_colors_stay_distinct_and_do_not_change_when_filtered():
    groups = [{"id": str(i), "rows": [{"category": {"id": str(i)}}]} for i in range(8)]
    for prefix in ("", "category:"):
        rows = [{"id": prefix + str(i), "label": "Same", "amount": 100 - i} for i in range(8)]
        full = spending_plot(rows, groups)["rows"]
        assert len({row["color"] for row in full}) == len(full)
        subset = spending_plot(rows[2:], list(reversed(groups)))["rows"]
        assert [r["color"] for r in full[2:]] == [r["color"] for r in subset]


def test_gallery_and_report_keep_filter_choices_and_private_charts(store, tmp_path, client_for):
    ledger = LedgerService(store)
    wallet = ledger.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    food = ledger.add_category("personal", {"name": "Lunch", "group": "Market & café", "target": 0})
    ledger.add_transaction("personal", {"accountId": wallet, "date": "2024-02-29", "amount": 1234,
                                        "categoryId": food, "merchant": "Test"})
    path = "/budgets/home/insights/2024-02/usd"
    detail = path + "?insight_report=categories"
    with client_for(store, tmp_path) as client:
        gallery = client.get(path).text.split('data-insight-tile="categories"')[1].split("</a>")[0]
        assert "data-treemap" in gallery and 'data-private-content="Chart and amounts hidden"' in gallery
        assert "Market &amp; café" in gallery and "$12.34" in gallery
        for mode, marker in [("linear", "spending-track"), ("pie", "conic-gradient"), ("treemap", "data-treemap")]:
            link = (detail + "&overview_group=category&overview_view=" + mode +
                    "&overview_category=uncategorized&overview_category=category:" + food)
            page = unescape(client.get(link, headers={"X-WHAB-Page-Fragment": "1"}).text)
            assert marker in page and "Market & café / Lunch" in page and 'type="date"' in page
            assert 'data-private-content="Chart and amounts hidden"' in page and "100.0%" in page
            assert 'aria-label="Previous month"' not in page and 'name="overview_month"' in page
            back = page.split('data-insight-back href="')[1].split('"')[0]
            assert back.count("overview_category=") == 2 and "overview_view=" + mode in back
            again = unescape(client.get(back).text).split('data-insight-tile="categories"')[1].split("</a>")[0]
            assert again.count("overview_category=") == 2 and "overview_group=category" in again
        assert "data-report-empty" in client.get(detail + "&overview_account_none=1").text
        assert "Choose one chart type" in client.get(detail + "&overview_view=unknown").text
