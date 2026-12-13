"""An agent and Web share the active budget's real configuration and credential status."""

import io
import json
from contextlib import contextmanager

from fastapi.testclient import TestClient
from whab_plugin_cli import console

from whab import hosting
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.config import Settings


def test_cli_reads_active_contracts_and_updates_plugin_using_same_transport_as_web(
    tmp_path, monkeypatch, capsys
):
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

        def cli(*args):
            code = console.main(
                ["--home", str(tmp_path), "--environment", "sandbox", "Practice", *args]
            )
            captured = capsys.readouterr()
            assert code == 0, captured.err
            return json.loads(captured.out)

        def read(report, *args):
            return cli("insights", report, *args)["data"]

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
