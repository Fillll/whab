"""The local settings route, with real budgets, exports and reports."""

import io
import json
import zipfile
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import QueryParams
from whab_plugin_cash_flow import plugin as cash_flow
from whab_plugin_home_value.plugin import plugin
from whab_plugin_home_value.routes import SettingsRequest, router
from whab_plugin_monthly_spending import plugin as monthly_spending
from whab_plugin_spending_pace import plugin as spending_pace
from whab_plugin_sqlite.plugin import plugin as sqlite
from whab_plugin_transaction_calendar import plugin as transaction_calendar
from whab_plugin_web.plugin import plugin as web

from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.config import Settings
from whab.plugins import InterfaceContext, PluginRegistry, StoreError
from whab.web.local_insights import read_insights

PATH = "/api/plugin-settings/home-value"
ADDRESS = "12 Example St, Springfield, IL 62701"
KEY = "fictional-rentcast-key"
REPORTS = (cash_flow, monthly_spending, spending_pace, transaction_calendar)


@pytest.fixture
def prices(monkeypatch):
    """Dollar estimates RentCast will return; an empty list means no request is allowed."""
    replies, original = [], httpx.Client

    def client(**options):
        return original(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"price": replies.pop(0)})))

    monkeypatch.setattr("whab_plugin_home_value.rentcast.httpx.Client", client)
    return replies


@pytest.fixture
def open_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME_VALUE_DIR", str(tmp_path / "private"))

    def start(name="Practice"):
        session = BudgetSession.create(tmp_path, "sandbox", name, plugins=("web", "home-value"))
        settings = Settings(tmp_path, 5173, "sandbox", "", "", "", False, "", "", ())
        app = create_app(settings=settings, budget_session=session, plugins=PluginRegistry((web, sqlite, plugin, *REPORTS)))
        client = TestClient(app, base_url="https://127.0.0.1:5173")

        def send(action, *, status=200, **values):
            reply = client.post(PATH, json={"workspace": "personal", "action": action, **values})
            assert reply.status_code == status, reply.text
            return reply.json()

        return client, send, session, app

    return start


def set_up(send, prices, dollars=400000):
    prices.append(dollars)
    send("configure", accountName="Example house", address=ADDRESS, apiKey=KEY)
    return send("confirm", value=send("update")["pending"]["value"])


def test_setup_update_and_confirm(open_budget, prices):
    client, send, _, app = open_budget()
    with client:
        assert send("status")["enabled"] is False
        assert set_up(send, prices)["value"] == 40000000
        prices.append(410000)
        assert send("update")["changed"]
        prices.append(900000)
        assert send("update")["pending"]["value"] == 90000000
        assert send("confirm", value=60000000)["pending"]["value"] == 90000000
        assert send("discard")["pending"] is None
        assert send("refresh-due")["changed"] is False
        assert send("enter-value", value=42000000)["value"] == 42000000
        account, = app.state.ledger_service.query("accounts", "personal")["data"]
        assert account["balance"] == 42000000
        assert send("turn-off")["hasKey"] is False


def test_the_key_is_never_returned_or_shown(open_budget, prices):
    client, send, _, _ = open_budget()
    with client:
        replies = [set_up(send, prices), send("status"), send("turn-off")]
        refused = client.post(PATH, json={"workspace": "personal", "action": "configure", "apiKey": KEY, "other": 1})
    assert KEY not in json.dumps(replies)
    assert refused.status_code == 400 and KEY not in refused.text
    body = SettingsRequest(workspace="personal", action="configure", apiKey=KEY, address=ADDRESS)
    assert KEY not in repr(body) and ADDRESS not in repr(body)


@pytest.mark.parametrize("body", [
    {"action": "delete"}, {"action": "status", "extra": 1}, {"action": "enter-value", "value": "42"},
    {"action": "status", "workspace": "other"},
])
def test_unknown_requests_are_refused(open_budget, body):
    client, _, _, _ = open_budget()
    with client:
        assert client.post(PATH, json={"workspace": "personal", **body}).status_code == 400


def test_errors_are_plain(open_budget, prices):
    client, send, _, _ = open_budget()
    with client:
        assert "Add your RentCast key and address" in json.dumps(send("update", status=400))
        assert "Enter a value above zero." in json.dumps(send("enter-value", status=400))


def test_demo_never_looks_anything_up(open_budget, prices, tmp_path):
    client, send, _, _ = open_budget()
    with client:
        set_up(send, prices)
        prices.append(410000)
        shown = send("status", workspace="demo")
        assert shown["enabled"] is False and shown["address"] == "" and shown["accounts"] == []
        for action in ("configure", "update", "refresh-due", "confirm", "discard", "enter-value", "turn-off"):
            assert "sample budget" in json.dumps(send(action, workspace="demo", status=400))
    assert prices == [410000]


def test_two_budgets_keep_separate_details(open_budget, prices, tmp_path):
    first, send_first, one, _ = open_budget("First")
    second, send_second, two, _ = open_budget("Second")
    with first, second:
        set_up(send_first, prices)
        assert send_second("status")["hasKey"] is False and send_second("status")["address"] == ""
    assert {path.name for path in (tmp_path / "private").iterdir()} == {f"{one.id}.json"}
    assert one.id != two.id


def test_exports_hold_no_private_details(open_budget, prices):
    client, send, session, _ = open_budget()
    with client:
        set_up(send, prices)
        raw = session.bundle()
    archive = zipfile.ZipFile(io.BytesIO(raw))
    contents = [raw, *(archive.read(name) for name in archive.namelist())]
    assert any(b"lookedUpOn" in part for part in contents)
    assert not any(private in part for part in contents for private in (b"12 Example St", KEY.encode()))


def test_default_reports_are_unchanged_by_a_value_entry(open_budget, prices):
    client, send, _, app = open_budget()
    month = date.today().isoformat()[:7]

    def reports():
        service, registry = app.state.ledger_service, app.state.plugins
        queries = [("overview", {}), ("payees", {}), ("categories", {}), *(("plugin", {"plugin": row.id}) for row in REPORTS)]
        found = [read_insights(service, registry, {}, name, QueryParams({"month": month, "currency": "USD", **extra}))["data"]
                 for name, extra in queries]
        return json.dumps(found, sort_keys=True, default=str)

    with client:
        set_up(send, prices)
        before = reports()
        prices.append(410000)
        assert send("update")["changed"]
        assert reports() == before


def test_a_remote_budget_explains_where_to_turn_it_on():
    app = FastAPI()
    app.include_router(router(InterfaceContext(service=None, config={}, environment="sandbox", budget_id="remote")))
    with pytest.raises(StoreError, match="^Home value needs a local budget. Turn it on where the budget is kept.$"):
        TestClient(app).post(PATH, json={"workspace": "personal", "action": "status"})
