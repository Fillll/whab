"""Plugin execution through the real HTTP and Jinja boundaries."""

import asyncio
import csv
import io
import json
from dataclasses import asdict
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from whab_plugin_sqlite import Store

from tests.support.ui import make_ui
from whab.app import create_app
from whab.config import Settings
from whab.domain.categories import category_group_id
from whab.plugins import (
    Capability,
    ExportTable,
    Insight,
    Plugin,
    PluginContract,
    PluginError,
    PluginRegistry,
    SpendingCategory,
    SpendingMonth,
)
from whab.services.ledger import LedgerService
from whab.web.routes.pages import gallery_response


def make_client(store, registry, home):
    settings = Settings(
        home,
        5173,
        "sandbox",
        "",
        "",
        "",
        False,
        "",
        "",
        ui="fixture-ui",
    )
    return TestClient(
        create_app(store=store, settings=settings, plugins=PluginRegistry((*registry._plugins, make_ui(home)))),
        base_url="https://127.0.0.1:5173",
    )


def test_plugin_gets_only_selected_workspace_month_without_connection_secrets(tmp_path):
    store = Store(":memory:", month="2026-10")
    account = store.add_account(
        "personal", {"name": "Fictional cash", "type": "depository", "balance": 10000}
    )
    for day in ("2026-09-20", "2026-10-20"):
        store.add_transaction(
            "personal",
            {
                "accountId": account,
                "date": day,
                "merchant": "Fictional grocer",
                "amount": 100,
                "categoryId": "groceries",
            },
        )
    store.save_item("fake-item", "fictional-encrypted-token", "Fake institution")
    seen = []

    def insights(snapshot):
        seen.append(snapshot)
        return (Insight("<b>Heading</b>", "<script>value</script>"),)

    registry = PluginRegistry((Plugin("test", "Test report", insights=insights),))
    try:
        with make_client(store, registry, tmp_path) as client:
            # Hooks do not run on unrelated pages.
            assert client.get("/budgets/home/budget/current-month/usd").status_code == 200
            assert not seen
            response = client.get("/budgets/home/insights/2026-10/usd")
            assert response.status_code == 200
            snapshot = seen[-1]
            assert snapshot.workspace == "personal"
            assert [a.id for a in snapshot.accounts] == [account]
            assert [t.date for t in snapshot.transactions] == ["2026-10-20"]
            assert "token" not in str(asdict(snapshot))
            assert "Fake institution" not in str(asdict(snapshot))
            response = client.get("/budgets/demo/insights/2026-10/usd")
            assert response.status_code == 200
            assert all(a.id != account for a in seen[-1].accounts)
    finally:
        store.close()


def test_visual_report_filters_scope_the_aggregate_without_changing_legacy_inputs(store, tmp_path):
    categories = (store.add_category("personal", {"name": "Fuel", "group": "Travel"}),
                  store.add_category("personal", {"name": "Fuel", "group": "Home"}))
    accounts = tuple(store.add_account("personal", {"name": name, "type": "depository", "balance": 0})
                     for name in ("Fictional checking", "Fictional savings"))
    for account, category, month, amount in (
        (accounts[0], categories[0], "2026-09", 100),
        (accounts[0], categories[1], "2026-10", 200),
        (accounts[1], categories[0], "2026-10", 300),
    ):
        store.add_transaction("personal", {"accountId": account, "categoryId": category,
                                           "date": month + "-20", "merchant": "Fictional", "amount": amount})
    captured = {"visual": [], "legacy": []}

    def observe(kind):
        def report(snapshot):
            captured[kind].append(snapshot)
            return ()
        return report

    reports = PluginRegistry((
        Plugin("visual", "Visual", insights=observe("visual"),
               contract=PluginContract(provides=(Capability("reporting.insights", 2),))),
        Plugin("legacy", "Legacy", insights=observe("legacy")),
    ))
    selection = {"insight_from": "2026-09", "insight_to": "2026-10", "insight_account": accounts[0],
                 "insight_category_group": category_group_id("Travel"), "insight_category": f"category:{categories[0]}"}
    with make_client(store, reports, tmp_path) as client:
        path = "/budgets/home/insights/2026-10/usd"
        assert client.get(path, params=selection).status_code == 200
        visual = captured["visual"][-1]
        legacy = captured["legacy"][-1]
        assert visual.spending == (SpendingMonth("2026-09", 0, (SpendingCategory(categories[0], 100),)),
                                   SpendingMonth("2026-10", 0, ()))
        assert not legacy.spending and visual.transactions == legacy.transactions
        assert [row.date for row in legacy.transactions] == ["2026-10-20", "2026-10-20"]
        combined = {**selection, "insight_account": [accounts[0], "", accounts[1], accounts[0]],
                    "insight_category_group": [category_group_id("Travel"), category_group_id("Home")],
                    "insight_category": [f"category:{identifier}" for identifier in categories]}
        response = client.get(path, params=combined)
        assert response.status_code == 200
        visual = captured["visual"][-1]
        assert visual.spending[0] == SpendingMonth("2026-09", 0, (SpendingCategory(categories[0], 100),))
        assert {row.category_id: row.amount_cents for row in visual.spending[1].categories} == {
            categories[0]: 300, categories[1]: 200,
        }
        canonical = response.context["client_context"]["canonicalUrl"]
        parameters = parse_qs(urlsplit(canonical).query)
        assert parameters["insight_account"] == list(accounts)
        for key in ("insight_category_group", "insight_category"):
            assert parameters[key] == combined[key]
        assert client.get(canonical).status_code == 200
        assert captured["visual"][-1].spending == visual.spending
        none_selected = {key: value for key, value in combined.items() if key != "insight_category"}
        none_selected["insight_category_none"] = "1"
        response = client.get(path, params=none_selected)
        assert response.status_code == 200
        assert response.context["insight_options"]["category_none"]
        assert captured["visual"][-1].spending == (
            SpendingMonth("2026-09", 0, ()), SpendingMonth("2026-10", 0, ()),
        )
        assert not captured["legacy"][-1].spending
        canonical = response.context["client_context"]["canonicalUrl"]
        parameters = parse_qs(urlsplit(canonical).query)
        assert parameters["insight_category_none"] == ["1"]
        assert parameters["insight_account"] == list(accounts)
        assert client.get(canonical).status_code == 200
        assert captured["visual"][-1].spending[-1] == SpendingMonth("2026-10", 0, ())
        invalid = client.get(path, params={"insight_category_none": ["0", "1"]})
        assert invalid.status_code == 200
        assert not captured["visual"][-1].spending
        assert invalid.context["insight_options"]["error"] == "Choose values or deselect all for categories."
        parameters = parse_qs(urlsplit(invalid.context["client_context"]["canonicalUrl"]).query)
        assert parameters["insight_category_none"] == ["0", "1"]
        assert client.get(path, params={**selection, "insight_account": [accounts[0], "absent"]}).status_code == 200
        assert not captured["visual"][-1].spending
        assert client.get(path.replace("/home/", "/demo/"), params=combined).status_code == 200
        assert captured["visual"][-1].workspace == "demo" and not captured["visual"][-1].spending
        oversized = client.get(path, params={**selection, "insight_account": [accounts[0]] * 126})
        assert oversized.status_code == 400
        assert "Too many choices in this Monthly spending link." in oversized.json()["error"]


def test_plugin_csv_is_scoped_escaped_and_guarded_like_core_routes(tmp_path):
    store = Store(":memory:", month="2026-10")

    def export(snapshot):
        assert snapshot.workspace == "demo" and snapshot.month == "2026-10"
        return ExportTable(("=Heading", "amount_cents"), (("\t=SUM(1,2)", -1234),))

    registry = PluginRegistry((Plugin("test", "Test export", export=export),))
    try:
        with make_client(store, registry, tmp_path) as client:
            path = "/api/plugins/test/export?workspace=demo&month=2026-10"
            result = client.get(path)
            assert result.status_code == 200
            rows = list(csv.reader(io.StringIO(result.text)))
            assert rows == [["'=Heading", "amount_cents"], ["'\t=SUM(1,2)", "-1234"]]
            assert result.headers["cache-control"] == "no-store"
            assert "whab-test-demo-2026-10.csv" in result.headers["content-disposition"]
            assert client.get(path, headers={"host": "evil.example"}).status_code == 403
            assert client.get(path, headers={"origin": "https://evil.example"}).status_code == 403
            assert (
                client.get(path.replace("workspace=demo", "workspace=unknown")).status_code == 400
            )
            assert client.get(path.replace("2026-10", "2026-13")).status_code == 400
            assert client.get(path.replace("/test/", "/disabled/")).status_code == 404
            descriptions = {row["id"]: row for row in client.get("/api/plugins").json()["plugins"]}
            assert descriptions["test"]["has_export"] is True
    finally:
        store.close()


def test_plugin_failures_do_not_expose_exception_or_break_core_pages(tmp_path):
    store = Store(":memory:", month="2026-10")

    def fail(_snapshot):
        raise RuntimeError("FICTIONAL_SECRET_DO_NOT_EXPOSE")

    registry = PluginRegistry((Plugin("broken", "Broken report", insights=fail, export=fail),))
    try:
        with make_client(store, registry, tmp_path) as client:
            page = client.get("/budgets/demo/insights/2026-10/usd")
            assert page.status_code == 200
            assert "could not be generated" in page.text
            assert "FICTIONAL_SECRET" not in page.text
            export = client.get("/api/plugins/broken/export?workspace=demo&month=2026-10")
            assert export.status_code == 400
            assert "FICTIONAL_SECRET" not in export.text
            assert client.get("/budgets/demo/budget/current-month/usd").status_code == 200
    finally:
        store.close()


def test_gallery_stream_is_opt_in_scoped_and_skips_unrequested_hooks(store, tmp_path):
    calls = []

    def report(name):
        def run(snapshot):
            calls.append((name, snapshot.workspace, snapshot.currency))
            return (Insight(name, "Fictional"),)
        return Plugin(name, name, insights=run)

    registry = PluginRegistry((report("first"), report("second")))
    route = "/budgets/demo/insights/2026-10/usd"
    stream = {"X-WHAB-Page-Fragment": "1", "X-WHAB-Insights-Stream": "1"}
    with make_client(store, registry, tmp_path) as client:
        response = client.get(route, headers=stream)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.headers["content-type"] == "application/x-ndjson"
        assert response.headers["X-WHAB-Insights-Stream"] == "1"
        assert all(name in response.headers["vary"] for name in stream)
        first, header, body = map(json.loads, response.text.splitlines())
        assert first == {key: value for key, value in header.items() if key != 'trend'}
        expected = store.workspace("demo", "2026-10")
        assert header == {
            "month": "2026-10", "budgetId": "demo", "workspace": "demo", "currency": "USD",
            "uiGeneration": response.headers["X-WHAB-UI-Generation"], "digits": 2, "spent": str(expected["summary"]["spent"]),
            "income": str(expected["summary"]["income"]), "trend": [row["spent"] for row in expected["trend"]],
        }
        assert calls == [("first", "demo", "USD"), ("second", "demo", "USD")]
        for headers in ({}, {"X-WHAB-Page-Fragment": "1"}, {"X-WHAB-Insights-Stream": "1"}):
            ordinary = client.get(route, headers=headers)
            assert ordinary.text == body["html"] and "X-WHAB-Insights-Stream" not in ordinary.headers
        calls.clear()
        for name in ("overview", "categories", "payees", "plugin:disabled"):
            detail = client.get(route, headers=stream, params={"insight_report": name})
            assert detail.status_code == 200 and "X-WHAB-Insights-Stream" not in detail.headers
        assert not calls
        detail = client.get(route, headers=stream, params={"insight_report": "plugin:second"})
        assert "second Fictional" in detail.text and calls == [("second", "demo", "USD")]
        assert client.get(route.replace("2026-10", "bad"), headers=stream).status_code == 404
        other = client.get("/budgets/home/insights/2026-10/jpy", headers=stream)
        header = json.loads(other.text.splitlines()[0])
        assert header["workspace"] == "personal" and header["budgetId"] != "demo"
        assert header["currency"] == "JPY" and header["digits"] == 0 and header["spent"] == "0"


def test_leaving_gallery_after_totals_cancels_history_before_taking_the_ledger_lock(store, monkeypatch):
    service = LedgerService(store)
    calls = []
    monkeypatch.setattr(service, "workspace", lambda *args: calls.append("history"))

    async def exit_early():
        response = gallery_response(service, calls.append, "demo", "demo", "2026-10", "USD", None)
        frames = response.body_iterator
        assert "spent" in json.loads(await anext(frames))
        pending = asyncio.create_task(anext(frames))
        await asyncio.sleep(0)  # Let the server request the next frame.
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        assert pending.cancelled()
        assert not calls
        await frames.aclose()

    asyncio.run(exit_early())


def test_gallery_emits_totals_before_projecting_history_and_recovers_render_errors(store, monkeypatch):
    service = LedgerService(store)
    workspace = service.workspace
    calls = []

    def project(*args):
        calls.append("history")
        return workspace(*args)

    def fail_render(_):
        calls.append("render")
        raise PluginError("private detail", code="ui_render_failed")

    monkeypatch.setattr(service, "workspace", project)
    response = gallery_response(service, fail_render, "demo", "demo", "2026-10", "USD", None)

    async def read():
        frames = response.body_iterator
        assert "spent" in json.loads(await anext(frames))
        assert not calls
        assert "trend" in json.loads(await anext(frames))
        assert calls == ["history"]
        assert json.loads(await anext(frames)) == {"fallback": True}
        assert calls == ["history", "render"]
        assert await anext(frames, None) is None

    asyncio.run(read())
