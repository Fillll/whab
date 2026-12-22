"""UI replacement and headless mode exercise the real host without default visuals."""

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from whab.app import create_app
from whab.config import Settings
from whab.plugins import Plugin, PluginError, PluginRegistry, UserInterface


def settings(home, ui):
    return Settings(home, 5173, "sandbox", "", "", "", False, "", "", (), ui=ui)


def test_headless_keeps_ledger_api_without_importing_any_visual_plugin(tmp_path):
    script = """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from whab.app import create_app
from whab.config import Settings
settings = Settings(Path(sys.argv[1]), 5173, "sandbox", "", "", "", False, "", "", (), ui="")
with TestClient(create_app(settings=settings), base_url="https://127.0.0.1:5173") as client:
    assert client.get("/").status_code == 404
    assert client.get("/static/app.js").status_code == 404
    assert client.get("/api/workspace?workspace=demo").status_code == 200
    assert client.get("/api/export?workspace=demo").status_code == 200
    plugins = client.get("/api/plugins").json()["plugins"]
    assert [(p["id"], p["kinds"]) for p in plugins] == [("sqlite", ["storage"])]
assert not any(name.startswith(("whab_plugin_web", "whab_plugin_plaid")) for name in sys.modules)
"""
    subprocess.run(
        [sys.executable, "-I", "-c", script, str(tmp_path)],
        check=True, capture_output=True, text=True,
    )


def test_another_ui_supplies_its_views_templates_assets_and_keeps_host_guards(tmp_path, store, monkeypatch):
    monkeypatch.setattr("whab.web.routes.pages.current_month", lambda: "2026-11")
    monkeypatch.setattr("whab.web.transaction_filters.current_month", lambda: "2026-11")
    templates, static = tmp_path / "templates", tmp_path / "static"
    templates.mkdir()
    static.mkdir()
    (templates / "base.html").write_text("Alternative UI {{ label }} {{ month }} {{ version }}")
    (static / "custom.css").write_text("body { color: navy; }")
    seen = []

    def build(data, status, items, **options):
        seen.append((data, options))
        return {"label": "<script>fictional</script>"}

    ui = UserInterface(templates, static, build)
    registry = PluginRegistry((Plugin("alternate", "Alternate UI", ui=ui),))
    with TestClient(
        create_app(store=store, settings=settings(tmp_path, "alternate"), plugins=registry),
        base_url="https://127.0.0.1:5173",
    ) as client:
        for page in ("budget", "transactions", "insights", "accounts"):
            result = client.get(f"/budgets/demo/{page}/2026-10/usd")
            assert result.status_code == 200
            month = "2026-11" if page == "accounts" else "2026-10"
            assert f"Alternative UI &lt;script&gt;fictional&lt;/script&gt; {month}" in result.text
            assert seen[-1][1]["workspace"] == "demo"
            assert "periods" not in seen[-1][0]
            assert {"summary", "budget", "trend", "budgetStartMonth"} <= seen[-1][0].keys()
        assert client.get("/static/custom.css").status_code == 200
        assert client.get("/static/app.js").status_code == 404
        assert client.get("/api/workspace?workspace=demo").status_code == 200
        assert client.get("/", headers={"host": "foreign.example"}).status_code == 403
        assert client.get("/").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("month,expected", [
    ("2026-12", ["2026-12", "2027-01", "2027-02"]),
    ("2200-11", ["2200-11", "2200-12"]),
    ("2200-12", ["2200-12"]),
])
def test_multi_month_ui_receives_currency_scoped_core_periods_only_for_budget(tmp_path, store, month, expected):
    templates, static = tmp_path / "templates", tmp_path / "static"
    templates.mkdir()
    static.mkdir()
    (templates / "base.html").write_text("Alternate budget {{ month }} {{ data.currency }}")
    store.add_account("personal", {
        "name": "Euro cash", "type": "depository", "balance": 50000, "currency": "EUR",
    })
    euro_category = store.add_category("personal", {
        "name": "Euro food", "group": "Euro living", "target": 0, "currency": "EUR",
    })
    seen = []

    def build(data, status, items, **options):
        seen.append(data)
        return {}

    ui = UserInterface(templates, static, build, budget_months=3)
    registry = PluginRegistry((Plugin("alternate", "Alternate UI", ui=ui),))
    with TestClient(
        create_app(store=store, settings=settings(tmp_path, "alternate"), plugins=registry),
        base_url="https://127.0.0.1:5173",
    ) as client:
        result = client.get(f"/budgets/home/budget/{month}/eur")
        assert result.status_code == 200
        assert f"Alternate budget {month} EUR" in result.text
        data = seen[-1]
        assert [period["month"] for period in data["periods"]] == expected
        service = client.app.state.ledger_service
        for period in data["periods"]:
            assert "periods" not in period
            assert period["currency"] == "EUR"
            assert {row["currency"] for row in period["accounts"]} == {"EUR"}
            assert {row["id"] for row in period["categories"]} == {euro_category}
            assert period["summary"] == service.workspace("personal", period["month"])["summariesByCurrency"]["EUR"]
        assert {key: value for key, value in data.items() if key not in {"periods", "allAccounts", "viewPreferences"}} == data["periods"][0]
        assert data["allAccounts"] == service.accounts("personal")
        assert data["viewPreferences"] == {"defaultCurrency": "USD", "hiddenAccountIds": []}
        for page in ("transactions", "insights", "accounts"):
            assert client.get(f"/budgets/home/{page}/{month}/eur").status_code == 200
            assert "periods" not in seen[-1]


def test_missing_ui_fails_instead_of_falling_back(tmp_path, store):
    with pytest.raises(PluginError, match="not enabled"):
        create_app(store=store, settings=settings(tmp_path, "absent"), plugins=PluginRegistry())


@pytest.mark.parametrize("failure", ["builder", "template-helper", "template-syntax"])
def test_ui_failure_is_sanitized_and_api_stays_usable(tmp_path, store, failure):
    templates, static = tmp_path / "templates", tmp_path / "static"
    templates.mkdir()
    static.mkdir()
    (templates / "base.html").write_text(
        "{% if FICTIONAL_PRIVATE_UI_ERROR" if failure == "template-syntax" else "{{ fail() }}"
    )

    def fail(*args, **kwargs):
        raise RuntimeError("FICTIONAL_PRIVATE_UI_ERROR")

    builder = fail if failure == "builder" else lambda *args, **kwargs: {"fail": fail}
    registry = PluginRegistry((Plugin("broken", "Broken UI", ui=UserInterface(templates, static, builder)),))
    with TestClient(
        create_app(store=store, settings=settings(tmp_path, "broken"), plugins=registry),
        base_url="https://127.0.0.1:5173",
    ) as client:
        response = client.get("/")
        assert response.status_code == 400
        assert "could not render" in response.text
        assert "FICTIONAL_PRIVATE" not in response.text
        assert client.get("/api/workspace?workspace=demo").status_code == 200


@pytest.mark.parametrize("lightweight", [False, True])
def test_transaction_ui_projection_is_opt_in_and_preserves_filters(tmp_path, store, lightweight):
    templates, static = tmp_path / "templates", tmp_path / "static"
    templates.mkdir()
    static.mkdir()
    (templates / "base.html").write_text("Register")
    seen = []
    account = store.add_account("personal", {"name": "One", "type": "depository", "balance": 0})
    other = store.add_account("personal", {"name": "Two", "type": "depository", "balance": 0})
    for identifier, month in ((account, "2026-09"), (account, "2026-10"), (other, "2026-10")):
        store.add_transaction("personal", {
            "accountId": identifier, "date": month + "-05", "merchant": "Purchase",
            "amount": 100, "categoryId": None,
        })
    ui = UserInterface(templates, static, lambda data, *_args, **_kwargs: seen.append(data) or {},
                       lightweight_transactions=lightweight)
    with TestClient(
        create_app(store=store, settings=settings(tmp_path, "alternate"),
                   plugins=PluginRegistry((Plugin("alternate", "Alternate", ui=ui),))),
        base_url="https://127.0.0.1:5173",
    ) as client:
        for suffix, expected in (("", 1), ("&all_dates=true", 2)):
            assert client.get(f"/budgets/home/transactions/2026-10/usd?account={account}" + suffix).status_code == 200
            assert len(seen[-1]["transactions"]) == expected
            assert {row["accountId"] for row in seen[-1]["transactions"]} == {account}
            assert ("summary" in seen[-1]) is not lightweight


@pytest.mark.parametrize("compact", [True, False])
def test_budget_planner_uses_only_visible_currency_scoped_periods(tmp_path, store, monkeypatch, compact):
    if not compact:
        monkeypatch.setattr(store, "budget_planner", None)
    account = store.add_account("personal", {"name": "Cash", "type": "depository", "balance": 20000})
    store.add_transaction("personal", {
        "accountId": account, "date": "2026-10-10", "merchant": "Synthetic", "amount": 250,
    })
    seen = []

    def build(data, *args, **options):
        seen.append(data)
        return {}

    (tmp_path / "base.html").write_text("Planner")
    ui = UserInterface(tmp_path, tmp_path, build, budget_months=5, lightweight_budget=True)
    registry = PluginRegistry((Plugin("alternate", "Alternate UI", ui=ui),))
    with TestClient(
        create_app(store=store, settings=settings(tmp_path, "alternate"), plugins=registry),
        base_url="https://127.0.0.1:5173",
    ) as client:
        for query, count in [("", 3), ("?months=1", 1), ("?months=5", 5), ("?months=100", 3)]:
            assert client.get(f"/budgets/home/budget/2026-10/usd{query}").status_code == 200
            data = seen[-1]
            assert len(data["periods"]) == count
            assert all("transactions" not in period and "accounts" not in period for period in data["periods"])
            assert data["transactions"] == []
            assert data["toReview"] == 1
            assert data["periods"][0]["uncategorizedSpending"] == 250
            assert data["periods"][0]["summary"] == data["summary"]
        assert client.get("/budgets/home/budget/2026-10/eur").status_code == 200
        assert seen[-1]["toReview"] == seen[-1]["uncategorizedSpending"] == 0
        assert client.get("/budgets/home/budget/2200-12/usd?months=5").status_code == 200
        assert len(seen[-1]["periods"]) == 1


@pytest.mark.parametrize("opted_in,available", [(False, True), (True, True), (True, False)])
def test_only_opted_in_category_detail_can_omit_month_rows(tmp_path, store, monkeypatch, opted_in, available):
    if not available:
        monkeypatch.setattr(store, "category_report_metadata", None)
    account = store.add_account("personal", {"name": "Travel", "type": "depository", "balance": 500})
    store.add_transaction("personal", {"accountId": account, "date": "2026-10-12", "merchant": "Fictional",
                                       "amount": 300, "categoryId": None})
    seen = []
    (tmp_path / "base.html").write_text("Fictional chart")
    ui = UserInterface(tmp_path, tmp_path, lambda data, *_args, **_kwargs: seen.append(data) or {},
                       lightweight_category_report=opted_in)
    registry = PluginRegistry((Plugin("alternate", "Alternate", ui=ui),))
    with TestClient(create_app(store=store, settings=settings(tmp_path, "alternate"), plugins=registry),
                    base_url="https://127.0.0.1:5173") as client:
        address = "/budgets/home/insights/2026-10/usd"
        for query in ("?insight_report=categories", "?insight_report=overview", ""):
            assert client.get(address + query).status_code == 200
            data = seen[-1]
            assert data["month"] == "2026-10" and data["currency"] == "USD"
            if opted_in and available and query == "?insight_report=categories":
                assert data["transactions"] == data["budget"] == [] and data["toReview"] == 1
            else:
                assert [row["merchant"] for row in data["transactions"]] == ["Fictional"]
