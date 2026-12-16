"""Date-bounded spending projections use the same ledger rules for every view."""

import pytest
from starlette.datastructures import QueryParams

from whab.domain.budget import select_currency
from whab.domain.errors import StoreError
from whab.services.ledger import InsightRangeTooLarge, LedgerService
from whab.web.category_spending import category_preview, category_spending
from whab.web.plugin_snapshot import build_snapshot
from whab.web.spending_filters import report_dates


@pytest.mark.parametrize(("preset", "start", "end"), [
    ("month", "2024-02-01", "2024-02-29"), ("current", "2026-04-01", "2026-04-30"),
    ("last3", "2023-12-01", "2024-02-29"), ("last6", "2023-09-01", "2024-02-29"),
    ("year", "2026-01-01", "2026-12-31"), ("previous", "2025-01-01", "2025-12-31"),
    ("selected", "2024-01-01", "2024-12-31"),
])
def test_whole_calendar_presets(monkeypatch, preset, start, end):
    monkeypatch.setattr("whab.web.spending_filters.current_month", lambda: "2026-04")
    options = {}
    report_dates(options, QueryParams(overview_period=preset), "2024-02")
    assert options == {"period": preset, "start": start, "end": end}


@pytest.mark.parametrize("prefix", ["overview", "payee"])
@pytest.mark.parametrize(("preset", "start", "end"), [
    ("month", "2024-02-01", "2024-02-29"), ("last3", "2023-12-01", "2024-02-29"),
    ("last6", "2023-09-01", "2024-02-29"), ("selected", "2024-01-01", "2024-12-31"),
])
def test_explicit_reference_dates_on_native_form_submission(prefix, preset, start, end):
    fields = {prefix + "_period": preset, prefix + "_year": "2024"}
    if preset != "selected":
        fields[prefix + "_month"] = "02"
    options = {}
    report_dates(options, QueryParams(fields), "2026-12", prefix=prefix)
    assert (options["start"], options["end"]) == (start, end)
    assert options["anchor"] == ("2024-12" if preset == "selected" else "2024-02")


def test_period_totals_are_scoped_signed_and_inclusive(store, monkeypatch):
    service = LedgerService(store)
    wallet = service.add_account("personal", {"name": "Purse", "type": "depository", "balance": 0})
    reserve = service.add_account("personal", {"name": "Reserve", "type": "depository", "balance": 0, "onBudget": False})
    euro = service.add_account("personal", {"name": "Other currency", "type": "depository", "balance": 0, "currency": "EUR"})
    food, cafe, rail = [service.add_category("personal", {"group": group, "name": name, "target": 0})
                        for group, name in (("Food", "Market"), ("Food", "Cafe"), ("Transit", "Rail"))]
    for account, day, category, amount in [
        (wallet, "2022-12-15", food, 9000), (wallet, "2022-12-16", food, 3000),
        (wallet, "2024-02-11", cafe, -200), (wallet, "2024-02-12", None, 75),
        (wallet, "2024-02-12", None, -75), (wallet, "2024-02-13", rail, 125),
        (wallet, "2024-02-14", food, 1000), (reserve, "2024-02-08", rail, 5000),
        (euro, "2024-02-13", None, 4000),
    ]:
        service.add_transaction("personal", {"accountId": account, "date": day, "merchant": "Test",
                                             "categoryId": category, "amount": amount})
    view = select_currency(service.workspace("personal", "2024-02"), "USD")
    snapshot = build_snapshot("personal", view)
    revision = service.revision

    def read(**params):
        options, rows = category_spending(snapshot, QueryParams(params), service)
        assert "error" not in options
        return {row["label"]: row["amount"] for row in rows}

    assert read() == {"Food": 800, "Transit": 125, "Uncategorized": 75}
    assert category_preview(snapshot, view) == category_spending(snapshot, QueryParams(), service)[1]
    custom = dict(overview_period="custom", overview_from="2022-12-16", overview_to="2024-02-13")
    for mode in ("linear", "treemap", "pie"):
        assert read(**custom, overview_view=mode) == {"Food": 2800, "Transit": 125, "Uncategorized": 75}
        assert read(**custom, overview_view=mode, overview_group="category", overview_account_all="1") == {
            "Food / Market": 3000, "Food / Cafe": -200, "Transit / Rail": 5125, "Uncategorized": 75,
        }
    assert read(overview_account_except=wallet, overview_category="category:" + rail) == {"Transit": 5000}
    assert read(overview_category="uncategorized") == {"Uncategorized": 75}
    assert read(overview_category_none="1") == read(overview_account_none="1") == {}
    assert read(overview_period="custom", overview_from="2024-02-13", overview_to="2024-02-13") == {"Transit": 125}
    for invalid in ("overview_period=wrong", "overview_period=custom", "overview_view=bad", "overview_account=" + euro,
                    "overview_period=custom&overview_from=2023-02-29&overview_to=2024-01-01",
                    "overview_period=custom&overview_from=2024-01-01&overview_to=2023-01-01",
                    "overview_period=custom&overview_from=1990-01-01&overview_to=2024-02-29",
                    "overview_period=month&overview_period=year", "overview_view=pie&overview_view=linear"):
        options, rows = category_spending(snapshot, QueryParams(invalid), service)
        assert options["error"] and not rows
    with pytest.raises(StoreError, match="Invalid report"):
        service.insight_spending("personal", "2024-02", "2024-02", "USD", date_bounds=("2024-01-31", "2024-02-02"))
    assert service.revision == revision

    def limit(*args, **kwargs):
        raise InsightRangeTooLarge("Choose fewer months.")

    monkeypatch.setattr(service, "insight_spending", limit)
    assert read(overview_account_none="1") == {}
    options, rows = category_spending(snapshot, QueryParams(), service)
    assert options["error"] == "Choose fewer months." and not rows


def test_month_only_backend_honors_endpoints_and_excludes_pending_and_transfers(store):
    from types import SimpleNamespace

    from whab.services.transaction_tags import filtered_insights

    service = LedgerService(store)
    cash = service.add_account("personal", {"name": "Wallet", "type": "depository", "balance": 0})
    for n in range(1, 7):
        service.add_transaction("personal", {"accountId": cash, "date": f"2026-01-{n:02d}", "merchant": f"Place {n}",
                                             "categoryId": "groceries", "amount": 100 * n})
    view = select_currency(service.workspace("personal", "2026-01"), "USD")
    snapshot = build_snapshot("personal", view)

    def transactions(*args, **kwargs):
        return [{**row, "pending": row["merchant"] == "Place 3", "isTransfer": row["merchant"] == "Place 4"}
                for row in store.transactions(*args, **kwargs)]

    fallback = LedgerService(SimpleNamespace(accounts=store.accounts, categories=store.categories, transactions=transactions))
    query = QueryParams(overview_period="custom", overview_from="2026-01-02", overview_to="2026-01-05")
    assert sum(r["amount"] for r in category_spending(snapshot, query, fallback)[1]) == 700
    _, tagged = filtered_insights(fallback, view, SimpleNamespace(matches=lambda row: row["merchant"] == "Place 5"))
    assert sum(r["amount"] for r in category_spending(snapshot, query, tagged)[1]) == 500
