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
        path + ADMIN + "/invite", headers=LOCAL, json={"name": "Clover", "budgetId": path.rsplit("/", 1)[1], "role": "view", **params}
    )
    assert response.status_code == 200, response.status_code
    assert response.headers["cache-control"] == "no-store"
    return response.json()["code"]


def enroll(client, code, *, remember=True):
    key = VirtualKey()
    begin = start(client, code=code, remember=remember)
    assert begin.status_code == 200
    key.label = begin.json()["options"]["user"]["name"]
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


@pytest.fixture
def fixture(tmp_path, request):
    with test_household.household_fixture(tmp_path, request) as values:
        yield values


def test_owner_access_requires_session_and_does_not_mount_local_admin(fixture):
    app, local, client, shared, other = fixture
    path = "/budgets/" + other
    admin = shared + ADMIN
    assert local.get(admin).status_code == 200
    assert local.get(path + ADMIN).status_code == 404
    assert local.post(admin + "/invite", json={"name": "Clover", "budgetId": other, "role": "view"}).status_code == 403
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
    code = invite(local, shared, role="owner", budgetId=other)
    key = enroll(client, code)
    assert start(client, code=code).status_code == 400
    session = client.get(AUTH + "/session")
    person = session.json()
    assert person["owner"] and person["budget"]["id"] == other
    assert app.state.host.default_id not in session.text and "Practice household" not in session.text
    assert "budgets" not in person
    result = client.post(AUTH + "/open", headers=WRITE, json={"id": other})
    assert result.status_code == 200 and "set-cookie" not in result.headers
    assert result.json()["url"].startswith(path + "/")
    assert client.get(result.json()["url"]).status_code == 200
    assert client.get(path + "/api/plugins/management").status_code in (403, 404)
    assert client.get(path + "/api/local/v1/budgets").status_code in (403, 404)
    assert client.get(path + ADMIN).status_code in (403, 404)
    assert "Other practice wallet" in client.get(path + "/api/workspace").text
    for identifier in (app.state.host.default_id, "demo", "default"):
        assert client.post(AUTH + "/open", headers=WRITE, json={"id": identifier}).status_code == 403
        assert client.get(f"/budgets/{identifier}/api/workspace").status_code == 403
        assert client.get(f"/budgets/{identifier}/api/access/plugins").status_code == 403
    assert client.get("/", follow_redirects=False).headers["location"].startswith(path + "/")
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
        assert restarted.get(shared + "/accounts").status_code == 403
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
    enroll(client, invite(local, shared, budgetId=other, role=permission), remember=False)
    session = client.get(AUTH + "/session")
    assert hidden not in session.text and "Unlisted garden" not in session.text
    assert session.json()["budget"]["id"] == other and "budgets" not in session.json()
    assert app.state.host.default_id not in session.text and "Practice household" not in session.text
    assert client.get(path + "/accounts").status_code == 200
    assert client.get(path + "/api/workspace?workspace=demo").status_code == 403
    assert client.get(path + "/api/budget/export").status_code == (
        200 if permission == "edit" else 403
    )
    for key in (hidden, "home", "demo", app.state.host.default_id):
        assert client.get(f"/budgets/{key}/api/workspace").status_code == 403
        assert client.post(AUTH + "/open", headers=WRITE, json={"id": key}).status_code == 403
    assert client.get(path + AUTH + "/plugins").status_code == 403
    assert client.put(shared + AUTH + "/plugins", headers=WRITE, json={}).status_code == 403
    body = {"workspace": "personal", "name": "New practice", "type": "depository", "balance": 10}
    assert client.post(path + "/api/accounts", headers=WRITE, json=body).status_code == (
        200 if permission == "edit" else 403
    )
    assert client.post(shared + "/api/accounts", headers=WRITE, json=body).status_code == 403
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
        options = start(client, code=invite(local, shared, role="owner")).json()
        invalid = VirtualKey().response(options, **payload)
        assert finish(client, invalid).status_code == 403
        assert finish(client, invalid).status_code == 403
    code = invite(local, shared, role="owner")
    with monkeypatch.context() as patch:
        import whab.household_accounts as module

        now = module.time.monotonic()
        from types import SimpleNamespace

        patch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now + 601))
        assert start(client, code=code).status_code == 400
    key = enroll(client, invite(local, shared, role="owner"))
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
    replacement = invite(local, shared, role="owner", replaceId=user_id)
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
    key = enroll(client, invite(local, shared, role="owner"))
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
        assert client.get(shared + "/accounts").status_code == 403


def test_entry_protects_all_ledgers_and_does_not_discover_the_requested_budget(fixture, monkeypatch):
    app, local, client, shared, other = fixture
    policy = replace(POLICY, budget_id=app.state.host.default_id, display_name="Garden")
    with closing(TestClient(HouseholdAccess(app, policy), base_url=ORIGIN)) as browser:
        def forbidden(*args, **kwargs):
            pytest.fail("No anonymous catalog, runtime or ledger access")

        monkeypatch.setattr(app.state.host, "local_catalog", forbidden)
        monkeypatch.setattr(app.state.host, "activate", forbidden)
        monkeypatch.setattr(app.state.budget_runtime, "request", forbidden)
        browser.cookies.set("whab-budget", other)
        browser.cookies.set("__Host-whab-session", secrets.token_urlsafe(32))
        entry = browser.get("/", follow_redirects=False)
        assert entry.status_code == 200 and "location" not in entry.headers
        assert "Sign in with a passkey" in entry.text and "Set up with a code" in entry.text
        assert browser.get("/access").content == entry.content
        for hidden in ("Garden", "Practice household", "Demo", "Other practice", shared, other, "whab-context"):
            assert hidden not in entry.text
        assert browser.get(AUTH + "/session").json() == {"signedIn": False}
        assert browser.get(AUTH + "/status").json() == {"session": None}
        assert browser.get(ADMIN).status_code == 403
        assert browser.post(AUTH + "/open", headers=WRITE, json={"id": "demo"}).status_code == 403
        for path in (shared, "/budgets/garden", "/budgets/demo", "/budgets/" + other, "/budgets/unknown"):
            for page in ("/accounts", "/budget/2026-10/usd", "/transactions/current-month?q=Private",
                         "/insights/2026-08/eur?insight_report=overview"):
                link = browser.get(path + page, headers={"Accept": "text/html"})
                assert link.content == entry.content and "location" not in link.headers
                assert link.headers["cache-control"] == "no-store"
                for header in ("page-fragment", "transactions-fragment", "budget-fragment", "insights-stream"):
                    denied = browser.get(path + page, headers={"Accept": "text/html", f"X-WHAB-{header}": "1"})
                    assert denied.status_code == 403 and denied.json() == {"error": "Unavailable"}
            for url in ("workspace", "history", "export", "budget/export", "receipts", "transactions/abc/receipt",
                        "artwork/private", "access/plugins", "ui/preferences", "household-access"):
                denied = browser.get(f"{path}/api/{url}")
                assert denied.status_code == 403 and denied.headers["cache-control"] == "no-store"
            for url in ("accounts", "history/search", "history/apply", "receipts/index", "transfers/query",
                        "subscriptions/report", "subscriptions/label", "transaction-tags"):
                assert browser.post(f"{path}/api/{url}", headers=WRITE, json={}).status_code == 403
            assert browser.put(path + "/api/access/plugins", headers=WRITE, json={}).status_code == 403
        assert browser.get("/access", headers={"origin": "https://other.invalid"}).status_code == 403
        assert browser.get("/access/../api/household-access").status_code == 403


def test_same_person_different_keys_single_scope_switch_recovery_and_demo(fixture):
    app, local, client, shared, other = fixture
    startup = app.state.host.default_id
    admin = shared + ADMIN
    second = "/budgets/" + other
    demo = "/budgets/demo"
    people = local.get(admin).json()
    assert people["policy"] == "single-budget"
    assert {row["id"] for row in people["budgets"]} == {startup, other, "demo"}
    assert [row["id"] for row in people["budgets"] if row["active"]] == [startup]
    for fields in ({"role": "owner", "budgetId": "demo"}, {"role": "edit", "budgetId": "demo"},
                   {"role": "view", "budgetId": "unknown"}, {"role": "owner"},
                   {"owner": True}, {"budgetId": startup, "role": "edit", "grants": {other: "edit"}}):
        assert local.post(admin + "/invite", headers=LOCAL, json={"name": "Fern", **fields}).status_code == 400

    first = enroll(client, invite(local, shared, role="owner"))
    assert "Practice household" in first.label
    previous = client.cookies
    assert client.get(shared + "/api/access/plugins").status_code == 200
    assert client.get(second + "/api/access/plugins").status_code == 403
    assert client.get(demo + "/accounts").status_code == 403
    first_id = local.get(admin).json()["people"][0]["id"]
    with closing(TestClient(client.app, base_url=ORIGIN, cookies=previous)) as old, closing(
        TestClient(client.app, base_url=ORIGIN)
    ) as another:
        second_key = enroll(another, invite(local, shared, role="owner", budgetId=other))
        assert "Separate practice" in second_key.label and first.label != second_key.label
        assert another.get(second + "/api/access/plugins").status_code == 200
        assert another.get(shared + "/api/access/plugins").status_code == 403
        assert another.get(shared + "/api/workspace").status_code == 403
        assert another.get(demo + "/api/workspace").status_code == 403
        assert finish(client, second_key.response(start(client).json())).status_code == 200
        assert old.get(shared + "/api/workspace").status_code == 403
        assert client.get(shared + "/accounts").status_code == 403
        assert client.get(second + "/accounts").status_code == 200
        assert local.post(admin + "/invite", headers=LOCAL, json={
            "name": "Clover", "role": "owner", "budgetId": other, "replaceId": first_id,
        }).status_code == 409
        replacement = enroll(old, invite(local, shared, role="owner", replaceId=first_id))
        assert finish(client, first.response(start(client).json())).status_code == 403
        assert client.get(second + "/accounts").status_code == 200
        assert finish(client, replacement.response(start(client).json())).status_code == 200
        assert client.get(shared + "/accounts").status_code == 200
        assert local.post(admin + "/remove", headers=LOCAL, json={"id": first_id}).status_code == 200
        assert client.get(shared + "/accounts").status_code == 403
        assert another.get(second + "/accounts").status_code == 200

    sample = enroll(client, invite(local, shared, budgetId="demo"))
    assert "Fictional Demo" in sample.label
    assert not client.get(AUTH + "/session").json()["owner"]
    assert client.get("/", follow_redirects=False).headers["location"].startswith(demo + "/")
    assert client.post(AUTH + "/open", headers=WRITE, json={"id": "demo"}).status_code == 200
    for page in ("/accounts", "/budget/current-month/usd", "/transactions/current-month", "/insights/current-month/usd"):
        result = client.get(demo + page)
        assert result.status_code == 200
        assert "Fictional Demo" in result.text and "View only" in result.text
        assert all(text not in result.text for text in (startup, other, "Practice household", "Other practice wallet", "data-access-invite"))
    assert client.get(demo + "/api/workspace").status_code == 200
    for url in ("/api/budget/export", "/api/workspace?workspace=personal", "/api/access/plugins", "/api/artwork/unknown"):
        assert client.get(demo + url).status_code == 403
    for path in (shared, second):
        assert client.get(path + "/accounts").status_code == 403
        assert client.get(path + "/api/workspace").status_code == 403
    for action in ("accounts", "subscriptions/report", "history/search"):
        assert client.post(demo + "/api/" + action, headers=WRITE, json={}).status_code == 403


@pytest.mark.parametrize("level", ["view", "edit"])
def test_startup_grant_applies_to_alias_bookmarks_and_fragments(fixture, level):
    app, local, client, shared, other = fixture
    policy = replace(POLICY, budget_id=app.state.host.default_id, display_name="Garden")
    with closing(TestClient(HouseholdAccess(app, policy), base_url=ORIGIN)) as browser:
        key = enroll(browser, invite(local, shared, role=level))
        assert key.label.startswith("Garden · ") and "Practice household" not in key.label
        assert browser.get(AUTH + "/session").json()["budget"]["mode"] == level
        for path in (shared, "/budgets/garden"):
            bookmark = path + "/transactions/2026-09/eur?review=reviewed&q=Film"
            for headers in ({}, {"X-WHAB-Page-Fragment": "1"}):
                result = browser.get(bookmark, headers=headers)
                assert result.status_code == 200
                assert "/budgets/garden" in result.text and "Film" in result.text
                assert "Separate practice" not in result.text
            assert browser.get(path + "/api/access/plugins").status_code == 403
            assert browser.get(path + "/api/export").status_code == (200 if level == "edit" else 403)
            changed = browser.post(path + "/api/accounts", headers=WRITE, json={
                "workspace": "personal", "name": "Practice pot", "type": "depository", "balance": 0,
            })
            assert changed.status_code == (200 if level == "edit" else 403)
        assert browser.get("/budgets/" + other + "/api/workspace").status_code == 403
        assert browser.get("/budgets/demo/api/workspace").status_code == 403
        current = browser.get(AUTH + "/session").json()["sessions"][0]["id"]
        result = browser.post(AUTH + "/sign-out", headers=WRITE, json={"id": current})
        assert result.json()["current"] and result.headers["clear-site-data"] == '"cache"'
        assert browser.get(shared + "/accounts").status_code == 403
        assert browser.get("/budgets/garden/accounts").status_code == 403


def test_legacy_session_and_resident_key_cannot_be_reused(fixture):
    import sqlite3

    from whab.household_accounts import digest

    app, local, client, shared, other = fixture
    accounts = client.app.accounts
    namespace = digest(f"sandbox|{ORIGIN}|{app.state.host.default_id}")
    path = accounts.path.parent / f"{namespace}.sqlite3"
    path.parent.mkdir(exist_ok=True, mode=0o700)
    path.touch(mode=0o600)
    old = VirtualKey()
    old.handle = secrets.token_hex(24)
    token = secrets.token_urlsafe(32)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE people(id, name, owner, grants, credential, counter)")
        db.execute("CREATE TABLE sessions(id, token_hash, person, created, expires)")
        db.execute("INSERT INTO people VALUES(?,?,?,?,?,?)", (
            old.handle, "Clover", 1, '{"default":"edit"}', bytes(old.credential), 0,
        ))
        db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", ("old", digest(token), old.handle, 0, 9999999999))
    before = path.read_bytes()
    client.cookies.set("__Host-whab-session", token)
    assert client.get(AUTH + "/session").json() == {"signedIn": False}
    assert finish(client, old.response(start(client).json())).status_code == 403
    assert local.get(shared + ADMIN).json()["people"] == []
    for key in (shared, "/budgets/demo", "/budgets/" + other):
        assert client.get(key + "/api/workspace").status_code == 403
    assert path.read_bytes() == before
