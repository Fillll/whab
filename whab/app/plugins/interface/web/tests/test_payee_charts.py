"""Payees in the gallery have a standalone form and an explicit report link."""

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
    assert sum(row["tenths"] for row in plot["rows"]) == 1000 and plot["rows"][-1]["end"] == 100
    assert spending_plot(data[:1], payees=True)["positive"][0]["tenths"] == 1000
    assert spending_plot([], payees=True)["positive"] == []


def test_independent_gallery_form_and_detail_restore_scoped_urls(store, tmp_path, client_for, monkeypatch):
    ledger = LedgerService(store)
    wallet = ledger.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    track = ledger.add_account("personal", {"name": "Reserve", "type": "depository", "balance": 0, "onBudget": False})
    for i, merchant in enumerate(["Other", "Green & <Co>", "Bookshop", "Park", "North", "East", "West"]):
        ledger.add_transaction("personal", {"accountId": track if i == 0 else wallet, "date": "2024-02-29",
                                            "amount": 10001 - i, "merchant": merchant, "categoryId": None})
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2024-02")
    path = "/budgets/home/insights/2024-02/usd"
    with client_for(store, tmp_path) as client:
        page = client.get(path).text.split('class="payee-report insight-tile payee-preview"')[1]
        header, rest = page.split("</a>", 1)
        assert 'data-insight-tile="payees"' in header and "<form" not in header and "payee_period=current" in header
        form = rest.split("</form>")[0]
        assert 'data-payee-form' in form and 'name="insight_report"' not in form
        assert form.count('type="date"') == form.count("data-monthly-filter-select-all") == 2
        assert 'name="payee_year"' in form and 'name="payee_month"' in form and "Off-budget" in form
        assert "conic-gradient" in rest and "#81848b" in rest and "Other (2 payees)" in rest
        assert "Green &amp; &lt;Co&gt;" in rest and 'data-private-content="Chart and amounts hidden"' in rest
        filtered = path + f"?return_report=payees&payee_period=month&payee_account={wallet}&payee_account={track}"
        gallery = unescape(client.get(filtered).text)
        href = gallery.split('data-insight-tile="payees"')[1].split('href="')[1].split('"')[0]
        assert href.count("payee_account=") == 2
        detail = unescape(client.get(href, headers={"X-WHAB-Page-Fragment": "1"}).text)
        assert detail.split("data-payee-chart>")[1].split("</ol>")[0] == gallery.split("data-payee-chart>")[1].split("</ol>")[0]
        back = detail.split('data-insight-back href="')[1].split('"')[0]
        assert back.count("payee_account=") == 2 and "return_report=payees" in back
        assert "data-payee-empty" in client.get(path + "?payee_category_none=1").text
        assert "available for this budget" in client.get(path + "?payee_account=missing").text
