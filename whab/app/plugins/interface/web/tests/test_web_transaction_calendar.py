"""Four gallery months, date-specific totals, accessible links and empty days."""

import json

from whab_plugin_web.transaction_calendar import calendar_detail, calendar_grid

from whab.plugins import load_plugins
from whab.plugins.on_demand import OnDemandProcess, release_stateless


def test_day_selection_labels_and_category_outflows():
    rows = [{"id": "purchase", "categoryId": "coffee", "amount": 550}, {"id": "refund", "categoryId": "coffee", "amount": -200},
            {"id": "uncat", "categoryId": None, "amount": 800}, {"id": "also", "categoryId": "coffee", "amount": 350}]
    buckets = [(), ("uncat", "purchase", "also", "refund"), ()]
    info = calendar_detail("2024-02", buckets, "2024-03-01", rows, {"coffee": "Food ⟩ Coffee"})
    assert info["date"] == "2024-02-02" and info["rows"] == [rows[2], rows[0], rows[3], rows[1]]
    assert info["categories"] == [("Food ⟩ Coffee", 900), ("Uncategorized", 800)]
    assert calendar_detail("2024-02", buckets, "2024-02-03", rows, {})["rows"] == []
    assert calendar_detail("2024-02", [()], None, [], {})["number"] == 1
    assert calendar_grid("2024-02", [0, 750], [1200, 0]) == {"offset": 4, "length": 29, "peak": 1200}


def test_gallery_and_selected_day_route(store, tmp_path, client_for):
    plugin, = load_plugins(("transaction-calendar",)).descriptors()
    if not isinstance(plugin._process, OnDemandProcess):
        plugin = release_stateless(plugin._process, plugin)
    with client_for(store, tmp_path, plugin) as client:
        url = "/budgets/demo/insights/2024-02/usd"
        report = {"insight_report": "plugin:transaction-calendar"}
        gallery = client.get(url)
        assert gallery.status_code == 200
        assert gallery.text.count('class="calendar-mini"') == 4
        assert 'aria-label="Review November 2023"' in gallery.text and 'aria-label="Review February 2024"' in gallery.text
        assert '<template data-insights-preview>' in gallery.text
        assert 'data-preview-report="plugin:transaction-calendar"' in gallery.text
        streamed = client.get(url, headers={"X-WHAB-Page-Fragment": "1", "X-WHAB-Insights-Stream": "1"})
        first, projection, final = map(json.loads, streamed.text.splitlines())
        assert len(projection["trend"]) == 6
        assert first["month"] == "2024-02" and first["currency"] == "USD"
        assert final["html"].count('class="calendar-mini"') == 4
        assert '<template data-insights-preview>' not in final["html"]
        day = client.get(url, params={**report, "calendar_day": "2024-02-29"})
        assert day.status_code == 200 and day.text.count('class="calendar-day"') == 29
        assert "Thursday, February 29" in day.text and 'end_date=2024-02-29' in day.text
        assert "No posted on-budget transactions for this day." in day.text
        assert day.text.count('aria-label="Insights month"') == day.text.count('aria-label="Insights year"') == 1
        assert 'data-month-picker' not in gallery.text
        assert '/insights/2024-03/usd?insight_report=' in day.text
        assert client.get("/budgets/demo/insights/1900-01/usd").text.count('class="calendar-mini"') == 1
