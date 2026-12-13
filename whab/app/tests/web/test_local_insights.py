"""Authenticated and capability-scoped Insights without an active visual interface."""

import pytest
from fastapi.testclient import TestClient

from whab import hosting
from whab.app import create_app
from whab.config import Settings
from whab.plugins import Capability, Insight, Plugin, PluginContract, PluginRegistry

BASE = "/budgets/default/api/local/v1/insights/"


@pytest.fixture
def insight_host(store, tmp_path, monkeypatch):
    calls = []

    def metric(snapshot):
        calls.append(snapshot.month)
        return (Insight("Count", str(len(snapshot.transactions))),)

    def broken(_):
        raise ValueError("synthetic private detail")

    def visual(identifier, version):
        return Plugin(identifier, "Visual", insights=metric,
                      contract=PluginContract(provides=(Capability("reporting.insights", version, "additive"),)))

    registry = PluginRegistry((Plugin("metric", "Metric", insights=metric), Plugin("broken", "Broken", insights=broken),
                               visual("stack", 3), visual("daily", 4), visual("calendar", 5)))
    settings = Settings(tmp_path, 5173, "sandbox", "", "", "", False, "", "", (), ui="")
    app = create_app(store=store, settings=settings, plugins=registry)
    owner = hosting.HostOwner(settings)
    owner.app = app
    monkeypatch.setattr(hosting, "_OWNER", owner)
    with TestClient(app, base_url="https://localhost:5173") as client:
        assert client.get(BASE + "list").status_code == 401
        client.headers["Authorization"] = "Bearer " + owner.token
        yield client, calls, app.state.ledger_service


def test_local_insight_discovery_and_selected_plugin(insight_host):
    client, calls, service = insight_host
    revision = service.revision
    response = client.get(BASE + "list")
    assert response.headers["cache-control"] == "no-store"
    rows = response.json()["data"]["reports"]
    assert {"metric", "stack", "daily", "calendar", "broken"} == {r["plugin"] for r in rows if "plugin" in r}
    assert calls == []
    assert client.get("/budgets/demo/api/local/v1/insights/list").status_code == 403
    assert client.get(BASE + "overview?workspace=demo").status_code == 400
    assert client.put("/budgets/default/api/local/v1/settings/currency", json={"defaultCurrency": "JPY"}).status_code == 200
    metric = client.get(BASE + "plugin?plugin=metric&month=2024-02").json()
    assert metric["data"] == {
        "report": "plugin", "plugin": "metric", "month": "2024-02", "currency": "JPY", "currencyMinorUnits": 0,
        "insights": [{"title": "Count", "value": "0", "detail": ""}],
    }
    assert metric["revision"] == revision and calls == ["2024-02"]
    error = client.get(BASE + "plugin?plugin=broken")
    assert error.status_code == 400 and "synthetic private" not in error.text


def test_insight_bad_requests_never_run_hooks(insight_host):
    client, calls, _ = insight_host
    for path in ("missing", "overview?month=bad", "payees?account=unexpected", "plugin?plugin=missing",
                 "plugin?plugin=metric&plugin=broken", "plugin?plugin=calendar&day=2024-02-30",
                 "plugin?plugin=calendar&day=2024-03-01&month=2024-04", "plugin?plugin=stack&contributors=no",
                 "plugin?plugin=stack&from=2024-05&to=2024-03", "plugin?plugin=stack&account=missing",
                 "plugin?plugin=stack&group=A&exclude_group=B", "plugin?plugin=stack&category=",
                 "plugin?plugin=daily&compare=range&from=2024-02", "plugin?plugin=daily&compare=selected",
                 "plugin?plugin=daily&compare=months&reference=2023-01,2023-02",
                 "plugin?plugin=daily&compare=month&reference=2024-02&reference=2024-03",
                 "plugin?plugin=daily&compare=previous&to=2024-04", "plugin?plugin=daily&compare=invalid"):
        assert client.get(BASE + path).status_code == 400, path
    assert calls == []


def test_insight_rejects_mixed_revisions(insight_host, monkeypatch):
    client, _, service = insight_host
    workspace = service.workspace

    def changed(*args):
        result = workspace(*args)
        service.invalidate_revision()
        return result

    monkeypatch.setattr(service, "workspace", changed)
    assert client.get(BASE + "categories").status_code == 409
