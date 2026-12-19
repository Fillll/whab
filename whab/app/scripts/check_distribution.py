"""Build and exercise installed wheels outside the checkout, using fictional data only.

Run with the development environment's Python. Temporary virtual environments
install the wheels and dependencies without access to the source checkout.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SMOKE = """
from pathlib import Path
import importlib.metadata as metadata
import importlib
import base64
import hashlib
import json
import sys
import time
from dataclasses import asdict, replace
from unittest.mock import patch
expected = json.loads(sys.argv[2])
import whab
from whab.app import create_app
from whab.config import Settings
from whab.plugins import LogoImage, contract_for, load_descriptors, load_plugins
from whab.plugins.catalog import catalog_snapshot
from whab.plugins.documentation import installed_catalog
from whab_plugin_plaid.logos import logo_key
from fastapi.testclient import TestClient

target = Path(sys.argv[1]).resolve()
with patch.object(metadata.EntryPoint, "load", side_effect=AssertionError("Documentation must not load hooks")):
    operation_catalog = installed_catalog()
assert len([row for row in operation_catalog["core"]["operations"] if row["kind"] in {"query", "command"}]) == 55
assert {"change_transactions", "preview_transaction_changes", "transaction_change_policy",
        "transfer_policy", "preview_transfer_matches", "match_transfers",
        "transfer_audit", "preview_transfer_repair", "repair_transfers",
        "preview_void_transactions", "void_transactions", "preview_unvoid_transactions",
        "unvoid_transactions", "transaction_void_policy"} <= {
    row["name"] for row in operation_catalog["core"]["operations"] if row["kind"] in {"query", "command"}
}
assert {row["name"] for row in operation_catalog["core"]["operations"] if row["kind"] == "local"} == {
    "bank.connections", "bank.preview", "bank.configure", "bank.sync", "bank.schedule", "bank.background", "bank.investments",
}
assert {row["id"] for row in operation_catalog["plugins"]} == set(expected) - {"whab"}
assert all(row["documented"] and row["enabled"] is None for row in operation_catalog["plugins"])
from whab_plugin_cli.client import main as cli_main
from contextlib import redirect_stdout
from io import StringIO
with redirect_stdout(StringIO()) as output:
    assert cli_main(["describe", "--json"]) == 0
assert json.loads(output.getvalue())["core"] == operation_catalog["core"]
for args in (["--help"], ["command", "edit_transaction", "--help"],
             ["feature-command", "subscriptions", "set_label", "--help"]):
    with redirect_stdout(StringIO()) as output:
        try:
            cli_main(args)
        except SystemExit as exit:
            assert exit.code == 0
    assert "Examples:" in output.getvalue() or "Installed plugin documentation" in output.getvalue()
from whab_plugin_cli.console import main as console_main
for args in (["--help"], ["budget", "--help"], ["budget", "create", "--help"],
             ["plugin", "--help"], ["fictional", "plugin", "--help"],
             ["fictional", "insights", "summary", "--help"],
             ["fictional", "trnx", "non-reviewed", "--help"],
             ["fictional", "trnx", "uncategorized", "--help"],
             ["fictional", "trnx", "list", "--help"],
             ["fictional", "trnx", "history", "--help"],
             ["fictional", "history", "sessions", "--help"],
             ["fictional", "history", "session", "--help"],
             ["fictional", "trnx", "edit", "--help"],
             ["fictional", "trnx", "create", "--help"],
             ["fictional", "trnx", "edit-many", "--help"],
             ["fictional", "trnx", "match-transfers", "--help"],
             ["fictional", "trnx", "transfer-audit", "--help"],
             ["fictional", "trnx", "repair-transfers", "--help"],
             ["fictional", "trnx", "void", "--help"],
             ["fictional", "trnx", "unvoid", "--help"],
             ["fictional", "category", "--help"],
             ["fictional", "category", "list", "--help"],
             ["fictional", "category", "group", "--help"],
             ["fictional", "category", "group", "create", "--help"],
             ["fictional", "category", "create", "--help"],
             ["fictional", "category", "move", "--help"],
             ["fictional", "category", "rename", "--help"],
             ["fictional", "category", "classify", "--help"],
             ["fictional", "trnx", "note", "--help"],
             ["fictional", "trnx", "review", "--help"],
             ["fictional", "trnx", "review-audit", "--help"],
             ["fictional", "category", "show", "--help"],
             ["fictional", "category", "delete", "--help"],
             ["fictional", "category", "group", "delete", "--help"]):
    with redirect_stdout(StringIO()) as output:
        try:
            console_main(args)
        except SystemExit as exit:
            assert exit.code == 0
    assert "usage:" in output.getvalue()
    if args[1:3] == ["trnx", "list"]:
        assert "complete=true" in output.getvalue() and "16 MiB" in output.getvalue()
    if args[1:3] in (["trnx", "void"], ["trnx", "unvoid"]):
        for text in ("balanceChanges", "ONE native atomic commit", "--revision",
                     "--fingerprint", "--request-id", "tombstones", "Help is offline"):
            assert text in output.getvalue(), (args, text)
assert any(entry.name == "whab" for entry in metadata.distribution("whab_plugin_cli").entry_points)
assert Path(whab.__file__).resolve().is_relative_to(target)
assert metadata.version("whab") == whab.__version__ == expected["whab"]["version"]
for stylesheet in ("investments.css", "settings.css"):
    assert metadata.distribution("whab_plugin_plaid").locate_file(f"whab_plugin_plaid/static/{stylesheet}").is_file()
assert metadata.distribution("whab_plugin_web").locate_file("whab_plugin_web/static/budget-history.js").is_file()
assert metadata.distribution("whab_plugin_web").locate_file("whab_plugin_web/static/audit.js").is_file()
assert metadata.distribution("whab_plugin_web").locate_file("whab_plugin_web/templates/audit.html").is_file()
assert not metadata.distribution("whab").entry_points
with patch.object(metadata, "entry_points", side_effect=AssertionError("Catalog must not discover code")):
    catalog = catalog_snapshot()
assert catalog["host_version"] == whab.__version__
assert {row["id"] for row in catalog["plugins"]} == set(expected) - {"whab"}
for row in catalog["plugins"]:
    assert row["version"] == expected[row["id"]]["version"]
    assert row["distribution"] == expected[row["id"]]["distribution"]
catalog["plugins"].clear()
assert catalog_snapshot()["plugins"]
assert {entry.name for entry in metadata.entry_points(group="whab.plugins")} == set(expected) - {"whab"}
for identifier, record in expected.items():
    assert metadata.version(record["distribution"]) == record["version"], identifier
    if identifier == "whab":
        continue
    entries = tuple(entry for entry in metadata.entry_points(group="whab.plugins") if entry.name == identifier)
    assert len(entries) == 1, identifier
    assert entries[0].dist.metadata["Name"] == record["distribution"], identifier
    module = importlib.import_module(record["module"])
    assert Path(module.__file__).resolve().is_relative_to(target), identifier
for row in catalog_snapshot()["plugins"]:
    descriptor = load_descriptors((row["id"],))[0]
    try:
        contract = contract_for(descriptor)
        assert row["display_name"] == descriptor.display_name
        assert row["api_version"] == descriptor.api_version
        assert row["capabilities"] == sorted((asdict(value) for value in contract.provides), key=lambda value: value["name"])
        assert row["requires"] == [
            {key: value for key, value in asdict(requirement).items() if value is not None}
            for requirement in contract.requires
        ]
        assert row["conflicts"] == list(contract.conflicts)
        assert row["lifecycle"] == contract.lifecycle and row["authority"] == contract.authority
        assert row["state_version"] == contract.state_version
        assert row["state_upgrades"] == [list(edge) for edge in contract.state_upgrades]
        assert row["legacy"] == (descriptor.contract is None)
    finally:
        # Discovery checks own their children; do not retain every worker until exit.
        descriptor._process.close()
# Shared credential dependencies compose with both independent consumers.
ai_registry = load_plugins(("ai-credentials", "llm-categorization", "subscriptions"))
assert {p.id for p in ai_registry.describe()} == {"ai-credentials", "llm-categorization", "subscriptions"}
assert {"server", "client"} <= {entry.name for entry in metadata.entry_points(group="whab.plugins")}
assert load_plugins(("server",)).interface_plugins()[0].id == "server"
assert load_plugins(("client",)).storage_plugin("client").id == "client"
for name in (record["distribution"] for record in expected.values()):
    distribution = metadata.distribution(name)
    assert distribution.metadata["License-Expression"] == "MIT", name
    assert distribution.metadata.get_all("License-File") == ["LICENSE"], name
    license_text = distribution.read_text("licenses/LICENSE")
    assert license_text and license_text.startswith("MIT License"), name
    assert "Permission is hereby granted, free of charge" in license_text, name
settings = Settings.load()
assert settings.home == Path.cwd()
assert settings.storage == "sqlite" and settings.ui == "web"
assert settings.plugins == ("plaid", "example", "bank-logos", "ynab")
registry = load_plugins(settings.enabled_plugins())
assert [p.id for p in registry.describe()] == ["bank-logos", "example", "plaid", "sqlite", "web", "ynab"]
assert {p.id: (p.lifecycle, p.legacy) for p in registry.describe()} == {
    "bank-logos": ("live", False), "example": ("live", False), "plaid": ("live", False),
    "sqlite": ("live", False), "web": ("live", False), "ynab": ("live", False),
}
assert registry.ui_plugin("web").ui.view_protocol == 1
assert next(p for p in registry.describe() if p.id == "example").lifecycle == "live"
assert not next(p for p in registry.describe() if p.id == "example").legacy
remote = load_plugins(("client",)).describe()[0]
assert remote.authority == "remote" and not remote.legacy
assert remote.lifecycle == "live"
assert {row.name for row in remote.capabilities} == {"ledger.read", "ledger.mutate"}
assert registry.bank_logo("Chase") == ("bank-logos", "chase")
assert registry.bank_logo("Demo Bank") is None
assert logo_key("https://plaid-merchant-logos.plaid.com/walmart_1100.png") == "merchant-walmart_1100"
assert next(p for p in registry.describe() if p.id == "plaid").has_merchant_logos
app = create_app(settings=settings, plugins=registry)
assert app.version == whab.__version__
with TestClient(app, base_url="https://127.0.0.1:5173") as client:
    for page in ("budget", "transactions", "insights", "accounts"):
        response = client.get(f"/budgets/demo/{page}/current-month/usd")
        assert response.status_code == 200, page
        assert f"We Have A Budget · {whab.__version__}" in response.text
        generation = response.headers.get("X-WHAB-UI-Generation", "")
        assert len(generation) == 64 and all(value in "0123456789abcdef" for value in generation)
        resource = f"/budgets/demo/ui/{generation}/static/app.js"
        assert resource in response.text
        asset = client.get(resource)
        assert asset.status_code == 200 and asset.headers["cache-control"].endswith("immutable")
    for asset in ("styles.css", "theme.js", "app.js", "budget-edits.js", "client.js", "favicon.svg", "logo.svg"):
        assert client.get("/budgets/demo/static/" + asset).status_code == 200, asset
    assert client.get("/budgets/home/plugins/plaid/static/connect.js").status_code == 200
    assert client.get("/budgets/home/plugins/plaid/static/oauth.js").status_code == 200
    assert client.get("/budgets/home/imports/ynab/static/import.js").status_code == 200
    personal = client.get("/budgets/home/accounts/current-month/usd")
    assert personal.status_code == 200 and 'data-file-import="ynab"' in personal.text
    tracking = client.post('/api/accounts', json={
        'workspace': 'personal', 'name': 'Fictional brokerage', 'type': 'investment',
        'subtype': 'brokerage', 'balance': 12300,
    })
    assert tracking.status_code == 200
    tracking_id = tracking.json()['accountId']
    view = client.get('/api/workspace?workspace=personal').json()
    assert view['summary']['readyToAssign'] == 0
    assert view['accountSummary']['netWorth'] == 12300
    assert client.patch('/api/accounts/' + tracking_id, json={
        'workspace': 'personal', 'type': 'retirement', 'subtype': '401k', 'onBudget': False,
    }).status_code == 200
    assert '401(k)' in client.get('/budgets/home/accounts/current-month/usd').text
    assert any(p["id"] == "ynab" and p["has_file_import"] for p in client.get("/api/plugins").json()["plugins"])
    assert client.get("/api/plugins/bank-logos/bank-logos/unknown").status_code == 404
    assert client.get("/api/plugins/plaid/merchant-logos/unknown").status_code == 404
    assert any(p["id"] == "bank-logos" and p["has_bank_logos"] for p in client.get("/api/plugins").json()["plugins"])
    management = client.get("/api/plugins/management").json()
    for row in management["plugins"]:
        if row["id"] in expected:
            assert row["version"] == expected[row["id"]]["version"], row["id"]
            assert row["distribution"] == expected[row["id"]]["distribution"], row["id"]
    logos = next(row for row in management["plugins"] if row["id"] == "bank-logos")
    assert logos["category"] == "interface"
    logo_settings = client.get("/api/plugins/bank-logos/settings")
    assert logo_settings.status_code == 200 and logo_settings.json()["insights"]
    assert any(row["title"] == "Cache duration" and row["value"] == "Indefinite" for row in logo_settings.json()["insights"])
    assert [(row["id"], row["label"]) for row in logo_settings.json()["actions"]] == [("flush-cache", "Flush cache")]
    assert client.patch('/api/accounts/' + tracking_id, json={
        'workspace': 'personal', 'bankWebsite': 'https://bank.example.org',
    }).status_code == 200
    saved_accounts = client.get('/api/workspace?workspace=personal').json()['accounts']
    image = LogoImage(bytes.fromhex('89504e470d0a1a0a') + b'fictional', 'image/png')
    cache = settings.home / 'cache' / 'plugins' / 'bank-logos'
    # A saved fictional public image crosses the real process boundary. A
    # parent monkeypatch cannot change an independently running plugin.
    def save_logo():
        cache.mkdir(parents=True, exist_ok=True)
        key = 'domain-' + hashlib.sha256(b'bank.example.org').hexdigest()[:32]
        (cache / (key + '.json')).write_text(json.dumps({
            'saved_at': time.time(), 'media_type': image.media_type,
            'data': base64.b64encode(image.data).decode('ascii'),
        }))
    save_logo()
    preview = client.post('/api/plugins/bank-logo-preview', json={'website': 'bank.example.org'}).json()
    assert preview['available'] and preview['website'] == 'https://bank.example.org'
    logo_url = preview['logoUrl']
    assert client.get(logo_url).content == image.data
    assert tuple(cache.glob('domain-*.json'))
    flushed = client.post('/api/plugins/bank-logos/settings/actions/flush-cache', json={})
    assert flushed.status_code == 200
    assert any(row['title'] == 'Cached logos' and row['value'] == '0' for row in flushed.json()['settings']['insights'])
    assert not tuple(cache.glob('domain-*.json'))
    assert client.get('/api/workspace?workspace=personal').json()['accounts'] == saved_accounts
    # The public hostname survives flushing. Refill its fictional disk cache
    # and verify the unchanged URL can load it across the process boundary.
    save_logo()
    assert client.get(logo_url).content == image.data
    assert client.get(logo_url).content == image.data
    assert tuple(cache.glob('domain-*.json'))
    assert client.get("/api/plugins/web/settings").json() == {"insights": [], "actions": []}
    assert client.post("/api/plaid/link-token", json={}).status_code == 400
    export = client.get("/api/plugins/example/export?workspace=demo")
    assert export.status_code == 200
    assert "text/csv" in export.headers["content-type"]
    created = client.post("/api/budget/new", json={"name": "Installed wheel budget"})
    assert created.status_code == 200
    assert client.get("/api/budget").json()["name"] == "Installed wheel budget"
    assert client.get(created.json()["url"]).status_code == 200
    from whab.budgets.container import decode_container
    container = decode_container(client.get("/api/budget/export").content)
    assert container.manifest["name"] == "Installed wheel budget"
    assert container.legacy_ledger is None
    from whab_plugin_sqlite.portable import read_files
    saved = read_files({"budget.sqlite": container.files["plugins/sqlite/budget.sqlite"]})
    assert saved["formatVersion"] == 1 and saved["transactions"] == []
    assert client.post("/api/budgets/default/activate", json={}).status_code == 200
assert (settings.home / "data" / "whab-sandbox.sqlite").is_file()
json_settings = replace(settings, home=settings.home / "json-reference", storage="json", plugins=())
with TestClient(create_app(settings=json_settings), base_url="https://127.0.0.1:5173") as client:
    created = client.post("/api/accounts", json={
        "workspace": "personal", "name": "Fictional JSON checking", "type": "depository", "balance": 12345,
    })
    assert created.status_code == 200
    account_id = created.json()["accountId"]
    transaction = client.post("/api/transactions", json={
        "workspace": "personal", "accountId": account_id, "date": "2026-10-01",
        "merchant": "Fictional JSON purchase", "amount": 125, "categoryId": None,
    })
    assert transaction.status_code == 200
    assert client.get("/api/workspace?workspace=personal").json()["accounts"][0]["balance"] == 12220
    history = client.get('/api/history?workspace=personal').json()['data']
    assert history['total'] == 2
    original = history['entries'][0]['id']
    for action in ('undo', 'redo'):
        preview = client.post('/api/history/preview', json={'workspace':'personal','action':action,'target':original}).json()
        applied = client.post('/api/history/apply', json={'workspace':'personal','action':action,'target':original,'fingerprint':preview['data']['fingerprint'],'revision':preview['revision'],'requestId':'installed-history-' + action})
        assert applied.status_code == 200
        assert client.get('/api/workspace?workspace=personal').json()['accounts'][0]['balance'] == (12345 if action == 'undo' else 12220)
    assert client.get('/api/history?workspace=personal').json()['data']['total'] == 4
    response = client.post('/api/history/search', json={'workspace':'personal', 'filters':{'field':'payee'}})
    assert response.status_code == 200
    assert [item['action'] for item in response.json()['data']['events']] == ['redo','undo','change']
    exported = decode_container(client.get("/api/budget/export").content)
    assert exported.manifest["storage"] == "json" and "plugins/json/budget.json" in exported.files
    demo = decode_container(client.get("/api/budget/export?workspace=demo").content)
    assert demo.manifest["storage"] == "json" and "plugins/json/budget.json" in demo.files
with TestClient(create_app(settings=json_settings), base_url="https://127.0.0.1:5173") as client:
    account = client.get("/api/workspace?workspace=personal").json()["accounts"][0]
    assert account["id"] == account_id and account["balance"] == 12220
assert (json_settings.home / "data" / "whab-sandbox.json").is_file()
assert not tuple(json_settings.home.rglob("*.sqlite"))
property_settings = replace(json_settings, home=settings.home / "fictional-properties", plugins=("property",))
with TestClient(create_app(settings=property_settings), base_url="https://127.0.0.1:5173") as client:
    service = client.app.state.ledger_service
    assert "property" in service.query("features", "personal")["data"]
    created = client.post("/budgets/home/api/property", json={
        "workspace": "personal", "action": "create", "revision": service.revision,
        "parameters": {"budgetId": "default", "requestId": "wheel-maple", "currency": "USD",
                       "name": "Practice Maple", "newAccount": "Maple register", "openingBalance": 25000000},
    })
    assert created.status_code == 200, created.status_code
    page = client.get("/budgets/home/accounts?properties=list")
    assert page.status_code == 200 and "data-property-card" in page.text and "Practice Maple" in page.text
    selected = created.json()["data"]["property"]["propertyId"]
    activity = client.get("/budgets/home/accounts", params={"properties":selected, "property_action":"activity"})
    assert activity.status_code == 200 and "Link payment" in activity.text and "Attach PDF" in activity.text
    annual = client.get("/budgets/home/accounts", params={"properties":selected, "property_action":"report", "property_year":2025})
    assert annual.status_code == 200 and "Sale scenario" in annual.text and "Rental result" in annual.text
    packet = client.get("/budgets/home/api/property/export", params={"year":2025, "portfolio":"true"})
    assert packet.status_code == 200 and packet.json()["data"]["properties"][0]["propertyId"] == selected
chart_settings = replace(json_settings, home=settings.home / "monthly-insight", plugins=("monthly-spending", "cash-flow"))
with TestClient(create_app(settings=chart_settings), base_url="https://127.0.0.1:5173") as client:
    account = client.post("/api/accounts", json={
        "workspace": "personal", "name": "Fictional checking", "type": "depository", "balance": 25000,
    })
    assert account.status_code == 200
    transaction = client.post("/api/transactions", json={
        "workspace": "personal", "accountId": account.json()["accountId"], "date": "2026-02-10",
        "merchant": "Fictional chart purchase", "amount": 12300, "categoryId": None,
    })
    assert transaction.status_code == 200
    second = client.post("/api/accounts", json={
        "workspace": "personal", "name": "Fictional savings", "type": "depository", "balance": 20000,
    })
    assert second.status_code == 200
    purchase = client.post("/api/transactions", json={
        "workspace": "personal", "accountId": second.json()["accountId"], "date": "2026-02-11",
        "merchant": "Fictional grocery shop", "amount": 7000, "categoryId": "groceries",
    })
    assert purchase.status_code == 200
    outside = client.post("/api/accounts", json={
        "workspace": "personal", "name": "Fictional card", "type": "depository", "balance": 20000,
    })
    assert outside.status_code == 200
    for account_id, category, amount in (
        (second.json()["accountId"], "utilities", 5500),
        (outside.json()["accountId"], "groceries", 6800),
    ):
        excluded = client.post("/api/transactions", json={
            "workspace": "personal", "accountId": account_id, "date": "2026-02-12",
            "merchant": "Fictional purchase outside filters", "amount": amount, "categoryId": category,
        })
        assert excluded.status_code == 200
    route = "/budgets/home/insights/2026-03/usd"
    gallery = client.get(route)
    assert gallery.status_code == 200 and "data-insight-gallery" in gallery.text
    assert "insight_report=plugin%3amonthly-spending" in gallery.text and "data-insight-preview-chart" in gallery.text
    assert 'data-insight-tile="plugin:cash-flow"' in gallery.text
    flow = client.get(route, params={"insight_report": "plugin:cash-flow", "overview_period": "last3"})
    assert flow.status_code == 200 and 'class="cash-sankey"' in flow.text
    assert "Shortfall" in flow.text and "$316.00" in flow.text
    options = {"insight_from": "2026-02", "insight_to": "2026-03", "insight_group": "category"}
    all_spending = client.get(route, params=options)
    assert all_spending.status_code == 200 and "February 2026 · Net spending $316" in all_spending.text
    assert all_spending.text.count("data-monthly-filter-select-all") == 3
    assert all_spending.text.count("data-monthly-filter-deselect-all") == 3
    assert "data-monthly-contributor-categories" not in all_spending.text
    none_selected = client.get(route, params={**options, "insight_category_none": "1"})
    assert none_selected.status_code == 200 and "None selected" in none_selected.text
    assert "No spending matches these filters." in none_selected.text
    page = client.get(route, params={
        **options, "insight_account": account.json()["accountId"], "insight_category": "uncategorized",
    })
    assert page.status_code == 200 and "data-monthly-plot" in page.text
    assert "February 2026 · Net spending $123" in page.text
    assert "March 2026 · Net spending $0" in page.text
    assert "data-monthly-contributor-trigger" in page.text
    assert "Payee / Category</th>" in page.text
    assert "<title" not in page.text.split("data-monthly-plot", 1)[1].split("</svg>", 1)[0]
    assert "data-monthly-contributor-categories" not in page.text
    assert "Fictional chart purchase" in page.text and "Fictional checking" in page.text
    assert "Fictional purchase outside filters" not in page.text
    assert "data-monthly-contributor-trigger" not in gallery.text
    multiple = client.get(route, params=[
        *options.items(), ("insight_account", account.json()["accountId"]),
        ("insight_account", second.json()["accountId"]), ("insight_category", "uncategorized"),
        ("insight_category", "category:groceries"),
    ])
    assert multiple.status_code == 200 and "February 2026 · Net spending $193" in multiple.text
    assert "data-monthly-contributor-categories" not in multiple.text
print("Installed wheels: curated catalog resource/contracts, independent versions, MIT licenses, pages, assets and plugin discovery passed.")
"""

INDEPENDENT_VERSION = """
import importlib.metadata as metadata
import json
import sys
from pathlib import Path
expected = json.loads(sys.argv[2])
import whab
from whab.plugins.management import package_details
assert Path(whab.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
assert metadata.version("whab") == whab.__version__ == expected["host_version"]
distribution = metadata.distribution(expected["distribution"])
assert distribution.version == expected["plugin_version"]
entry, = distribution.entry_points
assert entry.group == "whab.plugins"
assert package_details(entry) == (expected["distribution"], expected["plugin_version"])
from whab.plugins import load_descriptors
descriptor, = load_descriptors((entry.name,))
assert descriptor._process.info["version"] == expected["plugin_version"]
descriptor._process.close()
print("A plugin-only version update leaves the host version unchanged and reaches the plugin manager.")
"""


def run(*args, cwd, env, python=None):
    subprocess.run([str(python or sys.executable), *args], cwd=cwd, env=env, check=True)


def project_metadata(source):
    return tomllib.loads((source / "pyproject.toml").read_text())["project"]


def application_version(source):
    for statement in ast.parse((source / "src/whab/__init__.py").read_text()).body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__"
            for target in statement.targets
        ):
            return ast.literal_eval(statement.value)
    raise AssertionError("Application version source is missing")


def install_wheels(packages, target, *, cwd, env):
    # Child processes use sys.executable, so exercise a real installation rather
    # than a target directory added only to the parent's sys.path.
    run("-m", "venv", str(target), cwd=cwd, env=env)
    python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run(
        "-m", "pip", "install", "--disable-pip-version-check",
        *(str(package) for package in packages), cwd=cwd, env=env, python=python,
    )
    return python


def main():
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("WHAB_", "PLAID_", "SERVER_", "CLIENT_"))
        and key not in {"TOKEN_ENCRYPTION_KEY", "ALLOW_LIVE_PLAID", "PORT", "PYTHONPATH",
                        "AI_CREDENTIALS_DIR", "LLM_CATEGORIZATION_CREDENTIALS_DIR"}
    }
    env.update(
        PLAID_ENV="sandbox", ALLOW_LIVE_PLAID="false", WHAB_UI="web", WHAB_PLUGINS="plaid,example,bank-logos,ynab", PORT="5173"
    )
    with tempfile.TemporaryDirectory(prefix="whab-distribution-") as temporary:
        base = Path(temporary)
        source, wheels, installed, home = (
            base / name for name in ("source", "wheels", "installed", "home")
        )
        source.mkdir()
        home.mkdir()
        # Build from a minimal source copy so old build artifacts cannot leak into a wheel.
        ignore = shutil.ignore_patterns("__pycache__", "*.egg-info", "*.pyc")
        shutil.copytree(ROOT / "src", source / "src", ignore=ignore)
        for name in ("pyproject.toml", "README.md", "LICENSE"):
            shutil.copy2(ROOT / name, source / name)
        projects = [source]
        expected = {"whab": {"distribution": "whab", "version": application_version(source)}}
        copied = {}
        plugin_ignore = shutil.ignore_patterns(
            "__pycache__", "*.egg-info", "*.pyc", "tests", "build", "dist", ".pytest_cache", ".ruff_cache"
        )
        for project in sorted((ROOT / "plugins").glob("*/*/pyproject.toml")):
            metadata = project_metadata(project.parent)
            entrypoints = metadata["entry-points"]["whab.plugins"]
            assert len(entrypoints) == 1, project
            identifier, entrypoint = next(iter(entrypoints.items()))
            package_name = "whab_plugin_" + identifier.replace("-", "_")
            assert metadata["name"] == package_name, project
            assert entrypoint.split(":", 1)[0].split(".", 1)[0] == package_name, project
            destination = base / "plugins" / identifier
            shutil.copytree(project.parent, destination, ignore=plugin_ignore)
            copied[identifier] = destination
            projects.append(destination)
            expected[identifier] = {
                "distribution": metadata["name"], "version": metadata["version"],
                "module": entrypoint.split(":", 1)[0].split(".", 1)[0],
            }
        teaching = {"example", "example-api", "example-ui", "example-bank", "example-remote-client", "example-storage", "example-branding", "example-file-import", "example-categorization"}
        assert set(expected) == {"whab", "web", "sqlite", "json", "plaid", "bank-logos", "ynab", "server", "client", "random-forest-categorization", "llm-categorization", "ai-credentials", "subscriptions", "subscriptions-ai", "cli", "monthly-spending", "spending-pace", "transaction-calendar", "cash-flow", "property", *teaching}
        optional = project_metadata(source)["optional-dependencies"]["bundled"]
        assert set(optional) == {
            f'{record["distribution"]}>={record["version"]},<{int(record["version"].split(".")[0]) + 1}'
            for identifier, record in expected.items() if identifier not in {"whab", *teaching}
        }
        run(
            "-m",
            "pip",
            "wheel",
            "--disable-pip-version-check",
            "--no-deps",
            "--wheel-dir",
            str(wheels),
            *(str(project) for project in projects),
            cwd=base,
            env=env,
        )
        packages = sorted(wheels.glob("*.whl"))
        assert len(packages) == len(projects), "Expected one host wheel and one wheel per plugin"
        installed_python = install_wheels(packages, installed, cwd=base, env=env)
        run("-I", "-c", SMOKE, str(installed), json.dumps(expected), cwd=home, env=env, python=installed_python)
        run(
            "-I",
            "-c",
            "import runpy; runpy.run_module('whab',run_name='__main__')",
            "--version",
            cwd=home,
            env=env, python=installed_python,
        )
        # Rebuild only one copied plugin: its independent distribution metadata
        # must reach discovery without changing the host or another plugin.
        probe = copied["bank-logos"]
        original_version = expected["bank-logos"]["version"]
        major, minor, patch = (int(part) for part in original_version.split("."))
        probe_version = f"{major}.{minor}.{patch + 1}"
        project = probe / "pyproject.toml"
        project.write_text(project.read_text().replace(
            f'version = "{original_version}"', f'version = "{probe_version}"', 1,
        ))
        probe_wheels = base / "probe-wheels"
        run(
            "-m", "pip", "wheel", "--disable-pip-version-check", "--no-deps",
            "--wheel-dir", str(probe_wheels), str(probe), cwd=base, env=env,
        )
        host_wheel, = (package for package in packages if package.name.startswith("whab-"))
        probe_wheel, = probe_wheels.glob("*.whl")
        probe_target = base / "independent-version"
        probe_python = install_wheels((host_wheel, probe_wheel), probe_target, cwd=base, env=env)
        run(
            "-I", "-c", INDEPENDENT_VERSION, str(probe_target), json.dumps({
                "host_version": expected["whab"]["version"],
                "distribution": expected["bank-logos"]["distribution"],
                "plugin_version": probe_version,
            }), cwd=home, env=env, python=probe_python,
        )


if __name__ == "__main__":
    main()
