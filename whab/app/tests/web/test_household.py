"""Isolated Sandbox only. No real network or provider calls."""

import json
import re
import ssl
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from tests.budgets.helpers import decode_budget
from tests.web.test_budget_urls import BASE, page_context, settings
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.domain.dates import current_month
from whab.household import Household
from whab.plugins.bank_crypto import BankCipher
from whab.services.bank_connections import BankConnections
from whab.web.household import HouseholdAccess

ORIGIN = "https://house.example.test:9443"
POLICY = Household("house.example.test", "192.168.10.15", 9443, "default", "unused", "unused")


def sign_in_editor(client):
    from tests.web.test_household_access import enroll

    enroll(client, client.app.accounts.invite("Practice editor", client.app.identifier, "edit", "Garden"))


@pytest.fixture
def fixture(tmp_path, request):
    with household_fixture(tmp_path, request) as values:
        sign_in_editor(values[2])
        yield values


@contextmanager
def household_fixture(tmp_path, request):
    session = BudgetSession.create(
        tmp_path, "sandbox", "Practice household", plugins=getattr(request, "param", ())
    )
    app = create_app(
        settings=replace(settings(tmp_path), encryption_key="15" * 32), budget_session=session
    )
    with TestClient(app, base_url=BASE) as local:
        chosen = f"/budgets/{session.id}"
        other = local.post(chosen + "/api/budget/new", json={"name": "Separate practice"}).json()[
            "id"
        ]
        result = local.post(
            f"/budgets/{other}/api/accounts",
            json={
                "workspace": "personal",
                "name": "Other practice wallet",
                "type": "depository",
                "balance": 100,
            },
        )
        assert result.status_code == 200
        policy = replace(POLICY, budget_id=session.id)
        external = HouseholdAccess(app, policy)
        client = TestClient(external, base_url=ORIGIN)
        client.cookies.set("whab-budget", other)
        try:
            yield app, local, client, chosen, other
        finally:
            client.close()


def test_budget_admin_and_downloads(fixture):
    app, local, client, path, other = fixture
    assert (
        client.get("/", follow_redirects=False).headers["location"]
        == path + "/budget/current-month/usd"
    )
    response = client.post(
        path + "/api/accounts",
        json={
            "workspace": "personal",
            "name": "Practice wallet",
            "type": "depository",
            "balance": 10000,
        },
        headers={"origin": ORIGIN},
    )
    assert response.status_code == 200, response.text
    assert "Practice wallet" in local.get(path + "/api/workspace").text
    assert "Other practice wallet" not in client.get(path + "/api/workspace").text
    for page in (
        "accounts",
        "transactions/current-month",
        "insights/current-month/usd",
        "budget/current-month/usd",
    ):
        doc = client.get(path + "/" + page)
        assert doc.status_code == 200, doc.text[:200]
        assert "Practice household" in doc.text
        for value in (
            "Other practice wallet",
            "Separate practice",
            other,
            'id="budgets-dialog"',
            "Plugin Marketplace",
            "Connect bank",
        ):
            assert value not in doc.text
        generation = doc.headers["x-whab-ui-generation"]
        assert client.get(f"{path}/ui/{generation}/static/logo.svg").status_code == 200
    assert client.get(path + "/api/export").status_code == 200
    raw = client.get(path + "/api/budget/export")
    assert raw.status_code == 200
    manifest, data = decode_budget(raw.content)
    assert manifest["id"] != other
    assert "Practice wallet" in str(data) and "Other practice wallet" not in str(data)
    assert local.get("/api/budgets").status_code == 200
    gallery = client.get(path + "/insights/current-month/usd").text
    assert "data-subscription-preview" not in gallery and "plugin:cash-flow" not in gallery
    assert "report is unavailable" in client.get(path + "/insights/current-month/usd?insight_report=plugin:cash-flow").text
    assert client.get(path + "/subscriptions/current-month/usd").status_code == 404
    assert client.post(path + "/api/subscriptions/report", headers={"origin": ORIGIN},
                       json={"currency": "USD", "month": "2024-02"}).status_code == 404
    with pytest.raises(ValueError):
        HouseholdAccess(app, replace(POLICY, budget_id=other))


@pytest.mark.parametrize(
    "fixture",
    [("subscriptions", "monthly-spending", "spending-pace", "transaction-calendar", "cash-flow", "example")],
    indirect=True,
)
def test_household_insights_with_saved_reporting_and_subscription_plugins(fixture):
    app, local, client, path, other = fixture
    url = path + "/insights/current-month/usd"
    assert app.state.budget_session.path.is_file()
    service = app.state.ledger_service
    account = service.add_account("personal", {"name": "Garden", "type": "depository", "balance": 0})
    for payee, amount in (("Fictional <Paper>", -20000), ("Garden shop", 2750)):
        service.add_transaction("personal", {"accountId": account, "merchant": payee, "amount": amount,
                                             "date": current_month() + "-01", "categoryId": None})
    local_gallery = local.get(url)
    assert 'data-insight-tile="subscriptions"' in local_gallery.text
    assert 'data-subscriptions-job-badge' in local_gallery.text

    def scoped(response):
        assert response.status_code == 200
        for private in (
            other, "Separate practice", "Other practice wallet", "15" * 32,
            'id="budgets-dialog"', "Plugin Marketplace", "Connect bank",
            "data-subscriptions-job-badge", "data-subscriptions-stop", "data-subscriptions-progress",
            "plugin-download", "/api/plugins/", "/api/plugin-settings/",
        ):
            assert private not in response.text
        return response.text

    gallery = scoped(client.get(url))
    reports = {
        "overview": "insights-summary",
        "payees": "data-payee-form",
        "categories": "overview_view",
        "plugin:monthly-spending": "data-monthly-chart",
        "plugin:spending-pace": "data-pace-controls",
        "plugin:transaction-calendar": "cash-calendar",
        "plugin:cash-flow": "cash-report",
        "plugin:example": "plugin-metrics",
    }
    assert 'data-insight-report="gallery"' in gallery
    for report, marker in reports.items():
        assert f'data-insight-tile="{report}"' in gallery
        detail = scoped(client.get(url, params={"insight_report": report}))
        assert f'data-insight-report="{report}"' in detail
        assert marker in detail
        heading = detail.split('class="insight-page-heading">')[1].split("</div>")[0]
        assert "USD" in heading and "<select" not in heading and 'aria-label="Previous month"' not in detail
        assert detail.count("data-month-picker") == int(report in ("plugin:example", "plugin:transaction-calendar"))
        if report in ("overview", "categories", "payees", "plugin:cash-flow"):
            assert detail.count("data-spending-month") == detail.count("data-spending-year") == 1

    stream = scoped(client.get(url, headers={
        "X-WHAB-Page-Fragment": "1", "X-WHAB-Insights-Stream": "1",
    }))
    frames = [json.loads(line) for line in stream.splitlines()]
    assert len(frames) == 3
    assert all(frame.get("budgetId") == path.split("/")[-1] for frame in frames[:-1])
    assert 'data-insight-tile="plugin:monthly-spending"' in frames[-1]["html"]
    assert 'data-insight-tile="subscriptions"' in gallery and "data-subscription-preview" in gallery
    assert 'data-insight-tile="subscriptions"' in frames[-1]["html"]
    for page in (gallery, frames[-1]["html"], local_gallery.text):
        assert 'data-insight-tile="plugin:cash-flow"' in page and 'class="cash-sankey"' in page
        tile = page.split('data-insight-tile="payees"')[1].split("</a>")[0]
        assert "Garden shop" in tile and "payee-figure" in tile and "<form" not in tile
        assert 'data-private-content="Payees and amounts hidden"' in tile
    cash = scoped(client.get(url, params={"insight_report": "plugin:cash-flow"}, headers={"X-WHAB-Page-Fragment": "1"}))
    assert 'data-private-content="Cash flow diagram and amounts hidden"' in cash
    assert "Fictional &lt;Paper&gt;" in cash and "Fictional <Paper>" not in cash
    assert "$172.50" in cash and "Surplus" in cash and "Uncategorized" in cash
    assert "data-cash-empty" in scoped(client.get(url, params={
        "insight_report": "plugin:cash-flow", "overview_category_none": "1",
    }, headers={"X-WHAB-Page-Fragment": "1"}))
    assert client.get(f"/budgets/{other}/insights/current-month/usd?insight_report=plugin:cash-flow").status_code == 403
    for name in ("accounts", "budget/current-month/usd", "transactions/current-month"):
        initial = scoped(client.get(path + "/" + name))
        assert 'data-preview-report="subscriptions"' in initial
        assert 'id="subscriptions-workspace-cache"' in initial
    for headers in ({}, {"X-WHAB-Page-Fragment": "1"}):
        detail = scoped(client.get(url + "?insight_report=subscriptions", headers=headers))
        assert "Manage subscriptions" in detail and "data-subscription-insight" in detail
        manage = scoped(client.get(url + "?insight_report=subscriptions&subscription_view=manage", headers=headers))
        assert "data-subscriptions-mount" in manage
    assert "data-subscriptions-mount" in scoped(client.get(path + "/subscriptions/current-month/usd"))
    for report in ("plugin:subscriptions", "plugin:disabled"):
        assert "report is unavailable" in scoped(client.get(url, params={"insight_report": report}))
    for denied in (
        f"/budgets/{other}/insights/current-month/usd",
        "/budgets/home/insights/current-month/usd",
        path + "/api/plugins/management", path + "/api/plugins/example/export",
        path + "/api/budget/export?include_credentials=true",
    ):
        assert client.get(denied).status_code in (403, 404)
    assert client.post(
        path + "/api/plugin-settings/subscriptions", headers={"origin": ORIGIN}, json={}
    ).status_code in (403, 404)


def test_private_origin_and_local_guards(fixture):
    _, local, client, path, _ = fixture
    endpoint = path + "/api/accounts"
    for headers in (
        {"host": "127.0.0.1:5173"},
        {"host": "house.example.test"},
        {"host": "alt.example.test:9443"},
        {"origin": "https://other.example.test:9443"},
        {"origin": "null"},
        {"sec-fetch-site": "same-site"},
        {"sec-fetch-site": "cross-site"},
        {"forwarded": "host=localhost"},
        {"x-forwarded-host": "localhost"},
        {"authorization": "Bearer fake"},
        {"x-whab-interface": "cli"},
        [("Host", "house.example.test:9443"), ("Host", "localhost:5173")],
        [("Origin", ORIGIN), ("Origin", ORIGIN)],
    ):
        assert client.get(path + "/api/workspace", headers=headers).status_code == 403
    assert client.get("http://house.example.test:9443" + path + "/api/workspace").status_code == 403
    assert client.post(endpoint, json={}).status_code == 403
    assert client.post(endpoint, headers={"origin": ORIGIN}, content="{}").status_code == 415
    assert (
        client.post(endpoint, headers={"origin": ORIGIN}, json={"workspace": "demo"}).status_code
        == 400
    )
    assert local.get(ORIGIN + path + "/api/workspace").status_code == 403
    assert local.get(path + "/api/workspace", headers={"origin": ORIGIN}).status_code == 403
    assert local.get("/api/local/v1/status").status_code == 401


def test_shared_registry_and_other_budgets_inaccessible(fixture, tmp_path, monkeypatch):
    app, local, client, path, other = fixture
    cipher = BankCipher("15" * 32)
    registry = BankConnections(tmp_path, "sandbox", cipher)
    item = {
        "id": "sample",
        "storedIdentity": "sample",
        "institutionName": "Test provider",
        "token": cipher.encrypt_token("test-only", "sample"),
        "status": "connected",
    }
    registry.register("plaid", item, other)
    registry.attachment("plaid", "sample", path.split("/")[-1], "attached")
    before = registry.get("plaid", "sample")

    def blocked(*args, **kwargs):
        pytest.fail("Household must not discover or activate budgets")

    for name in ("activate", "resolve_key", "list", "discover_connections"):
        monkeypatch.setattr(app.state.host, name, blocked)
    for url in (
        "/api/budgets",
        "/api/workspace",
        "/remote/v1/budgets/" + other,
        "/api/local/v1/status",
        "/budgets/home/budget/current-month/usd",
        "/budgets/demo/accounts",
        "/budgets/separate-practice/accounts",
        "/budgets/" + other + "/api/workspace",
        "/budgets/" + other + "/api/budget/export",
        path + "/api/budgets/" + other + "/export",
        path + "/api/budget/export?include_credentials=true",
        path + "/api/workspace?workspace=personal&workspace=demo",
        path + "/api/export?workspace=demo",
        path + "/api/budget/plugins/web",
        path + "/api/plugins/management",
        path + "/api/budgets",
        path + "/api/banks/plaid/connections",
        path + "/api/plaid/items",
        path + "/api/status",
        path + "/api/plugins/plaid/settings",
        path + "/api/ui/views/other",
        path + "/ui/old/static/logo.svg",
        path + "/api%2fbudgets",
        path + "/api/local/v1/status",
        path + "/api/budget",
        path + "/api/health",
    ):
        result = client.get(url, follow_redirects=False)
        assert result.status_code in (403, 404), (url, result.status_code)
        assert (
            other not in result.text
            and "Separate practice" not in result.text
            and "Other practice wallet" not in result.text
        )
    for suffix in (
        "banks/plaid/sync",
        "banks/plaid/connections",
        "banks/plaid/profiles",
        "plaid/webhook",
        "banks/plaid/items/sample/disconnect",
        "banks/plaid/background",
        "plugins/management",
        "budget/new",
        "budget/open",
        "budget/copies",
        "budget/save",
        "budgets/" + other + "/activate",
        "ui/visual/commit",
        "plugins/example/settings/actions/run",
        "local/v1/jobs/run",
    ):
        for method in ("POST", "DELETE"):
            result = client.request(
                method,
                path + "/api/" + suffix,
                headers={"origin": ORIGIN},
                json={"workspace": "personal"},
            )
            assert result.status_code in (403, 404, 405)
    assert registry.get("plaid", "sample") == before


def certificate_fixture(tmp_path):
    now = datetime.now(UTC)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, POLICY.hostname)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(POLICY.hostname)]), False)
        .sign(key, hashes.SHA256())
    )
    private = tmp_path / "key"
    private.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    private.chmod(0o600)
    public = tmp_path / "cert"
    public.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    policy = replace(
        POLICY, private_key=str(private), certificate=str(public), budget_id=str(uuid4())
    )
    return policy


def test_tls_and_single_host_config(tmp_path):
    policy = certificate_fixture(tmp_path)
    path = tmp_path / "private.json"
    original = {key: value for key, value in vars(policy).items() if key != "display_name"}
    path.write_text(json.dumps(original))
    path.chmod(0o600)
    assert Household.load(path) == policy
    assert policy.alias is None
    for name, key in (("Garden", "garden"), ("Garden Club-2", "garden-club-2")):
        path.write_text(json.dumps({**original, "display_name": name}))
        loaded = Household.load(path)
        assert loaded == replace(policy, display_name=name) and loaded.alias == key
    for bad_name in (
        None, True, 1, [], {}, "", " ", " Garden", "Garden ", "G  D", "G--D", "G - D",
        "Demo", "HOME", "Default", "PERSONAL", "API", "Admin", "Local", "Remote", "Settings",
        "Budget", "Budget Name", "My Budget", "Demo Budget", "Plugins", "Accounts", "Transactions",
        "Insights", "Subscriptions", "UI",
        "a" * 65, "garden/other", "../demo", "garden%2Fdemo", "garden\\admin", "garden#tabs",
        "Garden?new", "garden\n", "<Garden>", policy.budget_id, str(uuid4()).upper(), uuid4().hex,
    ):
        path.write_text(json.dumps({**original, "display_name": bad_name}))
        with pytest.raises(ValueError):
            Household.load(path)
    path.write_text(json.dumps(original).replace("{", '{"display_name":"Garden","display_name":"Other",', 1))
    with pytest.raises(ValueError):
        Household.load(path)
    assert policy.check_name(None, POLICY.hostname, None) is None
    assert policy.check_name(None, None, None) == ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    assert (
        policy.check_name(None, "other.example.test", None)
        == ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    )
    for field, bad in (
        ("hostname", "*.example.test"),
        ("hostname", "other.example.test"),
        ("hostname", "localhost"),
        ("hostname", "house.example.test:9443"),
        ("port", True),
        ("port", 65536),
        ("budget_id", "demo"),
        ("address", "0.0.0.0"),
        ("address", "127.0.0.1"),
        ("address", "203.0.113.5"),
        ("extra", []),
    ):
        path.write_text(json.dumps({**original, field: bad}))
        with pytest.raises(ValueError):
            Household.load(path)
    path.write_text(json.dumps(original).replace("{", '{"port":1443,', 1))
    with pytest.raises(ValueError):
        Household.load(path)


def test_loopback_tls_lifecycle(tmp_path):
    """Exercise both TLS stacks, one lifespan, strict SNI and shutdown on ephemeral loopback."""
    import asyncio
    import socket

    import uvicorn

    from whab.household import HouseholdServer

    policy = replace(certificate_fixture(tmp_path), budget_id="default")

    async def get(port, name, authority, path="/budgets/home/api/workspace"):
        trust = ssl.create_default_context(cafile=policy.certificate)
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=trust, server_hostname=name
        )
        try:
            writer.write(
                f"GET {path} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n".encode()
            )
            await writer.drain()
            status = (await reader.readline()).split()[1]
            # With Connection: close, consume the response before sending TLS
            # close_notify. The body can arrive in a later record than the status.
            await reader.read()
            return status
        finally:
            writer.close()
            await writer.wait_closed()

    async def run():
        with socket.socket() as local, socket.socket() as household:
            for listener in (local, household):
                listener.bind(("127.0.0.1", 0))
            current = replace(policy, port=household.getsockname()[1])
            app = create_app(settings=settings(tmp_path / "home"))
            config = uvicorn.Config(
                app,
                ssl_certfile=current.certificate,
                ssl_keyfile=current.private_key,
                access_log=False,
                log_level="error",
                proxy_headers=False,
            )
            server = HouseholdServer(config, current, app, household)
            task = asyncio.create_task(server.serve(sockets=[local]))
            try:
                async with asyncio.timeout(30):
                    while not server.secondary.started:
                        assert not task.done()
                        await asyncio.sleep(0.02)
                    assert await get(current.port, current.hostname, current.authority, "/access") == b"200"
                    assert await get(current.port, current.hostname, current.authority) == b"403"
                    assert await get(current.port, current.hostname, "localhost:5173") == b"403"
                    assert (
                        await get(local.getsockname()[1], current.hostname, current.authority)
                        == b"403"
                    )
                    assert (
                        await get(local.getsockname()[1], current.hostname, "localhost:5173")
                        == b"200"
                    )
                    with pytest.raises((OSError, ssl.SSLError)):
                        await get(current.port, "not-allowed.example.test", current.authority)
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, timeout=30)
            assert server.secondary.should_exit

    asyncio.run(run())


def test_named_household_preserves_builtin_home_bookmarks(tmp_path):
    app = create_app(settings=settings(tmp_path))
    policy = replace(POLICY, display_name="Garden Club")
    with TestClient(app, base_url=BASE) as local, closing(
        TestClient(HouseholdAccess(app, policy), base_url=ORIGIN)
    ) as client:
        sign_in_editor(client)
        for key in ("home", "garden-club"):
            page = client.get(f"/budgets/{key}/accounts")
            context = page_context(page)
            assert context["canonicalUrl"] == "/budgets/garden-club/accounts"
            assert context["budgetId"] == "default" and context["apiPrefix"] == "/budgets/home/api"
            assert context["budgetAliases"] == ["home", "garden-club"]
            assert re.search(r'<div class="breadcrumb">\s*Garden Club\s*<', page.text)
        for key in ("default", "demo", "my-budget"):
            assert client.get(f"/budgets/{key}/accounts").status_code == 403
        assert page_context(local.get("/budgets/home/accounts"))["budgetKey"] == "my-budget"


def fragment_context(response, marker):
    assert response.status_code == 200 and response.headers[marker] == "1"
    return json.loads(unescape(re.search(r'data-page-context="([^"]+)"', response.text)[1]))


def test_household_name_keeps_bookmarks_fragments_and_ledger_scope(fixture, monkeypatch):
    app, local, original, saved, other = fixture
    identifier = app.state.budget_session.id
    policy = replace(POLICY, budget_id=identifier, display_name="Garden")
    alias = "/budgets/garden"
    assert original.get(alias + "/accounts").status_code == 403
    assert local.get(alias + "/accounts").status_code == 404

    def blocked(*args, **kwargs):
        pytest.fail("Household names must never consult the budget catalog")

    with monkeypatch.context() as guard:
        for name in ("_budget_aliases", "route_key", "budget_route_keys", "resolve_key", "activate", "list"):
            guard.setattr(app.state.host, name, blocked)
        with closing(TestClient(HouseholdAccess(app, policy), base_url=ORIGIN)) as client:
            sign_in_editor(client)
            client.cookies.set("whab-budget", other)
            landing = client.get("/", follow_redirects=False)
            assert landing.status_code == 303
            assert landing.headers["location"] == alias + "/budget/current-month/usd"
            response = client.post(alias + "/api/accounts", headers={"origin": ORIGIN}, json={
                "workspace": "personal", "name": "Garden wallet", "type": "depository",
                "balance": 500, "currency": "EUR",
            })
            assert response.status_code == 200
            account = response.json()["accountId"]
            for suffix in (
                "/accounts", "/budget/current-month/usd", "/insights/2026-10/eur", "/transactions/2026-10",
            ):
                page = client.get(saved + suffix)
                context = page_context(page)
                assert context["budgetKey"] == context["personalBudgetKey"] == "garden"
                assert context["budgetUrl"] == alias and context["canonicalUrl"] == alias + suffix
                assert context["budgetAliases"] == [identifier, "garden"]
                assert context["budgetId"] == identifier and context["apiPrefix"] == saved + "/api"
                assert re.search(r'<div class="breadcrumb">\s*Garden\s*<', page.text)
                assert f'href="{alias}/accounts"' in page.text
                for private in ("Practice household", "Other practice wallet", other, "Plugin Marketplace",
                                'id="budgets-dialog"', "Connect bank", "/budgets/demo/"):
                    assert private not in page.text
                fragment = client.get(alias + suffix, headers={"X-WHAB-Page-Fragment": "1"})
                fresh = fragment_context(fragment, "X-WHAB-Page-Fragment")
                assert fresh["pageFragments"] is context["pageFragments"] is True
                for key in (
                    "canonicalUrl", "apiPrefix", "budgetId", "budgetAliases", "budgetUrl", "uiGeneration",
                ):
                    assert fresh[key] == context[key]
            asset = f'/ui/{context["uiGeneration"]}/static/app.js'
            assert saved + asset in page.text
            assert client.get(f"/budgets/{other}" + asset).status_code == 403
            for address in (alias, saved):
                assert client.get(address + asset).status_code == 200
                assert "Garden wallet" in client.get(address + "/api/workspace").text
                assert client.get(address + "/api/budget/export").status_code == 200
            filters = (
                "period=custom&start_date=2026-09-01&end_date=2026-10-31"
                "&review=needs-review&q=Mixed+CASE&sort=merchant:asc&sort=date:desc"
            )
            legacy = f"{saved}/transactions/2026-10/eur?account={account}&{filters}"
            page = client.get(legacy)
            context = page_context(page)
            canonical = context["canonicalUrl"]
            assert urlsplit(canonical).path == alias + "/garden-wallet/transactions/2026-10/eur"
            assert parse_qs(urlsplit(canonical).query) == parse_qs(filters)
            assert context["selectedAccountId"] == account and context["currency"] == "EUR"
            assert f'action="{alias}/transactions/2026-10/eur"' in page.text
            assert f'href="{saved}/transactions/' not in page.text
            for address in (canonical, canonical.replace(alias, saved)):
                fragment = client.get(address, headers={"X-WHAB-Transactions-Fragment": "1"})
                fresh = fragment_context(fragment, "X-WHAB-Transactions-Fragment")
                assert fresh["canonicalUrl"] == canonical and fresh["selectedAccountId"] == account
                assert fresh["apiPrefix"] == saved + "/api"
    assert app.state.budget_session.name == "Practice household"
    assert app.state.budget_session.id == identifier
    assert "Garden wallet" in local.get(saved + "/api/workspace").text
    assert "Garden wallet" not in local.get(f"/budgets/{other}/api/workspace").text
    assert page_context(local.get(saved + "/accounts"))["budgetKey"] == "practice-household"
    assert local.get(alias + "/accounts").status_code == 404


def test_household_alias_does_not_expand_access(fixture):
    app, _, _, saved, other = fixture
    policy = replace(POLICY, budget_id=app.state.budget_session.id, display_name="Garden Club")
    alias = "/budgets/garden-club"
    with closing(TestClient(HouseholdAccess(app, policy), base_url=ORIGIN)) as client:
        sign_in_editor(client)
        assert client.get("/").url.path == alias + "/budget/current-month/usd"
        for key in ("demo", "home", "default", other, "practice-household", "separate-practice",
                    "Garden-Club", "garden-club-2", "garden-club%2Fdemo", "garden-club%252fother"):
            for suffix in ("/accounts", "/api/workspace"):
                assert client.get(f"/budgets/{key}" + suffix).status_code == 403
        for suffix in ("/api/budgets", f"/api/budgets/{other}/export", "/api/workspace?workspace=demo",
                       f"/api/workspace?budgetId={other}", "/api/status", "/api/plugins/management",
                       "/api/local/v1/status", "/api/banks/plaid/connections", "/ui/old/static/app.js"):
            assert client.get(alias + suffix).status_code in (403, 404)
        assert client.get(alias + "/accounts?workspace=demo").status_code == 400
        assert client.get(alias + "/accounts", headers={"x-forwarded-host": "localhost"}).status_code == 403
        assert client.get("http://house.example.test:9443" + alias + "/accounts").status_code == 403
        for origin in ({}, {"origin": "https://elsewhere.example"}):
            assert client.post(alias + "/api/accounts", headers=origin, json={}).status_code == 403
        assert client.post(alias + "/api/accounts", headers={"origin": ORIGIN},
                           json={"workspace": "demo"}).status_code == 400
        assert client.post(alias + "/api/budget/new", headers={"origin": ORIGIN},
                           json={"name": "Other"}).status_code in (403, 404, 405)
        assert page_context(client.get(saved + "/accounts"))["budgetUrl"] == alias


@pytest.mark.parametrize("fixture", [("subscriptions",)], indirect=True)
def test_manual_household_subscriptions_bind_reads_and_labels_to_startup_budget(fixture):
    app, local, client, path, other = fixture
    write = {"origin": ORIGIN}
    period = {"currency": "USD", "month": "2024-02"}
    api = path + "/api/subscriptions/"

    def post(operation, body):
        return client.post(api + operation, headers=write, json=body)

    assert post("insight", {**period, "preview": True}).json()["data"]["activePlans"] == 0
    account = client.post(path + "/api/accounts", headers=write, json={
        "workspace": "personal", "name": "Practice card", "type": "depository", "balance": 10000,
    }).json()["accountId"]
    for month in ("01", "02"):
        assert client.post(path + "/api/transactions", headers=write, json={
            "workspace": "personal", "accountId": account, "date": f"2024-{month}-14",
            "merchant": "Fictional garden club", "categoryId": None, "amount": 1200,
        }).status_code == 200
    report = post("report", period)
    assert report.status_code == 200
    for private in ("config", "connectionId", "consent", "provider", "model", "job", "Other practice wallet", other):
        assert private not in report.text
    row = report.json()["data"]["transactions"][0]
    change = {
        "requestId": str(uuid4()), "revision": report.json()["revision"],
        "transactionId": row["id"], "fingerprint": row["fingerprint"],
        "isSubscription": True, "cadence": "monthly",
    }
    for invalid in ({"fingerprint": "0" * 64}, {"transactionId": "other"}, {"revision": "stale"},
                    {"isSubscription": 1}, {"cadence": "daily"}, {"config": {}}, {"workspace": "demo"},
                    {"budgetId": other}, {"action": "start"}, {"score": 1}):
        assert post("label", {**change, **invalid}).status_code == 400
    assert client.post(api + "label", json=change).status_code == 403
    assert client.post(api + "label", headers={"origin": BASE}, json=change).status_code == 403
    assert post("report", period).json() == report.json()
    save = post("label", change)
    assert save.status_code == 200 and save.json()["data"]["saved"]
    assert post("label", change).json() == save.json()
    assert post("label", {**change, "requestId": str(uuid4())}).status_code == 400
    assert post("label", {**change, "cadence": "annual"}).status_code == 400
    preview = post("insight", {**period, "preview": True}).json()["data"]
    assert preview["estimatedMonthly"] == 1200
    assert [row["amount"] for row in preview["months"]] == [0, 0, 0, 0, 1200, 1200]
    assert "Fictional garden club" not in str(preview) and row["id"] not in str(preview)
    assert post("insight", {**period, "preview": True, "budgetId": other}).status_code == 400
    assert post("insight", {**period, "preview": True, "month": "2024-01"}).json()["data"]["months"][-1] == {
        "month": "2024-01", "amount": 1200,
    }
    foreign = post("insight", {**period, "preview": True, "currency": "EUR"}).json()["data"]
    assert [row["amount"] for row in foreign["months"]] == [0] * 6
    assert post("insight", {**period, "filters": {"payee": []}}).json()["data"]["activePlans"] == 0
    detail = post("insight", {**period, "tags": {"tag": ["subscription"]}}).json()
    assert detail["budgetId"] == app.state.budget_session.id
    assert detail["data"]["byPayee"][0]["actualMonth"] == 1200
    assert post("insight", {**period, "currency": "EUR"}).json()["data"]["activePlans"] == 0
    assert post("report", period).json()["data"]["subscriptions"][0]["occurrences"] == 2
    local_api = path + "/api/plugin-settings/subscriptions"
    status = {"workspace": "personal", "action": "status", **period}
    assert local.post(local_api, json=status).json()["estimatedMonthly"] == 1200
    demo = local.post("/budgets/demo/api/plugin-settings/subscriptions", json={**status, "workspace": "demo"})
    assert demo.json()["estimatedMonthly"] == 0
    for scope in ("home", "default", "demo", other, "separate-practice"):
        assert client.post(f"/budgets/{scope}/api/subscriptions/report", headers=write, json=period).status_code == 403
    for action in ("job", "start", "stop", "classify", "configure", "set-mode", "status", "override"):
        assert post(action, period).status_code == 404
        assert post("report", {**period, "action": action}).status_code == 400
        assert client.post(local_api, headers=write, json={**status, "action": action}).status_code == 404
    for invalid in ({"workspace": "demo"}, {"month": "2024-13"}, {"currency": "XXX"},
                    {"tags": {"config": []}}, {"filters": {"provider": []}}, {"pluginId": "other"}):
        assert post("insight", {**period, **invalid}).status_code == 400
    assert client.post(api + "label?workspace=demo", headers=write, json=change).status_code == 403
    assert local.post(api + "report", json=period).status_code == 404
