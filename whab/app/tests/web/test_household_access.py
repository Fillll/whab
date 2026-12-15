"""Fictional authenticators sign real challenges in an isolated Sandbox."""

import hashlib
import secrets
from contextlib import closing
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from fido2.cose import ES256
from fido2.utils import websafe_encode
from fido2.webauthn import (
    AttestationObject,
    AttestedCredentialData,
    AuthenticatorData,
    CollectedClientData,
)

from tests.web import test_household
from tests.web.test_budget_urls import BASE
from tests.web.test_household import ORIGIN, POLICY
from whab.web.household import HouseholdAccess

fixture = test_household.fixture
WRITE = {"origin": ORIGIN}
LOCAL = {"origin": BASE}
AUTH = "/api/access"
ADMIN = "/api/household-access"
FLAGS = AuthenticatorData.FLAG
RP = hashlib.sha256(POLICY.hostname.encode()).digest()


class VirtualKey:
    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential = AttestedCredentialData.create(
            bytes(16),
            secrets.token_bytes(32),
            ES256.from_cryptography_key(self.key.public_key()),
        )
        self.counter = 0

    def response(self, options, *, origin=ORIGIN, verified=True, cross=False, rp=RP):
        create = options["create"]
        params = options["options"]
        assert (params["authenticatorSelection"] if create else params)[
            "userVerification"
        ] == "required"
        client = CollectedClientData.create(
            "webauthn.create" if create else "webauthn.get",
            params["challenge"],
            origin,
            cross_origin=cross,
        )
        flags = FLAGS.UP | (FLAGS.UV if verified else 0)
        result = {"clientDataJSON": websafe_encode(client)}
        if create:
            self.handle = params["user"]["id"]
            data = AuthenticatorData.create(rp, flags | FLAGS.AT, 0, self.credential)
            result["attestationObject"] = websafe_encode(AttestationObject.create("none", data, {}))
        else:
            self.counter += 1
            data = AuthenticatorData.create(rp, flags, self.counter)
            result.update(
                userHandle=self.handle,
                authenticatorData=websafe_encode(data),
                signature=websafe_encode(
                    self.key.sign(data + client.hash, ec.ECDSA(hashes.SHA256()))
                ),
            )
        raw = websafe_encode(self.credential.credential_id)
        return {"credential": {"type": "public-key", "id": raw, "rawId": raw, "response": result}}


def start(client, **kwargs):
    return client.post(AUTH + "/begin", headers=WRITE, json=kwargs)


def finish(client, payload):
    return client.post(AUTH + "/finish", headers=WRITE, json=payload)


def invite(local, path, **params):
    response = local.post(
        path + ADMIN + "/invite", headers=LOCAL, json={"name": "Clover", **params}
    )
    assert response.status_code == 200, response.status_code
    assert response.headers["cache-control"] == "no-store"
    return response.json()["code"]


def enroll(client, code, *, remember=True):
    key = VirtualKey()
    begin = start(client, code=code, remember=remember)
    assert begin.status_code == 200
    proof = finish(client, key.response(begin.json()))
    assert proof.status_code == 200 and not proof.json()["create"]
    assert client.get(AUTH + "/session").json() == {"signedIn": False}
    done = finish(client, key.response(proof.json()))
    assert done.status_code == 200, done.status_code
    cookie = next(
        item
        for item in done.headers.get_list("set-cookie")
        if item.startswith("__Host-whab-session=")
    )
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"))
    assert ("Max-Age=2592000" in cookie) == remember and "Domain" not in cookie
    return key


def test_owner_access_is_additive_and_does_not_mount_local_admin(fixture):
    app, local, client, shared, other = fixture
    path = "/budgets/" + other
    admin = shared + ADMIN
    assert local.get(admin).status_code == 200
    assert local.get(path + ADMIN).status_code == 404
    assert local.post(admin + "/invite", json={"name": "Clover"}).status_code == 403
    assert (
        local.post(
            admin + "/invite", headers=LOCAL, json={"name": "Clover", "grants": {"demo": "edit"}}
        ).status_code
        == 400
    )
    assert client.get(AUTH + "/session").json() == {"signedIn": False}
    assert client.get(shared + ADMIN).status_code in (403, 404)
    assert client.get(shared + AUTH + "/plugins").status_code == 403
    assert client.get(path + "/api/workspace").status_code == 403
    code = invite(local, shared, owner=True)
    key = enroll(client, code)
    assert start(client, code=code).status_code == 400
    person = client.get(AUTH + "/session").json()
    assert person["owner"] and {b["id"] for b in person["budgets"]} == {
        other,
        "demo",
        app.state.host.default_id,
    }
    for identifier, target in (
        (other, path),
        ("demo", "/budgets/demo"),
        (app.state.host.default_id, shared),
    ):
        result = client.post(AUTH + "/open", headers=WRITE, json={"id": identifier})
        assert result.status_code == 200 and "set-cookie" not in result.headers
        assert result.json()["url"].startswith(target + "/")
        assert client.get(result.json()["url"]).status_code == 200
        assert client.get(target + "/api/plugins/management").status_code in (403, 404)
        assert client.get(target + "/api/local/v1/budgets").status_code in (403, 404)
        assert client.get(target + ADMIN).status_code in (403, 404)
    assert "Other practice wallet" in client.get(path + "/api/workspace").text
    assert "Other practice wallet" not in client.get(shared + "/api/workspace").text
    assert "Other practice wallet" not in client.get("/budgets/demo/api/workspace").text
    assert client.get("/budgets/demo/api/budget/export").status_code == 403
    assert client.get("/budgets/demo/api/workspace?workspace=personal").status_code == 403
    assert (
        client.post("/budgets/demo/api/subscriptions/report", headers=WRITE, json={}).status_code
        == 403
    )
    assert client.get("/budgets/demo" + AUTH + "/plugins").status_code == 403
    assert client.get("/", follow_redirects=False).headers["location"].startswith(shared + "/")
    assert app.state.host.default_id == shared.rsplit("/", 1)[1]
    state = client.get(path + AUTH + "/plugins").json()
    assert any(p["id"] == "sqlite" and not p["editable"] for p in state["plugins"])
    draft = {"revision": state["revision"], "plugins": ["sqlite"]}
    assert client.put(path + AUTH + "/plugins", headers=WRITE, json=draft).status_code == 409
    draft["plugins"] = ["subscriptions"]
    saved = client.put(path + AUTH + "/plugins", headers=WRITE, json=draft)
    assert saved.status_code == 200 and saved.json()["restart"]
    assert client.put(path + AUTH + "/plugins", headers=WRITE, json=draft).status_code == 409
    assert "subscriptions" in local.get(path + "/api/plugins/management").json()["configured"]
    assert "subscriptions" not in local.get(shared + "/api/plugins/management").json()["configured"]
    policy = replace(POLICY, budget_id=app.state.host.default_id)
    with closing(
        TestClient(HouseholdAccess(app, policy), base_url=ORIGIN, cookies=client.cookies)
    ) as restarted:
        assert restarted.get(AUTH + "/session").json()["owner"]
        assert restarted.get(path + "/accounts").status_code == 200
        user_id = local.get(admin).json()["people"][0]["id"]
        assert local.post(admin + "/revoke", headers=LOCAL, json={"id": user_id}).status_code == 200
        assert restarted.get(path + "/accounts").status_code == 403
        assert restarted.get(shared + "/accounts").status_code == 200
        assert finish(restarted, key.response(start(restarted).json())).status_code == 200
        assert local.post(admin + "/remove", headers=LOCAL, json={"id": user_id}).status_code == 200
        assert restarted.get(path + "/accounts").status_code == 403
        assert finish(restarted, key.response(start(restarted).json())).status_code == 403


@pytest.mark.parametrize("fixture", [("subscriptions",)], indirect=True)
@pytest.mark.parametrize("permission", ["view", "edit"])
def test_member_budget_grants_and_ordinary_subscription_privileges(fixture, permission):
    app, local, client, shared, other = fixture
    path = "/budgets/" + other
    hidden = local.post(shared + "/api/budget/new", json={"name": "Unlisted garden"}).json()["id"]
    enroll(client, invite(local, shared, grants={other: permission}), remember=False)
    session = client.get(AUTH + "/session")
    assert hidden not in session.text and "Unlisted garden" not in session.text
    assert set(b["id"] for b in session.json()["budgets"]) == {app.state.host.default_id, other}
    assert client.get(path + "/accounts").status_code == 200
    assert client.get(path + "/api/workspace?workspace=demo").status_code == 403
    assert client.get(path + "/api/budget/export").status_code == (
        200 if permission == "edit" else 403
    )
    for key in (hidden, "home", "demo"):
        assert client.get(f"/budgets/{key}/api/workspace").status_code == 403
        assert client.post(AUTH + "/open", headers=WRITE, json={"id": key}).status_code == 403
    assert client.get(path + AUTH + "/plugins").status_code == 403
    assert client.put(shared + AUTH + "/plugins", headers=WRITE, json={}).status_code == 403
    body = {"workspace": "personal", "name": "New practice", "type": "depository", "balance": 10}
    assert client.post(path + "/api/accounts", headers=WRITE, json=body).status_code == (
        200 if permission == "edit" else 403
    )
    assert client.post(shared + "/api/accounts", headers=WRITE, json=body).status_code == 200
    account = local.post(
        path + "/api/accounts", json={**body, "name": "Fictional subscription"}
    ).json()["accountId"]
    assert (
        local.post(
            path + "/api/transactions",
            json={
                "workspace": "personal",
                "accountId": account,
                "date": "2024-02-14",
                "amount": 1200,
                "merchant": "Practice film club",
                "categoryId": None,
            },
        ).status_code
        == 200
    )
    report = client.post(
        path + "/api/subscriptions/report",
        headers=WRITE,
        json={"month": "2024-02", "currency": "USD"},
    )
    assert report.status_code == 200
    row = report.json()["data"]["transactions"][0]
    change = {
        "transactionId": row["id"],
        "fingerprint": row["fingerprint"],
        "requestId": "fictional-change",
        "revision": report.json()["revision"],
        "isSubscription": True,
        "cadence": "monthly",
    }
    assert client.post(
        path + "/api/subscriptions/label", headers=WRITE, json=change
    ).status_code == (200 if permission == "edit" else 403)
    session_id = session.json()["sessions"][0]["id"]
    assert client.post(AUTH + "/sign-out", headers=WRITE, json={"id": session_id}).json()["current"]
    assert client.get(path + "/api/workspace").status_code == 403


def test_ceremony_denies_replay_wrong_origin_unverified_and_stale_responses(fixture, monkeypatch):
    app, local, client, shared, other = fixture
    assert client.post(AUTH + "/begin", json={}).status_code == 403
    assert (
        client.post(
            AUTH + "/begin", headers={"origin": "https://wrong.invalid"}, json={}
        ).status_code
        == 403
    )
    for payload in (
        {"verified": False},
        {"origin": "https://wrong.invalid"},
        {"cross": True},
        {"rp": bytes(32)},
    ):
        options = start(client, code=invite(local, shared, owner=True)).json()
        invalid = VirtualKey().response(options, **payload)
        assert finish(client, invalid).status_code == 403
        assert finish(client, invalid).status_code == 403
    code = invite(local, shared, owner=True)
    with monkeypatch.context() as patch:
        import whab.household_accounts as module

        now = module.time.monotonic()
        from types import SimpleNamespace

        patch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now + 601))
        assert start(client, code=code).status_code == 400
    key = enroll(client, invite(local, shared, owner=True))
    person = client.get(AUTH + "/session").json()
    client.post(AUTH + "/sign-out", headers=WRITE, json={"id": person["sessions"][0]["id"]})
    old = key.response(start(client).json())
    assert finish(client, old).status_code == 200
    assert finish(client, old).status_code == 403
    assert start(client).status_code == 200
    assert finish(client, old).status_code == 403
    key.counter = 0
    assert finish(client, key.response(start(client).json())).status_code == 403
    user_id = local.get(shared + ADMIN).json()["people"][0]["id"]
    replacement = invite(local, shared, owner=True, replaceId=user_id)
    assert client.get(AUTH + "/session").json()["signedIn"]
    with closing(TestClient(client.app, base_url=ORIGIN)) as recovering:
        updated = enroll(recovering, replacement)
        assert not client.get(AUTH + "/session").json()["signedIn"]
        assert finish(client, key.response(start(client).json())).status_code == 403
        assert finish(client, updated.response(start(client).json())).status_code == 200


def test_sessions_expire_and_do_not_follow_other_origins_or_budget_selections(fixture, monkeypatch):
    import time
    from types import SimpleNamespace

    from whab import household_accounts

    app, local, client, shared, other = fixture
    key = enroll(client, invite(local, shared, owner=True))
    accounts = app.state.host.household_accounts
    assert accounts.path.stat().st_mode & 0o077 == 0
    assert accounts.path.parent.stat().st_mode & 0o077 == 0
    assert "data-access-invite" not in client.get(shared + "/accounts").text
    assert "data-access-invite" in local.get(shared + "/accounts").text
    changed = replace(POLICY, port=9444, budget_id=app.state.host.default_id)
    with closing(
        TestClient(
            HouseholdAccess(app, changed),
            base_url="https://" + changed.authority,
            cookies=client.cookies,
        )
    ) as separate:
        assert not separate.get(AUTH + "/session").json()["signedIn"]
        assert separate.get("/budgets/" + other + "/accounts").status_code == 403
    challenge = start(client).json()
    now = time.monotonic()
    with monkeypatch.context() as patch:
        patch.setattr(household_accounts, "time", SimpleNamespace(monotonic=lambda: now + 121))
        assert finish(client, key.response(challenge)).status_code == 403
    future = time.time() + household_accounts.TRUST_SECONDS + 1
    with monkeypatch.context() as patch:
        patch.setattr(household_accounts, "time", SimpleNamespace(time=lambda: future))
        assert client.get(AUTH + "/session").json() == {"signedIn": False}
        assert client.get("/budgets/" + other + "/accounts").status_code == 403
        assert client.get(shared + "/accounts").status_code == 200
