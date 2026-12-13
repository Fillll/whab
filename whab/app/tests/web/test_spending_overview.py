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
