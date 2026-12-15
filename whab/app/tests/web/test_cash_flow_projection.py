"""Cash flow uses ledger classifications, selected-account scope and inclusive date bounds."""

from collections import Counter
from types import SimpleNamespace
from uuid import uuid4

from starlette.datastructures import QueryParams

from whab.domain.budget import select_currency
from whab.plugins import load_plugins
from whab.services.ledger import InsightRangeTooLarge, LedgerService
from whab.services.transaction_tags import filtered_insights
from whab.web.cash_flow import cash_flow_snapshot, current_gallery_view
from whab.web.local_insights import read_insights
from whab.web.payee_spending import payee_spending
from whab.web.plugin_snapshot import build_snapshot


def totals(projection):
    result = Counter()
    for row in projection.cash_activity:
        result[row.kind, row.key] += row.amount_cents
    return dict(result)


def test_selected_month_matches_ledger_and_atomic_split_is_counted_once(store):
    service = LedgerService(store)
    account = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    card = service.add_account("personal", {"name": "Card", "type": "credit", "balance": 0})
    payroll = service.add_category("personal", {"name": "Salary", "kind": "income", "group": "Work", "target": 0})
    bills = service.add_category("personal", {"name": "Lights", "group": "Home", "target": 0})
    day = "2026-01-15"

    def post(name, amount, category=None, wallet=account):
        return service.add_transaction("personal", {"accountId": wallet, "date": day, "amount": amount,
                                                     "merchant": name, "categoryId": category})

    post("Orchard", -12000, payroll)
    post("Orchard", 100, payroll)
    post("Oak", -1500)
    post("Card credit", -5000, wallet=card)
    post("Card correction", -600, payroll, card)
    post("Shop", -300, "groceries", card)
    post("Tea", 95)
    original = post("Split purchase", 900, "groceries")
    payload = {"edits": [{"transactionId": original, "amount": 500}],
               "creates": [{"creationId": str(uuid4()), "accountId": account, "date": day,
                            "merchant": "Split purchase", "amount": 400, "currency": "USD", "categoryId": bills}],
               "preserveBalances": True}
    service.command("change_transactions", "personal", payload, request_id=str(uuid4()),
                    expected_revision=service.revision, history={"actor": "Tester", "actorKind": "agent", "batchId": "split"})
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    snapshot = build_snapshot("personal", view)
    for flag in ("pending", "deleted", "isTransfer"):
        for amount in (-10000, 10000):
            view["transactions"].append(dict(view["transactions"][0], merchant="Ignore", categoryId=None,
                                             amount=amount, **{flag: True}))
    revision = service.revision
    projected, opts = cash_flow_snapshot(snapshot, view, QueryParams(), service)
    assert "error" not in opts
    assert totals(projected) == {
        ("income", "Orchard"): 11900, ("income", "Oak"): 1500,
        ("expense", "groceries"): 200, ("expense", bills): 400, ("expense", None): 95,
    }
    assert view["summary"]["income"] == 13400 and view["summary"]["spent"] == 695
    result = totals(cash_flow_snapshot(snapshot, view, QueryParams(overview_category="category:groceries"), service)[0])
    assert result["income", "Orchard"] == 11900
    assert result["expense", "groceries"] == 200 and result["excluded", None] == 495
    report = read_insights(service, load_plugins(("cash-flow",)), None, "plugin",
                           QueryParams(plugin="cash-flow", month="2026-01", currency="USD"))
    assert report["data"]["insights"][0]["cash_flow"]["lines"][-1] == {
        "kind": "surplus", "key": None, "amount_cents": 12705,
    }
    assert service.revision == revision


def test_long_custom_range_and_off_budget_scope_do_not_mix_currencies_or_other_dates(store, monkeypatch):
    service = LedgerService(store)
    wallet = service.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    reserve = service.add_account("personal", {"name": "Reserve", "type": "depository", "onBudget": False, "balance": 0})
    euro = service.add_account("personal", {"name": "EUR", "type": "depository", "currency": "EUR", "balance": 0})
    for account, day, name, amount, category in [
        (wallet, "2024-12-04", "Too early", -300, None), (wallet, "2024-12-05", "Garden", -850, None),
        (wallet, "2025-10-05", "Snack", 560, "groceries"), (reserve, "2025-11-01", "Studio", -750, None),
        (wallet, "2026-01-02", "Snack", -50, "groceries"), (euro, "2026-01-02", "Euro", -9000, None),
        (reserve, "2026-01-09", "Reserve", 130, None), (wallet, "2026-01-10", "Too late", 700, None),
    ]:
        service.add_transaction("personal", {"accountId": account, "date": day, "amount": amount,
                                            "merchant": name, "categoryId": category})
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    snapshot = build_snapshot("personal", view)
    period = dict(overview_period="custom", overview_from="2024-12-05", overview_to="2026-01-09")

    def read(reader=service, **options):
        data, opts = cash_flow_snapshot(snapshot, view, QueryParams({**period, **options}), reader)
        assert "error" not in opts
        return totals(data)

    assert read() == {("income", "Garden"): 850, ("expense", "groceries"): 510}
    assert read(overview_account=reserve) == {("income", "Studio"): 750, ("expense", None): 130}
    assert read(overview_account_all="1", overview_category="uncategorized") == {
        ("income", "Garden"): 850, ("income", "Studio"): 750, ("expense", None): 130, ("excluded", None): 510,
    }
    _, tagged = filtered_insights(service, view, SimpleNamespace(matches=lambda row: row["merchant"] == "Snack"))
    assert read(tagged) == {("expense", "groceries"): 510}
    assert read(overview_account_none="1") == read(overview_category_none="1") == {}
    for invalid in ({"overview_from": "2026-02-11"}, {"overview_account": euro}, {"overview_category": "missing"}):
        projection, opts = cash_flow_snapshot(snapshot, view, QueryParams({**period, **invalid}), service)
        assert opts["error"] and not projection.cash_activity

    def limit(*args, **kwargs):
        raise InsightRangeTooLarge("Too many rows.")

    monkeypatch.setattr(service, "insight_spending", limit)
    assert cash_flow_snapshot(snapshot, view, QueryParams(period), service)[1]["error"] == "Too many rows."


def test_gallery_shares_current_register_and_does_not_use_another_reports_filters(store, monkeypatch):
    service = LedgerService(store)
    wallet = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    service.add_transaction("personal", {"accountId": wallet, "date": "2026-01-07", "amount": 98,
                                         "merchant": "Paper", "categoryId": None})
    monkeypatch.setattr("whab.web.cash_flow.current_month", lambda: "2026-01")
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2026-01")
    view = select_currency(service.workspace("personal", "2024-12"), "USD")
    snapshot = build_snapshot("personal", view)
    current = current_gallery_view(snapshot, view, service)

    def reject(*args, **kwargs):
        raise AssertionError("A second read is unnecessary")

    reader = SimpleNamespace(insight_spending=reject)
    query = QueryParams(overview_account_none="1", return_report="overview")
    projection, _ = cash_flow_snapshot(snapshot, current, query, reader, gallery=True)
    assert totals(projection) == {("expense", None): 98}
    assert payee_spending(snapshot, current, query, reader, gallery=True)[1]["rows"][0]["amount"] == 98
    same = build_snapshot("personal", select_currency(service.workspace("personal", "2026-01"), "USD"))
    assert current_gallery_view(same, current, reader) is current

    def limit(*args, **kwargs):
        raise InsightRangeTooLarge("Narrow the range.")

    limited = current_gallery_view(snapshot, view, SimpleNamespace(insight_spending=limit))
    assert cash_flow_snapshot(snapshot, limited, query, reader, gallery=True)[1]["error"] == "Narrow the range."
    assert payee_spending(snapshot, limited, query, reader, gallery=True)[0]["error"] == "Narrow the range."
