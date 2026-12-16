"""Private operator approval and two independent fictional browsers in Sandbox."""

from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tests.web.test_budget_urls import BASE
from tests.web.test_household import ORIGIN, household_fixture
from tests.web.test_household_access import AUTH, WRITE, VirtualKey, finish, start
from whab import hosting, household_setup
from whab.web.household_setup import SETUP_COOKIE

OPERATOR = "/api/local/v1/household-setup"
SETUP = AUTH + "/setup/"


@pytest.fixture
def browsers(tmp_path, request, monkeypatch):
    with household_fixture(tmp_path, request) as (app, _, client, shared, other):
        owner = hosting.HostOwner(app.state.host.settings, persistent=True)
        monkeypatch.setattr(hosting, "_OWNER", owner)
        local = TestClient(app, base_url=BASE, client=("127.0.0.1", 42108), headers={
            "origin": BASE, "authorization": "Bearer " + owner.token,
        })
        with closing(local), closing(TestClient(client.app, base_url=ORIGIN)) as second:
            yield local, client, second, shared, "/budgets/" + other


def post(client, action, **body):
    return client.post(SETUP + action, headers=WRITE, json=body)


def request_setup(client):
    response = post(client, "request")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"reference", "seconds"}
    cookie = response.headers["set-cookie"]
    assert all(field in cookie for field in ("HttpOnly", "Secure", "SameSite=strict", "Max-Age=600", "Path=/"))
    assert "Domain" not in cookie
    return {"reference": response.json()["reference"]}


def approve(local, ref, **kwargs):
    body = {**ref, "name": "Willow", "role": "view", "target": "startup", **kwargs}
    return local.post(OPERATOR, json=body)


@pytest.mark.parametrize("target,role,label", [
    ("startup", "owner", "Practice household"),
    ("named", "edit", "Separate practice"),
    ("demo", "view", "Fictional Demo"),
])
def test_one_explicit_scope_and_verified_assertion_only(browsers, target, role, label):
    local, client, second, shared, other = browsers
    paths = {"startup": shared, "named": other, "demo": "/budgets/demo"}
    assert local.get(OPERATOR).json() == {"status": "ready"}
    ref = request_setup(client)
    assert post(client, "review", **ref).json() == {"approval": None}
    assert client.get(shared + "/accounts").status_code == 403
    selection = {"budgetName": label} if target == "named" else {}
    assert approve(local, ref, target=target, role=role, **selection).json() == {"status": "approved"}
    assert approve(local, ref, target="startup", role="owner").status_code == 409
    expected = {"name": "Willow", "budget": label, "role": role}
    assert post(client, "confirm", **ref, **expected).status_code == 409
    assert not local.get(shared + "/api/household-access").json()["people"]
    assert client.get(AUTH + "/session").json() == {"signedIn": False}
    request_setup(second)
    for action in ("review", "cancel", "confirm"):
        body = expected if action == "confirm" else {}
        denied = post(second, action, **ref, **body)
        assert denied.status_code == 409 and label not in denied.text
    assert post(client, "review", **ref).json() == {"approval": expected}
    for wrong in ({"role": "edit" if role != "edit" else "owner"}, {"budget": "Other"}, {"name": "Hazel"}):
        assert post(client, "confirm", **ref, **(expected | wrong)).status_code == 409
    registration = post(client, "confirm", **ref, **expected, remember=target == "startup")
    assert registration.status_code == 200
    assert post(client, "confirm", **ref, **expected).status_code == 409
    key = VirtualKey()
    proof = finish(client, key.response(registration.json()))
    assert not proof.json()["create"]
    assert client.get(AUTH + "/session").json() == {"signedIn": False}
    assert not local.get(shared + "/api/household-access").json()["people"]
    signed_in = finish(client, key.response(proof.json()))
    assert signed_in.json() == {"signedIn": True, "remember": target == "startup"}
    assert SETUP_COOKIE not in client.cookies
    assert post(client, "request").status_code == 403
    assert post(second, "review", **ref).status_code == 409
    assert second.get(AUTH + "/session").json() == {"signedIn": False}
    for selected, path in paths.items():
        assert client.get(path + "/accounts").status_code == (200 if selected == target else 403)
        plugins = client.get(path + "/api/access/plugins")
        assert plugins.status_code == (200 if selected == target and role == "owner" else 403)
    assert finish(second, key.response(start(second).json())).status_code == 200
    assert second.get(paths[target] + "/accounts").status_code == 200


def test_no_unauthenticated_approval_discovery_or_implicit_grants(browsers, monkeypatch):
    local, client, second, shared, other = browsers
    ref = request_setup(client)
    assert post(client, "request", budgetName="Example").status_code == 400
    assert client.post(SETUP + "request", json={}).status_code == 403
    assert client.post(SETUP + "request", headers={"origin": BASE}, json={}).status_code == 403
    assert client.post(SETUP + "request?ref=x", headers=WRITE, json={}).status_code == 403
    assert client.get(OPERATOR).status_code == 403
    assert client.post(OPERATOR, headers=WRITE, json=ref).status_code == 403
    assert client.post(shared + OPERATOR, headers=WRITE, json=ref).status_code == 403
    assert local.get(OPERATOR, headers={"authorization": "invalid"}).status_code == 401
    assert local.get(OPERATOR, headers={"x-forwarded-host": "localhost"}).status_code == 403
    assert local.get(OPERATOR, headers={"origin": ORIGIN}).status_code == 403
    assert local.get(shared + OPERATOR).status_code == 403
    with closing(TestClient(local.app, base_url=BASE, headers=local.headers, client=("192.0.2.5", 1234))) as remote:
        assert remote.get(OPERATOR).status_code == 403
    for invalid in ({"target": "all"}, {"role": "admin"}, {"name": " "}, {"name": " Fern"},
                    {"target": "named"}, {"target": "named", "budgetName": "separate practice"},
                    {"target": "demo", "role": "edit"}, {"target": "demo", "role": "owner"},
                    {"budgetName": "Practice household"}, {"replaceId": "somebody"}, {"grants": {}}):
        assert approve(local, ref, **invalid).status_code in (400, 409)
    host = local.app.state.host
    async def ambiguous():
        return {"budgets": [{"id": "one", "name": "Hills"}, {"id": "two", "name": "Hills"}]}
    monkeypatch.setattr(host, "local_catalog", ambiguous)
    assert approve(local, ref, target="named", budgetName="Hills").status_code == 409
    assert post(client, "review", **ref).json() == {"approval": None}


@pytest.mark.parametrize("stage", ["waiting", "approved", "creating", "verifying"])
@pytest.mark.parametrize("stop", ["cancel", "expiry", "replace"])
def test_request_ends_at_every_stage(browsers, monkeypatch, stage, stop):
    local, client, _, shared, other = browsers
    ref = request_setup(client)
    key = VirtualKey()
    if stage != "waiting":
        assert approve(local, ref).status_code == 200
    if stage in ("creating", "verifying"):
        scope = post(client, "review", **ref).json()["approval"]
        challenge = post(client, "confirm", **ref, **scope).json()
        if stage == "verifying":
            challenge = finish(client, key.response(challenge)).json()
    if stop == "expiry":
        future = household_setup.time.monotonic() + 601
        monkeypatch.setattr(household_setup, "time", SimpleNamespace(monotonic=lambda: future))
    elif stop == "replace":
        request_setup(client)
    else:
        assert post(client, "cancel", **ref).json()["canceled"]
        assert SETUP_COOKIE not in client.cookies
    assert approve(local, ref).status_code == 409
    assert post(client, "review", **ref).status_code == 409
    if stage in ("creating", "verifying"):
        assert finish(client, key.response(challenge)).status_code == 403
    assert client.get(shared + "/accounts").status_code == 403
    assert not local.get(shared + "/api/household-access").json()["people"]


def test_bounded_in_memory_requests_and_attempts():
    from threading import RLock

    setups = household_setup.Setups(RLock())
    ref, secret = setups.request(None)
    for _ in range(24):
        assert setups.review(ref, secret) is None
    with pytest.raises(ValueError):
        setups.review(ref, secret)
    for _ in range(31):
        setups.request(None)
    with pytest.raises(ValueError):
        setups.request(None)


@pytest.mark.parametrize("step", ["create", "verify"])
def test_challenge_alone_cannot_complete_in_another_browser(browsers, step):
    local, client, second, shared, _ = browsers
    ref = request_setup(client)
    assert approve(local, ref).status_code == 200
    scope = post(client, "review", **ref).json()["approval"]
    challenge = post(client, "confirm", **ref, **scope).json()
    key = VirtualKey()
    if step == "verify":
        challenge = finish(client, key.response(challenge)).json()
    request_setup(second)
    second.cookies.set("__Host-whab-challenge", client.cookies.get("__Host-whab-challenge"))
    assert finish(second, key.response(challenge)).status_code == 403
    assert second.get(AUTH + "/session").json() == {"signedIn": False}
    assert not local.get(shared + "/api/household-access").json()["people"]


def test_new_approval_preserves_an_existing_key_and_role_for_the_same_person(browsers):
    from tests.web.test_household_access import enroll, invite

    local, client, second, shared, _ = browsers
    enroll(second, invite(local, shared, name="Willow", role="owner"))
    ref = request_setup(client)
    assert approve(local, ref, role="view").status_code == 200
    scope = post(client, "review", **ref).json()["approval"]
    registration = post(client, "confirm", **ref, **scope).json()
    key = VirtualKey()
    proof = finish(client, key.response(registration))
    assert finish(client, key.response(proof.json())).status_code == 200
    assert client.get(shared + "/api/access/plugins").status_code == 403
    assert second.get(shared + "/api/access/plugins").status_code == 200
    people = local.get(shared + "/api/household-access").json()["people"]
    assert sorted(row["role"] for row in people) == ["owner", "view"]
    assert len({row["id"] for row in people}) == 2
