"""Drive the public CLI, retaining host-owned settings contracts and scoped requests."""

import io
import json
from contextlib import contextmanager

import httpx
import pytest
from whab_plugin_cli import console

from whab.plugins.documentation import plugin_document


@pytest.fixture
def admin(monkeypatch, tmp_path, capsys):
    requests = []
    catalog = {"plugins": [{"id": "ynab", "dependencies": []}]}
    controls = {
        "insights": [],
        "actions": [{"id": "clear", "description": "Clear a fictional cache"}],
        "operations": [],
    }
    for plugin, operation, target in (
        ("subscriptions", "set-mode", "local"),
        ("ai-credentials", "save-key", "local"),
        ("random-forest-categorization", "categorization.status", "categorization"),
    ):
        row = next(op for op in plugin_document(plugin)["operations"] if op["name"] == operation)
        controls["operations"].append({"transport": target, "owner": plugin, "operation": row})
    replies = {
        "/api/local/v1/budgets": {"budgets": [{"id": "one", "name": "Practice"}]},
        "/api/plugins/marketplace": catalog,
        "/api/plugins/marketplace/review": {**catalog, "token": "fictional-review"},
        "/api/plugins/marketplace/install": {"installed": ["ynab"]},
        "/budgets/one/api/plugins/practice/settings/operations": controls,
        "/budgets/one/api/ui/preferences": {"defaultCurrency": "USD", "hiddenAccountIds": []},
    }

    def respond(request):
        requests.append(request)
        result = replies.get(request.url.path, {})
        code = 202 if request.url.path.endswith(("/promote", "/retry", "/transition")) else 200
        if isinstance(result, int):
            return httpx.Response(result, json={"detail": "private server diagnostic"})
        return httpx.Response(code, json=result)

    @contextmanager
    def connection(*args, **kwargs):
        with httpx.Client(
            base_url="https://localhost",
            headers={"Authorization": "fictional-host-credential"},
            transport=httpx.MockTransport(respond),
        ) as client:
            yield client

    monkeypatch.setattr(console, "local_connection", connection)

    def run(*args, ok=True):
        code = console.main(["--environment", "sandbox", "--home", str(tmp_path), *args])
        out = capsys.readouterr()
        assert code == (0 if ok else 1), out.err
        return json.loads(out.out if ok else out.err)

    return run, requests, controls, replies


def test_marketplace_targets_device_and_translates_cli_ids(admin):
    run, requests, _, _ = admin
    assert run("plugin", "catalog")["plugins"][0]["id"] == "ynab-zip-importer"
    result = run("plugin", "review", "ynab-zip-importer")
    assert json.loads(requests[-1].content) == {"pluginId": "ynab"}
    assert run("plugin", "install", "--token", result["token"]) == {
        "installed": ["ynab-zip-importer"]
    }
    assert json.loads(requests[-1].content) == {"token": "fictional-review"}
    assert len(requests) == 3


def test_runtime_settings_schema_actions_and_private_input(admin, monkeypatch, tmp_path):
    run, requests, controls, _ = admin
    settings = ("Practice", "plugin", "settings", "practice")
    execute = ("Practice", "plugin", "run", "practice")
    assert run(*settings)["operations"][0]["id"] == "set-mode"
    assert run(*settings, "clear")["id"] == "clear"
    assert run(*settings, "save-key")["input"]["properties"]["api_key"]["writeOnly"]
    run(*execute, "clear")
    assert requests[-1].url.path.endswith("/plugins/practice/settings/actions/clear")
    assert json.loads(requests[-1].content) == {}
    run(*execute, "clear", "--input", "-", ok=False)
    secret = "fictional-input"
    monkeypatch.setattr(
        "sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"api_key": secret}).encode()))
    )
    assert secret not in str(run(*execute, "save-key", "--input", "-"))
    assert requests[-1].url.path.endswith("/plugin-settings/ai-credentials")
    assert requests[-1].headers["authorization"] == ""
    assert json.loads(requests[-1].content) == {
        "action": "save-key",
        "workspace": "personal",
        "api_key": secret,
    }
    run(*execute, "set-mode", ok=False)
    params = tmp_path / "inputs.json"
    params.write_text('{"month":"2026-11","currency":"EUR","mode":"manual"}')
    run(*execute, "set-mode", "--input", str(params))
    assert json.loads(requests[-1].content)["month"] == "2026-11"
    # The categorizer contract requires its real owner ID.
    controls["operations"][2]["operation"]["input"]["properties"]["pluginId"] = {
        "const": "practice"
    }
    run(*execute, "categorization.status")
    assert json.loads(requests[-1].content) == {
        "workspace": "personal",
        "payload": {"pluginId": "practice", "action": "status"},
    }
    for source in ("not json", "[]", '{"workspace":"demo"}', " " * 33000):
        params.write_text(source)
        before = sum(r.method == "POST" for r in requests)
        assert "JSON object" in run(*execute, "save-key", "--input", str(params), ok=False)["error"]
        assert sum(r.method == "POST" for r in requests) == before
    assert "Unknown settings action" in run(*execute, "invented", ok=False)["error"]
    for target, owner in (("unrecognized", "practice"), ("local", "../other")):
        controls["operations"][1].update(transport=target, owner=owner)
        assert "unsupported" in run(*execute, "save-key", ok=False)["error"]
    assert (
        "installed plugin ID"
        in run("Practice", "plugin", "settings", "../other", ok=False)["error"]
    )


def test_unavailable_plugin_has_actionable_private_error(admin):
    run, _, _, replies = admin
    replies["/budgets/one/api/plugins/practice/settings/operations"] = 404
    assert (
        "Check plugin status"
        in run("Practice", "plugin", "settings", "practice", ok=False)["error"]
    )


@pytest.mark.parametrize(
    "arguments,method,suffix,body",
    [
        (["status"], "GET", "/storage/copies", None),
        (["preview", "sqlite"], "POST", "/copies/preview", {"destination": "sqlite"}),
        (["attach", "preview-id"], "POST", "/copies/transition", {"preview_id": "preview-id"}),
        (["promote", "copy-id"], "POST", "/copies/copy-id/promote", {}),
        (["retry", "copy-id"], "POST", "/copies/copy-id/retry", {}),
        (["disable", "copy-id"], "POST", "/copies/copy-id/disable", {}),
    ],
)
def test_storage_commands_preserve_host_workflow(admin, arguments, method, suffix, body):
    run, requests, _, _ = admin
    run("Practice", "plugin", "storage", *arguments)
    assert requests[-1].method == method and requests[-1].url.path.endswith(suffix)
    assert (json.loads(requests[-1].content) if requests[-1].content else None) == body


def test_budget_preferences_and_copies(admin, tmp_path):
    run, requests, _, _ = admin
    settings = ("Practice", "settings")
    assert run(*settings, "list")["theme"] == "browser"
    assert run(*settings, "sidebar") == {"hiddenAccountIds": []}
    for choice in ("--hide", "--show"):
        run(*settings, "sidebar", "account", choice)
        assert json.loads(requests[-1].content)["visible"] == (choice == "--show")
    for flags in (["--show"], ["account"]):
        run(*settings, "sidebar", *flags, ok=False)
    run(*settings, "theme")
    assert str(requests[-1].url).endswith("/theme?workspace=personal")
    run(*settings, "theme", "light")
    assert json.loads(requests[-1].content) == {"workspace": "personal", "theme": "light"}
    run(*settings, "copies")
    assert requests[-1].url.path == "/budgets/one/api/budget"
    run(*settings, "save-copies")
    assert requests[-1].url.path.endswith("/budget/save")
    run(*settings, "add-copy", "Archive", "relative.whab", ok=False)
    run(*settings, "add-copy", "Archive", str(tmp_path / "archive.whab"))
    assert json.loads(requests[-1].content) == {
        "name": "Archive",
        "path": str(tmp_path / "archive.whab"),
    }


@pytest.mark.parametrize("flag", ["--profile", "--provider-profile"])
def test_bank_provider_profile_is_separate_from_cli_connection_profile(admin, flag, tmp_path):
    run, requests, _, _ = admin
    credentials = tmp_path / "provider.json"
    credentials.write_text('{"PLAID_SECRET":"fictional-input"}')
    profile = tmp_path / "connection.json"
    profile.write_text(json.dumps({"home": str(tmp_path), "environment": "sandbox"}))
    run(
        "--profile",
        str(profile),
        "Practice",
        "bank",
        "profile-save",
        "plaid",
        flag,
        "Practice provider",
        "--credentials-file",
        str(credentials),
    )
    assert json.loads(requests[-1].content)["profileId"] == "Practice provider"


def test_literal_profile_save_as_nonbank_argument_preserves_global_options(admin):
    run, _, _, _ = admin
    assert (
        "installed plugin ID"
        in run("Practice", "plugin", "settings", "../profile", "profile-save", ok=False)["error"]
    )
