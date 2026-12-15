"""Fictional native homes with a saved budget selected at startup."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from tests.web.test_budget_urls import BASE, settings
from tests.web.test_household import ORIGIN, POLICY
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
