"""The live Insights gallery, full report and fragment use the same daily data."""

from whab.plugins import load_plugins


def test_gallery_and_day_aligned_full_page_and_fragment(store, tmp_path, client_for, monkeypatch):
    monkeypatch.setattr("whab.web.daily_insight.today", lambda: "2026-10-09")
    with client_for(store, tmp_path, *load_plugins(('spending-pace',)).descriptors()) as client:
        url = "/budgets/demo/insights/2026-10/usd"
        gallery = client.get(url)
        assert gallery.status_code == 200 and 'data-insight-tile="plugin:spending-pace"' in gallery.text
        assert "pace-preview" in gallery.text and "data-pace-track=" not in gallery.text
        options = {"insight_report": "plugin:spending-pace", "pace_mode": "range", "pace_from": "2026-06", "pace_to": "2026-09"}
        page = client.get(url, params=options)
        assert page.status_code == 200 and "Spending through day 9" in page.text
        assert 'data-pace-track="31"' in page.text and 'data-pace-tooltip' in page.text
        assert page.text.index('data-pace-track=') < page.text.index('data-monthly-filter="pace_account"')
        assert 'data-monthly-filter="pace_category"' in page.text
        assert 'data-pace-value="$0.00"' in page.text
        assert "4-month average" in page.text and "Day-by-day totals" in page.text
        assert 'aria-label="Insights month"' not in page.text
        assert 'form="pace-month-entry" data-pace-new' in page.text
        assert 'class="pace-report" data-private-content=' in page.text
        options.update(pace_mode="months", pace_selected="2025-06,2025-08", pace_focus="2025-04")
        detail = client.get(url, params=options, headers={"X-WHAB-Page-Fragment": "1"})
        assert detail.status_code == 200 and "Spending through day 30" in detail.text
        assert "June 2025" in detail.text and "August 2025" in detail.text
        empty = client.get(url, params={**options, "pace_category_none": "1"}, headers={"X-WHAB-Page-Fragment": "1"})
        assert empty.status_code == 200 and 'data-monthly-filter-none="1"' in empty.text
        assert empty.text.count('data-pace-value="$0.00"') == 3 * 30


def test_daily_geometry_keeps_calendar_width_and_both_sides_of_zero():
    from whab_plugin_web.monthly_chart import daily_spending_plot

    plot = daily_spending_plot("2024-02", [0, -500], [[100, 800] + [800] * 27], "EUR")
    assert plot["through"] == 2 and plot["labels"][-1] == (29, 100)
    assert 0 < plot["baseline"] < 100
    assert plot["lines"][0]["x"] < 10 and plot["lines"][1]["x"] == 100
    assert len(plot["days"]) == 29
    assert all(0 <= position <= 100 for _, position in plot["ticks"])


def test_pace_picker_groups_expense_leaves_and_restores_an_exclusion(store, tmp_path, client_for):
    def category(name, group, **fields):
        return store.add_category("personal", {"name": name, "group": group, "target": 0, **fields})

    first = category("Pass / fare", "Food & travel")
    second = category("Café", "Food & travel")
    other = category("Café", "Work / trips")
    category("Salary", "Income only", kind="income")
    category("Train", "Other currency", currency="EUR")
    with client_for(store, tmp_path, *load_plugins(("spending-pace",)).descriptors()) as client:
        report = {"insight_report": "plugin:spending-pace", "pace_category_except": f"category:{second}"}
        response = client.get("/budgets/home/insights/2026-10/usd", params=report)
        assert response.status_code == 200
        picker = response.text.split('data-monthly-filter="pace_category"', 1)[1].split("</fieldset>", 1)[0]
        assert 'aria-label="Categories in Food &amp; travel"' in picker
        assert 'aria-label="Categories in Work / trips"' in picker
        assert 'data-search-label="Food &amp; travel / Pass / fare"' in picker
        assert 'data-search-label="Work / trips / Café"' in picker
        assert 'Income only' not in picker and 'Other currency' not in picker
        assert f'name="pace_category" value="category:{first}" checked' in picker
        assert f'name="pace_category" value="category:{second}">' in picker
        assert f'name="pace_category" value="category:{other}" checked' in picker
        assert 'name="pace_category" value="uncategorized" checked' in picker
