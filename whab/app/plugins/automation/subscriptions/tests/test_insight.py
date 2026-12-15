"""Active, normalized costs and historical cash payments use different time boundaries."""

from whab_plugin_subscriptions.engine import Engine
from whab_plugin_subscriptions.insight import project


class Files:
    def read_file(self, name):
        return None


def test_selected_month_recency_same_day_and_history():
    store = Engine(Files())
    categories = [{"id": key, "name": key, "group": "Home"} for key in ("A", "B")]
    accounts = [{"id": key, "name": key} for key in ("Checking", "Card")]
    rows = []

    def add(day, amount, cadence, merchant, category="A", account="Card"):
        row = {"id": str(len(rows)), "date": day, "amount": amount, "accountId": account, "currency": "USD",
               "merchant": merchant, "categoryId": category}
        rows.append(row)
        store.put(row, {"isSubscription": True, "cadence": cadence, "score": 1}, "manual")

    add("2022-12-01", 900, "monthly", "Long gone")
    add("2024-01-01", 200, "monthly", "Inactive")
    add("2024-02-01", 12000, "annual", "Yearly", account="Checking")
    add("2024-10-02", 5000, "monthly", "Music", "B")
    add("2024-11-02", 1000, "monthly", "Music")
    add("2024-11-02", 2000, "monthly", "Music", "B")
    add("2024-11-03", 923, "unknown", "")
    add("2024-12-02", 40000, "monthly", "Future")
    add("2024-11-02", 4444, "monthly", "Pending")
    rows[-1]["pending"] = True
    report = store.report(rows, accounts, categories, "2024-11", "USD", insight=True)
    assert all(row["status"] == "subscription" for row in report["transactions"])
    assert project(report, "2024-11", "USD", {}) == project(
        store.report(rows, accounts, categories, "2024-11", "USD"), "2024-11", "USD", {})


    def read(**filters):
        return project(report, "2024-11", "USD", filters)

    all_rows = read()
    preview = project(report, "2024-11", "USD", {}, preview=True)
    assert preview.pop("months") == all_rows["months"][-6:] == [
        {"month": f"2024-{period:02}", "amount": amount}
        for period, amount in enumerate([0, 0, 0, 0, 5000, 3923], start=6)
    ]
    assert preview == {key: all_rows[key] for key in preview}
    assert not {"choices", "byPayee", "byCategory"} & preview.keys()
    assert preview["estimatedMonthly"] == report["estimatedMonthly"] == 4000
    assert all_rows["estimatedAnnual"] == report["estimatedAnnual"] == 48000
    assert all_rows["activePlans"] == 3 and all_rows["unknownPlans"] == 1
    assert all_rows["actualMonth"] == report["actualMonth"] == 3923
    assert all_rows["byPayee"][0] == {"name": "Music", "estimatedMonthly": 3000, "actualMonth": 3000}
    assert all_rows["byPayee"][-1] == {"name": "(No payee)", "estimatedMonthly": None, "actualMonth": 923}
    assert all_rows["choices"]["payee"] == ["(No payee)", "Inactive", "Music", "Yearly"]
    assert len(all_rows["months"]) == 12
    assert [m["amount"] for m in all_rows["months"]] == [m["amount"] for m in report["months"]]
    assert "transactions" not in all_rows and "fingerprint" not in str(all_rows)
    only = read(category=["Home / B"], payee=["Music"], cadence=["monthly"], account=["Card", "Checking"])
    assert only["activePlans"] == 1 and only["estimatedMonthly"] == 2000
    assert only["byCategory"] == [{"name": "Home / B", "estimatedMonthly": 2000, "actualMonth": 2000}]
    assert [m["amount"] for m in only["months"][-2:]] == [5000, 2000]
    assert read(payee=["Inactive"])["estimatedMonthly"] == 0
    assert read(payee=["Yearly"])["actualMonth"] == 0
    assert read(account=["Checking"], cadence=["monthly"])["activePlans"] == 0
    assert read(account=[])["byPayee"] == []

    # An annual plan can still be active even if its bill predates all 12 chart months.
    prior = project(store.report(rows, accounts, categories, "2025-02", "USD"), "2025-02", "USD",
                    {"payee": ["Yearly"]})
    assert prior["estimatedMonthly"] == 1000 and not any(row["amount"] for row in prior["months"])


def test_insights_keep_manual_matches_and_validate_all_candidate_charges():
    store = Engine(Files())
    original = {"id": "original", "date": "2024-01-07", "amount": 500, "accountId": "card",
                "currency": "USD", "merchant": "Music"}
    store.put(original, {"isSubscription": True, "cadence": "monthly", "score": 1}, "manual")
    peer = {**original, "id": "new", "date": "2024-02-07", "merchant": " MUSIC "}
    items = [original, peer, {**peer, "id": "other", "merchant": "Coffee"},
             {**peer, "id": "unrelated", "amount": 600}, {**peer, "id": "foreign", "currency": "CAD"},
             {**peer, "id": "unrelated-account", "accountId": "checking"}]
    accounts = [{"id": "card", "name": "Card"}, {"id": "checking", "name": "Checking"}]
    assert [row["id"] for row in store.insight_candidates(items, "USD")] == ["original", "new", "other"]
    report = store.report(items, accounts, [], "2024-02", "USD", insight=True)
    assert report["actualMonth"] == report["estimatedMonthly"] == 500
    assert [row["id"] for row in report["transactions"]] == ["new", "original"]
    assert report["months"] == store.report(items, accounts, [], "2024-02", "USD")["months"]
    # Lapsed plans still contribute their real bills, including across the year boundary.
    later = store.report(items, accounts, [], "2024-05", "USD", insight=True)
    preview = project(later, "2024-05", "USD", {}, preview=True)
    assert preview["activePlans"] == preview["estimatedMonthly"] == 0
    assert preview["months"] == [
        {"month": "2023-12", "amount": 0}, {"month": "2024-01", "amount": 500},
        {"month": "2024-02", "amount": 500}, {"month": "2024-03", "amount": 0},
        {"month": "2024-04", "amount": 0}, {"month": "2024-05", "amount": 0},
    ]
