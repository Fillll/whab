"""Top payees honors the same posted spending rule on the gallery and detail pages."""

from starlette.datastructures import QueryParams

from whab.domain.budget import select_currency
from whab.services.ledger import InsightRangeTooLarge, LedgerService
from whab.web.payee_spending import payee_spending
from whab.web.plugin_snapshot import build_snapshot


def test_payees_filter_before_ranking_credits_ties_and_remainder(store, monkeypatch):
    service = LedgerService(store)
    cash = service.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    track = service.add_account("personal", {"name": "Tracker", "type": "depository", "onBudget": False, "balance": 0})
    euro = service.add_account("personal", {"name": "EUR", "currency": "EUR", "type": "depository", "balance": 0})
    food = service.add_category("personal", {"name": "Snacks", "group": "Food", "target": 0})
    for account, merchant, amount, category in [
        (track, "Other", 980, food), (cash, "Other", 20, food), (cash, "Beach", 480, food),
        (cash, "Park", 600, food), (cash, "Park", -120, food), (cash, "Wharf", 430, food),
        (cash, "Train", 80, food), (cash, "Apples", 80, food), (cash, "Coffee", 50, None),
        (cash, "Red", -35, food), (cash, "Gift", -700, None), (euro, "Wrong currency", 9000, None),
    ]:
        service.add_transaction("personal", {"accountId": account, "date": "2026-01-15", "amount": amount,
                                             "merchant": merchant, "categoryId": category})
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    for extra in ({"pending": True}, {"isTransfer": True}, {"deleted": True}):
        view["transactions"].append({**view["transactions"][0], "amount": 50000, "merchant": "Excluded", **extra})
    snapshot = build_snapshot("personal", select_currency(service.workspace("personal", "2026-01"), "USD"))
    revision = service.revision
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2026-01")

    def read(**kwargs):
        options, totals = payee_spending(snapshot, view, QueryParams(kwargs), service)
        assert "error" not in options
        return totals

    def limit(*args, **kwargs):
        raise InsightRangeTooLarge("Choose fewer months.")

    monkeypatch.setattr(service, "insight_spending", limit)
    result = read()
    assert [(r["label"], r["amount"]) for r in result["rows"]] == [
        ("Other", 1000), ("Beach", 480), ("Park", 480), ("Wharf", 430), ("Apples", 80), ("Other", 130),
    ]
    assert result["rows"][-1]["id"] == "remainder" and result["rows"][-1]["count"] == 2
    assert result["credits"] == -35
    assert read(payee_account=track)["rows"] == [{"id": "payee:Other", "label": "Other", "amount": 980}]
    assert read(payee_category="uncategorized")["rows"][0]["amount"] == 50
    assert read(payee_account_except=track)["rows"][0]["label"] == "Beach"
    assert read(payee_account_none="1") == read(payee_category_none="1") == {"rows": [], "credits": 0}
    assert not read(payee_period="custom", payee_from="2026-01-16", payee_to="2026-01-31")["rows"]
    for bad in ("payee_account=" + euro, "payee_category=missing", "payee_period=last6", "payee_year=2201",
                "payee_month=1", "payee_month=03&payee_month=04", "payee_period=custom"):
        options, result = payee_spending(snapshot, view, QueryParams(bad), service)
        assert options["error"] and result == {"rows": [], "credits": 0}
    assert service.revision == revision


def test_custom_range_does_not_rank_monthly_winners_instead_of_actual_payees(store, monkeypatch):
    service = LedgerService(store)
    cash = service.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    for day, name, amount in [("2024-12-14", "Outside", 500), ("2024-12-15", "Bakery", 450),
                              ("2025-01-20", "Bakery", -150), ("2026-01-21", "Metro", 320),
                              ("2026-01-22", "Outside", 900)]:
        service.add_transaction("personal", {"accountId": cash, "date": day, "amount": amount,
                                             "merchant": name, "categoryId": "groceries"})
    view = select_currency(service.workspace("personal", "2025-01"), "USD")
    snapshot = build_snapshot("personal", view)
    query = QueryParams(payee_period="custom", payee_from="2024-12-15", payee_to="2026-01-21")
    options, result = payee_spending(snapshot, view, query, service)
    assert options["start"] == "2024-12-15" and [(r["label"], r["amount"]) for r in result["rows"]] == [
        ("Metro", 320), ("Bakery", 300),
    ]
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2024-12")
    default, result = payee_spending(snapshot, view, QueryParams(), service, gallery=True)
    assert default["period"] == "current" and result["rows"][0]["label"] == "Outside"
    year = QueryParams(payee_period="selected", payee_year="2026")
    assert payee_spending(snapshot, view, year, service)[0]["start"] == "2026-01-01"
    for stale in (query, year, QueryParams("payee_period=custom&payee_month=99&payee_account_none=1&payee_category_none=1")):
        assert payee_spending(snapshot, view, stale, service, gallery=True) == (default, result)
