"""The gallery is always current while the full report retains its filters."""

from html import unescape

from whab_plugin_web.spending_chart import spending_plot

from whab.services.ledger import LedgerService


def test_payee_pie_geometry_distinguishes_ties_other_and_single_slice():
    data = [{"id": "payee:" + name, "label": name, "amount": 100} for name in ("Abbey", "Park", "Other", "Lido", "Lake")]
    data.append({"id": "remainder", "label": "Other", "amount": 1200})
    plot = spending_plot(data, payees=True)
    assert plot == spending_plot(reversed(data), payees=True)
    assert [row["label"] for row in plot["rows"]] == ["Abbey", "Lake", "Lido", "Other", "Park", "Other"]
    assert len({row["color"] for row in plot["rows"]}) == 6
    assert plot["rows"][-1]["color"] == "#81848b"
    for row in plot["rows"]:
        channels = bytes.fromhex(row["color"][1:])
        luminance = sum(((value / 255 + .055) / 1.055) ** 2.4 * weight
                        for value, weight in zip(channels, (.2126, .7152, .0722), strict=True))
        contrast = 1.05 / (luminance + .05) if row["ink"] == "#fff" else (luminance + .05) / .05
        assert contrast >= 4.5
    assert sum(row["tenths"] for row in plot["rows"]) == 1000 and plot["rows"][-1]["end"] == 100
    assert spending_plot(data[:1], payees=True)["positive"][0]["tenths"] == 1000
    assert spending_plot([], payees=True)["positive"] == []


def test_tiny_slices_have_distinct_ordered_callouts():
    rows = [{"id": str(i), "label": "Northside Market " + str(i), "amount": amount}
            for i, amount in enumerate([100000, 5, 4, 3, 2, 1])]
    labels = spending_plot(rows, payees=True)["positive"]
    left = sorted((r for r in labels if r["side"] == "left"), key=lambda r: r["label_y"])
    assert len(left) == 5 and all(r["tenths"] == 0 for r in left)
    assert 24 <= left[0]["label_y"] < left[-1]["label_y"] <= 220
    for first, second in zip(left, left[1:]):
        assert first["label_y"] + 48 <= second["label_y"] and first["y"] <= second["y"]


def test_compact_gallery_ignores_stale_filters_and_preserves_report_links(store, tmp_path, client_for, monkeypatch):
    ledger = LedgerService(store)
    wallet = ledger.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    track = ledger.add_account("personal", {"name": "Reserve", "type": "depository", "balance": 0, "onBudget": False})
    long_name = "Juniper Music and Theatre on the Corner of Clover and Birch"
    for i, merchant in enumerate([long_name, "Green & <Co>", "Bookshop", "Park", "North", "East", "West"]):
        ledger.add_transaction("personal", {"accountId": track if i == 0 else wallet, "date": "2024-02-29",
                                            "amount": 100000 if i == 0 else 10 - i, "merchant": merchant, "categoryId": None})
    ledger.add_transaction("personal", {"accountId": wallet, "date": "2021-01-10",
                                        "amount": 1200, "merchant": "Historic only", "categoryId": None})
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2024-02")
    path = "/budgets/home/insights/2021-01/usd"
    current = "/budgets/home/insights/2024-02/usd"
    fragment = {"X-WHAB-Page-Fragment": "1"}

    def tile(page):
        return page.split('data-insight-tile="payees"')[1].split('</a>')[0]

    with client_for(store, tmp_path) as client:
        for link in (path, current, path + "?payee_year=2021&payee_account_none=1&payee_period=selected",
                     path + "?return_report=payees&payee_category_none=1&payee_period=custom&tag=Missing",
                     path + "?return_report=payees&payee_month=01&payee_year=2021&payee_period=month"):
            for headers in ({}, fragment):
                block = tile(client.get(link, headers=headers).text)
                assert "February 2024 · USD" in block and "Historic only" not in block
                assert "conic-gradient" in block and "#81848b" in block and block.count('class="payee-name ') == 6
                assert 'data-private-content="Payees and amounts hidden"' in block
                private = block.split('data-private-content=')[1]
                assert long_name in private and 'Green &amp; &lt;Co&gt;' in private
                assert "Other (2 payees)" in private and "$1,000.00" in private and "less than 0.1%" in private
                for hidden in ("<form", "<select", "Apply", "Reset", "spending-key", "payee-scope", "<b>"):
                    assert hidden not in block
        default = tile(client.get(path + "?payee_period=custom&payee_account_none=1").text)
        assert "/insights/current-month/usd?insight_report=payees&amp;payee_period=current" in default
        report = path + f"?insight_report=payees&payee_period=month&payee_account={wallet}&payee_account={track}"
        detail = unescape(client.get(report, headers=fragment).text)
        assert "Historic only" in detail and "spending-key" in detail and "payee-scope" in detail and "$12.00" in detail
        form = detail.split("data-payee-form")[1].split("</form>")[0]
        assert form.count('type="date"') == form.count("data-monthly-filter-select-all") == 2
        assert 'name="payee_year"' in form and 'name="payee_month"' in form and "Off-budget" in form
        assert 'data-month-picker' not in detail and 'aria-label="Previous month"' not in detail
        back = detail.split('data-insight-back href="')[1].split('"')[0]
        assert back.count("payee_account=") == 2 and "return_report=payees" in back
        reopened = unescape(tile(client.get(back).text))
        assert long_name in reopened and "Historic only" not in reopened
        assert reopened.count("payee_account=") == 2 and "Reopen filtered report" in reopened
        href = reopened.split('href="')[1].split('"')[0]
        assert "Historic only" in client.get(href).text
        assert "data-payee-empty" in client.get(report + "&payee_category_none=1").text
        assert "available for this budget" in client.get(report + "&payee_account=missing").text


def test_tags_affect_only_the_report_and_round_trip_through_the_gallery(client, store, monkeypatch):
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2024-04")
    account = store.add_account("personal", {"name": "Practice", "type": "depository", "balance": 0})
    for name in ("West Garden", "East Park"):
        purchase = store.add_transaction("personal", {"accountId": account, "merchant": name, "amount": 330,
                                                       "date": "2024-04-02", "categoryId": None})
    for tag in ("Leisure", "Holiday"):
        assert client.post("/api/transaction-tags", json={
            "workspace": "personal", "action": "create", "name": tag,
        }).status_code == 200
    assert client.post("/api/transaction-tags", json={
        "workspace": "personal", "action": "assign", "transactionIds": [purchase], "tags": ["Leisure"],
    }).status_code == 200
    path = "/budgets/home/insights/2024-04/usd?insight_report=payees&tag=Leisure&tag=Holiday"

    def report(path):
        page = unescape(client.get(path, headers={"X-WHAB-Page-Fragment": "1"}).text)
        assert page.count('name="tag" value=') == 2
        chart = page.split("data-payee-chart>")[1].split("</ol>")[0]
        assert "East Park" in chart and "West Garden" not in chart
        return page.split('data-insight-back href="')[1].split('"')[0]

    back = report(path)
    tile = unescape(client.get(back).text.split('data-insight-tile="payees"')[1].split("</a>")[0])
    assert "East Park" in tile and "West Garden" in tile
    href = tile.split('href="')[1].split('"')[0]
    assert report(href) == back
