"""An agent and Web share the active budget's real configuration and credential status."""

import io
import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from whab_plugin_cli import console

from whab import hosting
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.config import Settings


@pytest.fixture
def active_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    active = ("ai-credentials", "subscriptions", "subscriptions-ai", "bank-logos")
    session = BudgetSession.create(tmp_path, "sandbox", "Practice", plugins=active)
    settings = Settings(tmp_path, 5173, "sandbox", "", "", "", False, "", "", (), ui="")
    app = create_app(settings=settings, budget_session=session)
    owner = hosting.HostOwner(settings)
    owner.app = app
    monkeypatch.setattr(hosting, "_OWNER", owner)

    with TestClient(
        app, base_url="https://localhost:5173", headers={"Authorization": "Bearer " + owner.token}
    ) as client:

        @contextmanager
        def connection(*args, **kwargs):
            yield client

        monkeypatch.setattr(console, "local_connection", connection)

        def cli(*args, ok=True):
            code = console.main(
                ["--home", str(tmp_path), "--environment", "sandbox", "Practice", *args]
            )
            captured = capsys.readouterr()
            assert code == (0 if ok else 1), captured.err
            return json.loads(captured.out if ok else captured.err)

        def read(report, *args):
            return cli("insights", report, *args)["data"]

        yield cli, read, client, session


def test_cli_reads_active_contracts_and_updates_plugin_using_same_transport_as_web(active_cli, monkeypatch):
    cli, read, client, session = active_cli
    month = ("--month", "2024-02")
    assert "subscriptions" in {row["report"] for row in read("list")["reports"]}
    report = read("subscriptions", *month, "--account", "Travel wallet", "--cadence", "annual",
                  "--payee", "Train", "--payee", "Other")
    assert report["estimatedMonthly"] == 0 and len(report["months"]) == 12
    assert read("subscriptions", "--currency", "JPY")["currencyMinorUnits"] == 0

    actions = cli("plugin", "settings", "ai-credentials")
    assert "save-key" in {r["id"] for r in actions["operations"]}
    assert cli("plugin", "settings", "ai-credentials", "save-key")["input"]["properties"][
        "api_key"
    ]["writeOnly"]
    assert "configure" in {
        r["id"] for r in cli("plugin", "settings", "subscriptions-ai")["operations"]
    }
    assert cli("plugin", "settings", "bank-logos", "flush-cache")["label"]
    assert cli("plugin", "run", "bank-logos", "flush-cache")["message"]
    monkeypatch.setattr(
        "sys.stdin",
        io.TextIOWrapper(io.BytesIO(b'{"provider":"openai","api_key":"fictional-test-value"}')),
    )
    assert cli("plugin", "run", "ai-credentials", "save-key", "--input", "-") == {"ok": True}
    result = cli("plugin", "run", "ai-credentials", "status")
    assert "fictional-test-value" not in str(result)
    assert next(row["connected"] for row in result["providers"] if row["id"] == "openai")
    result = client.post(
        "/api/plugin-settings/ai-credentials", json={"workspace": "demo", "action": "status"}
    ).json()
    assert not any(row["connected"] for row in result["providers"])
    assert (
        cli("settings", "theme", "dark")
        == client.get("/api/ui/preferences/theme?workspace=personal").json()
    )
    assert cli("settings", "list")["theme"] == "dark"
    assert cli("settings", "sidebar", "fictional-account", "--hide")["hiddenAccountIds"] == [
        "fictional-account"
    ]
    assert "web" not in session.selection


def test_subscription_review_via_insights(active_cli):
    cli, read, _, _ = active_cli
    cli("account", "create", "Travel wallet", "--type", "depository", "--on-budget", "--currency", "USD")
    cli("trnx", "create", "--date", "2024-02-02", "--account", "Travel wallet", "--currency", "USD",
        "--payee", "Train", "--amount", "12.34")
    month = ("--month", "2024-02")
    summary = cli("insights", "summary", *month)
    base = ("insights", "subscriptions")
    reviewed = cli(*base, "payments", *month, "--payee", "Train", "--status", "unclassified")
    assert len(reviewed["data"]["payments"]) == 1
    row = reviewed["data"]["payments"][0]
    assert row["amount"] == 1234 and not read("subscriptions", "plans", *month)["plans"]
    assert not read("subscriptions", "payments", *month, "--currency", "JPY")["payments"]
    assert "config" not in reviewed["data"] and "transactions" not in reviewed["data"]
    intent = (*base, "set-label", "--transaction-id", row["id"], "--fingerprint", row["fingerprint"])
    decision = (*intent, "--cadence", "monthly", "--revision", reviewed["revision"], "--request-id", "classify-one")
    result = cli(*decision)
    assert result["data"]["saved"] and cli(*decision) == result
    assert cli(*decision[:-1], "stale-classification", ok=False)["error"]
    assert cli(*base, "--payee", "Train", *decision[2:], ok=False)["error"]
    assert cli("trnx", "list", "--tag", "Subscription")["data"][0]["id"] == row["id"]
    assert cli(*base, *month, "--tag", "Subscription")["data"]["actualMonth"] == 1234
    assert cli(*base, *month, "--exclude-tag", "Subscription")["data"]["actualMonth"] == 0
    plans = read("subscriptions", "plans", *month, "--cadence", "monthly", "--account", "Travel wallet")
    assert len(plans["plans"]) == 1 and plans["plans"][0]["monthly"] == 1234
    assert "charges" not in plans["plans"][0]
    assert read("subscriptions", *month)["estimatedMonthly"] == 1234
    assert cli(*intent, "--not-subscription", "--revision", result["revision"],
               "--request-id", "correct-one")["data"]["saved"]
    assert read("subscriptions", *month)["estimatedMonthly"] == 0
    assert cli("insights", "summary", *month)["data"] == summary["data"]
    assert not cli("trnx", "list", "--tag", "Subscription")["data"]
    cli("tags", "assign", row["id"], "--tag", "Subscription", "--agent", "Codex", "--cadence", "monthly")
    assert read("subscriptions", *month)["estimatedMonthly"] == 1234
    cli("tags", "remove", row["id"], "--tag", "Subscription")
    assert read("subscriptions", *month)["actualMonth"] == 0
    assert cli("tags", "history", row["id"])["data"][1]["actor"]["name"] == "Codex"
