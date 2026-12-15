"""Spending overview uses the same posted expenses in filters, totals and both area charts."""

import pytest
from starlette.datastructures import QueryParams

from whab.domain.budget import select_currency
from whab.domain.errors import StoreError
from whab.services.ledger import InsightRangeTooLarge, LedgerService
from whab.web.plugin_snapshot import build_snapshot
from whab.web.spending_overview import spending_overview


def test_scoped_overview_off_budget_is_explicit_and_read_only(store):
    service = LedgerService(store)
    wallet = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    savings = service.add_account("personal", {"name": "Tracker", "type": "depository", "onBudget": False, "balance": 0})
    food = service.add_category("personal", {"name": "Deli", "group": "Food", "target": 0})
    travel = service.add_category("personal", {"name": "Rail", "group": "Travel", "target": 0})
    for account, category, amount in [(wallet, food, 3000), (wallet, food, -500), (wallet, travel, -1000),
                                      (wallet, None, 500), (savings, travel, 1200)]:
        service.add_transaction("personal", {"accountId": account, "date": "2026-01-15",
                                             "amount": amount, "categoryId": category, "merchant": "Test"})
    revision = service.revision
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    snapshot = build_snapshot("personal", view)

    def read(**params):
        options, result = spending_overview(snapshot, view, QueryParams(params), service)
        assert "error" not in options
        return result

    chart = read()
    assert chart["purchases"] == 2
    assert chart["totals"] == [0, 0, 0, 0, 0, 2000]
    assert chart["totals"][-1] == view["summary"]["spent"]
    assert chart["months"][0] == "2025-08"
    assert {row["label"]: row["sharesBps"][-1] for row in chart["series"]} == {
        "Food": 8333, "Travel": 0, "Uncategorized": 1667,
    }
    assert read(overview_account_all="1")["totals"][-1] == 3200
    assert read(overview_account_except=wallet)["totals"][-1] == 1200
    assert read(overview_account=savings, overview_category="category:" + travel)["purchases"] == 1
    refunds = read(overview_group="category", overview_category="category:" + travel)
    assert refunds["totals"][-1] == -1000
    assert refunds["series"][0]["sharesBps"] == [None] * 6
    assert read(overview_category_except="uncategorized")["purchases"] == 1
    assert read(overview_account_none="1")["series"] == []
    assert read(overview_category_set="1")["purchases"] == 0
    for invalid in ("overview_group=bad", "overview_category=missing", "overview_account_all=1&overview_account_none=1"):
        options, chart = spending_overview(snapshot, view, QueryParams(invalid), service)
        assert options["error"] and chart is None
    # Existing plugins still receive only on-budget spending.
    with pytest.raises(StoreError, match="account is unavailable"):
        service.insight_spending("personal", "2026-01", "2026-01", "USD", account_ids=[savings])
    assert service.revision == revision


def test_empty_budget_and_bounded_overview_reads(store, monkeypatch):
    service = LedgerService(store)

    def report():
        view = select_currency(service.workspace("personal", "2026-01"), "USD")
        return spending_overview(build_snapshot("personal", view), view, QueryParams(), service)

    def over_limit(*args, **kwargs):
        raise InsightRangeTooLarge("Request too large.")

    monkeypatch.setattr(service, "insight_spending", over_limit)
    options, chart = report()
    assert options["account_none"] and chart["totals"] == [0] * 6
    service.add_account("personal", {"name": "Cash", "type": "depository", "balance": 0})
    options, chart = report()
    assert chart is None and "Choose fewer accounts" in options["error"]


def test_overview_inclusive_range_reconciles_purchases_and_partial_months(store):
    service = LedgerService(store)
    account = service.add_account("personal", {"name": "Local", "type": "depository", "balance": 0})
    tracked = service.add_account("personal", {"name": "Track", "type": "depository", "onBudget": False, "balance": 0})
    food = service.add_category("personal", {"group": "Meals", "name": "Market", "target": 0})
    for day, amount, owner in [
        ("2022-12-14", 5000, account), ("2022-12-15", 700, account), ("2023-01-02", -50, account),
        ("2023-12-03", 950, account), ("2024-01-02", 650, tracked),
        ("2024-02-05", 900, account), ("2024-02-10", -75, account), ("2024-02-11", 3000, account),
    ]:
        service.add_transaction("personal", {"accountId": owner, "date": day, "amount": amount,
                                             "merchant": "Fictional", "categoryId": food})
    view = select_currency(service.workspace("personal", "2025-03"), "USD")
    snapshot = build_snapshot("personal", view)
    fields = dict(overview_period="custom", overview_from="2022-12-15", overview_to="2024-02-10")
    options, chart = spending_overview(snapshot, view, QueryParams(fields), service)
    assert chart["months"][::12] == ["2022-12", "2023-12"]
    assert len(chart["months"]) == 15 and chart["months"][-1] == "2024-02"
    assert chart["totals"] == [700, -50] + [0] * 10 + [950, 0, 825]
    assert chart["purchases"] == 1 and options["range_purchases"] == 3
    assert chart["series"][0]["sharesBps"] == [10000] + [None] * 11 + [10000, None, 10000]
    options, chart = spending_overview(snapshot, view, QueryParams(**fields, overview_account_all="1"), service)
    assert chart["totals"][-2] == 650 and options["range_purchases"] == 4
    options, chart = spending_overview(snapshot, view, QueryParams(**fields, overview_category_none="1"), service)
    assert chart["totals"] == [0] * 15 and not options["range_purchases"]
    _, chart = spending_overview(snapshot, view, QueryParams(overview_period="selected"), service)
    assert chart["months"][0] == "2025-01" and chart["months"][-1] == "2025-12"


def test_gallery_overview_reuses_monthly_projection_and_limits_fallback(store, monkeypatch):
    from dataclasses import replace

    from whab.web.spending_overview import overview_preview

    service = LedgerService(store)
    account = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    service.add_transaction("personal", {"accountId": account, "date": "2026-01-08", "amount": 250,
                                         "merchant": "Test", "categoryId": None})
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    snapshot = build_snapshot("personal", view)
    periods = service.insight_spending("personal", "2025-08", "2026-01", "USD")
    default = spending_overview(snapshot, view, QueryParams(), service)[1]
    expected = {k: default[k] for k in ("series", "totals", "groupBy", "months")}
    assert overview_preview(snapshot, service, monthly_loaded=False) == expected
    reads = []

    def limit(*args, **kwargs):
        reads.append(args)
        raise InsightRangeTooLarge("Too large")

    monkeypatch.setattr(service, "insight_spending", limit)
    assert overview_preview(replace(snapshot, spending=periods), service, monthly_loaded=True) == expected
    assert overview_preview(snapshot, service, monthly_loaded=True) is None and not reads
    assert overview_preview(snapshot, service, monthly_loaded=False) is None and len(reads) == 1
