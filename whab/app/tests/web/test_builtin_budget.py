"""Fictional native homes with a saved budget selected at startup."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from tests.web.test_budget_urls import BASE, settings
from tests.web.test_household import ORIGIN, POLICY, sign_in_editor
from whab import hosting
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.plugins.configuration import write_selection
from whab.web.household import HouseholdAccess

CATALOG = "/api/local/v1/budgets"
ORIGINAL = "/budgets/default/api/local/v1"
QUERY = ORIGINAL + "/queries/accounts"


def saved_startup(config, monkeypatch):
    session = BudgetSession.create(config.home, "sandbox", "Practice shared", ("monthly-spending",))
    with TestClient(create_app(settings=config, budget_session=session), base_url=BASE):
        pass
    startup = replace(config, budget_path=session.path)
    owner = hosting.HostOwner(startup, persistent=True)
    monkeypatch.setattr(hosting, "_OWNER", owner)
    owner.app = create_app(settings=startup)
    return owner.app, session.id, {"Authorization": "Bearer " + owner.token}


def seed(config):
    with TestClient(create_app(settings=config), base_url=BASE) as local:
        assert local.post("/api/accounts", json={
            "workspace": "personal", "name": "Original practice wallet",
            "type": "depository", "balance": 400,
        }).status_code == 200


@pytest.mark.parametrize("storage", ["sqlite", "json"])
def test_named_owner_local_builtin_and_fixed_household(tmp_path, monkeypatch, storage):
    config = replace(settings(tmp_path), storage=storage)
    seed(config)
    if storage == "sqlite":
        (tmp_path / "data/whab-sandbox.sqlite").rename(tmp_path / "data/example-sandbox.sqlite")
    policy = tmp_path / "plugin-workers/bank-sync-policy-sandbox.json"
    policy.write_text('{"fictional-provider":null}')
    write_selection(tmp_path, ("spending-pace",))
    app, identifier, auth = saved_startup(config, monkeypatch)
    host = app.state.host
    private = HouseholdAccess(app, replace(POLICY, budget_id=identifier))
    shared = f"/budgets/{identifier}"
    with TestClient(app, base_url=BASE) as local, closing(TestClient(private, base_url=ORIGIN)) as lan:
        sign_in_editor(lan)
        def isolated():
            for path in (CATALOG, QUERY, "/budgets/home/api/workspace", "/budgets/default/api/workspace",
                         shared + CATALOG, shared + "/api/budgets"):
                assert lan.get(path).status_code in (403, 404)
            assert lan.get(QUERY, headers=auth).status_code == 403
            response = lan.get(shared + "/api/workspace")
            assert response.status_code == 200
            assert "Original practice wallet" not in response.text
            assert "My budget" not in response.text
            assert lan.get("/", follow_redirects=False).headers["location"].startswith(shared + "/")

        isolated()
        assert local.get(QUERY).status_code == 401
        assert local.get(CATALOG).status_code == 401
        assert local.get("/budgets/default/api/accounts").status_code == 404
        assert local.get(QUERY, headers={**auth, "origin": ORIGIN}).status_code == 403
        catalog = local.get(CATALOG, headers=auth).json()["budgets"]
        assert {row["id"]: (row["name"], row["active"]) for row in catalog} == {
            identifier: ("Practice shared", True), "default": ("My budget", False),
        }
        assert set(host.applications) == {identifier}
        with ThreadPoolExecutor(max_workers=2) as pool:
            accounts = list(pool.map(lambda _: local.get(QUERY, headers=auth).json()["data"], range(2)))
        assert accounts[0] == accounts[1]
        assert [item["name"] for item in accounts[0]] == ["Original practice wallet"]
        assert local.get(shared + "/api/local/v1/queries/accounts", headers=auth).json()["data"] == []
        assert host.default_id == identifier and set(host.recent) == {identifier}
        assert len(host.contexts) == 1 and host.applications["default"][1] is None
        state = host.applications["default"][0].state
        original = state.plugin_manager.settings
        assert original.storage == storage and original.plugins == ("spending-pace",)
        assert "spending-pace" not in app.state.plugin_manager.settings.plugins
        assert state.bank_jobs.overrides == {"fictional-provider": None}
        assert app.state.bank_jobs.overrides == {}
        assert not (tmp_path / "data/whab-sandbox.sqlite").exists()
        assert local.put(ORIGINAL + "/settings/currency", json={"defaultCurrency": "CAD"},
                         headers=auth).status_code == 200
        assert local.get(shared + "/api/local/v1/settings/currency", headers=auth).json()["defaultCurrency"] == "USD"
        assert local.get(CATALOG, headers=auth).json()["budgets"] == catalog
        isolated()
    assert not host.contexts
    with TestClient(create_app(settings=config), base_url=BASE) as local:
        assert local.get(ORIGINAL + "/settings/currency", headers=auth).json()["defaultCurrency"] == "CAD"


def test_named_owner_never_creates_missing_builtin(tmp_path, monkeypatch):
    app, identifier, auth = saved_startup(settings(tmp_path), monkeypatch)
    with TestClient(app, base_url=BASE) as local:
        assert [r["id"] for r in local.get(CATALOG, headers=auth).json()["budgets"]] == [identifier]
        assert local.get(QUERY, headers=auth).status_code == 404
        assert set(app.state.host.applications) == {identifier}
    assert not list((tmp_path / "data").glob("*.sqlite"))


@pytest.mark.parametrize("swap", [False, True])
def test_changed_after_catalog_fails_without_replacement(tmp_path, monkeypatch, swap):
    config = settings(tmp_path)
    seed(config)
    if swap:
        seed(settings(tmp_path / "different"))
    app, identifier, auth = saved_startup(config, monkeypatch)
    with TestClient(app, base_url=BASE) as local:
        assert "default" in {row["id"] for row in local.get(CATALOG, headers=auth).json()["budgets"]}
        path = tmp_path / "data/whab-sandbox.sqlite"
        path.rename(tmp_path / "offline.sqlite")
        if swap:
            (tmp_path / "different/data/whab-sandbox.sqlite").rename(path)
            before = path.read_bytes()
        assert local.get(QUERY, headers=auth).status_code in (404, 409)
        if swap:
            assert path.read_bytes() == before
        else:
            assert not path.exists()
        assert set(app.state.host.applications) == {identifier}


def test_invalid_native_file_cannot_block_named_budget_or_be_initialized(tmp_path, monkeypatch):
    path = tmp_path / "data/whab-sandbox.sqlite"
    path.parent.mkdir()
    path.write_bytes(b"fictional invalid input")
    app, identifier, auth = saved_startup(settings(tmp_path), monkeypatch)
    with TestClient(app, base_url=BASE) as local:
        assert [r["id"] for r in local.get(CATALOG, headers=auth).json()["budgets"]] == [identifier]
        assert local.get(QUERY, headers=auth).status_code == 409
        assert local.get(f"/budgets/{identifier}/api/local/v1/queries/accounts", headers=auth).status_code == 200
        assert path.read_bytes() == b"fictional invalid input"


def test_owner_catalog_opens_original_and_demo_without_changing_shared_startup(tmp_path, monkeypatch):
    config = settings(tmp_path)
    seed(config)
    app, identifier, _ = saved_startup(config, monkeypatch)
    host = app.state.host
    shared = f"/budgets/{identifier}"
    private = HouseholdAccess(app, replace(POLICY, budget_id=identifier))
    with TestClient(app, base_url=BASE) as local, closing(TestClient(private, base_url=ORIGIN)) as lan:
        sign_in_editor(lan)
        def entries(key):
            response = local.get(f"/budgets/{key}/api/budgets")
            assert response.status_code == 200
            return {entry["id"]: entry for entry in response.json()["budgets"]}

        catalog = entries(identifier)
        assert set(catalog) == {"default", identifier, "demo"}
        assert catalog["default"]["url"].startswith("/budgets/home/")
        assert catalog[identifier]["active"] and not catalog["default"]["active"]
        assert set(host.applications) == {identifier}
        assert local.get("/budgets/home/api/budget").status_code == 404
        assert lan.post(shared + "/api/budgets/default/activate", json={}).status_code in (403, 404)
        assert lan.get("/budgets/home/api/budgets/default/export").status_code in (403, 404)
        assert set(host.applications) == {identifier}
        opened = local.post(shared + "/api/budgets/default/activate", json={})
        assert opened.status_code == 200
        assert local.get(opened.json()["url"]).status_code == 200
        assert "Original practice wallet" in local.get("/budgets/home/api/workspace").text
        assert "Original practice wallet" not in local.get(shared + "/api/workspace").text
        assert entries("home")["default"]["active"]
        assert [key for key, entry in entries("demo").items() if entry["active"]] == ["demo"]
        assert local.put("/budgets/demo/api/plugins/management", json={"plugins": []}).status_code == 403
        assert local.post(f"/budgets/demo/api/budgets/{identifier}/activate", json={}).status_code == 200
        assert host.default_id == identifier and set(host.recent) == {identifier}
        assert lan.get("/", follow_redirects=False).headers["location"].startswith(shared + "/")
        assert lan.get(shared + "/api/budgets").status_code in (403, 404)
        assert "Original practice wallet" not in lan.get(shared + "/api/workspace").text


def test_owner_dormant_original_download_and_missing_budget(tmp_path, monkeypatch):
    from tests.budgets.helpers import decode_budget

    config = settings(tmp_path)
    seed(config)
    app, identifier, _ = saved_startup(config, monkeypatch)
    with TestClient(app, base_url=BASE) as local:
        export = "/budgets/home/api/budgets/default/export"
        assert local.get(export, headers={"Origin": "https://untrusted.invalid"}).status_code == 403
        assert set(app.state.host.applications) == {identifier}
        assert local.post(export, json={}).status_code == 404
        result = local.get(export)
        assert result.status_code == 200 and "set-cookie" not in result.headers
        assert decode_budget(result.content)[1]["accounts"][0]["name"] == "Original practice wallet"
        assert app.state.host.default_id == identifier
        assert local.get("/api/budget").json()["id"] == identifier


def test_owner_does_not_create_missing_original_or_open_locked_file(tmp_path, monkeypatch):
    from whab.domain.errors import StoreError

    config = settings(tmp_path)
    with TestClient(create_app(settings=config, budget_session=BudgetSession.create(
        tmp_path, "sandbox", "Locked practice", ("monthly-spending",),
    )), base_url=BASE) as opened:
        locked = opened.get("/api/budget").json()["id"]
    app, identifier, _ = saved_startup(config, monkeypatch)
    api = f"/budgets/{identifier}/api/budgets"
    original = BudgetSession.open

    def open_locked(*args, password=None, **kwargs):
        if password != "fictional":
            raise StoreError("This budget needs its password.")
        return original(*args, **kwargs)

    with TestClient(app, base_url=BASE) as local:
        monkeypatch.setattr(BudgetSession, "open", open_locked)
        assert {entry["id"] for entry in local.get(api).json()["budgets"]} == {identifier, locked, "demo"}
        assert local.post(api + "/default/activate", json={}).status_code == 404
        path = api + f"/{locked}/activate"
        for headers in ({}, {"X-Budget-Password": "wrong"}):
            failed = local.post(path, headers=headers, json={})
            assert failed.status_code == 400 and "set-cookie" not in failed.headers
            assert set(app.state.host.applications) == {identifier}
        assert local.post(path, headers={"X-Budget-Password": "fictional"}, json={}).status_code == 200
        assert app.state.host.default_id == identifier
        assert local.get("/api/budget").json()["id"] == locked
    assert not list((tmp_path / "data").glob("*.sqlite"))
