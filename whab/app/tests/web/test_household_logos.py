"""Fictional Sandbox ledgers and in-process artwork providers only."""

import re
from contextlib import contextmanager
from dataclasses import replace

from fastapi.testclient import TestClient
from whab_plugin_sqlite.plugin import plugin as sqlite
from whab_plugin_web.plugin import plugin as web

from tests.support.bank_logos import PNG
from tests.web.test_budget_urls import BASE, settings
from tests.web.test_household import ORIGIN, POLICY, sign_in_editor
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.plugins import BankLogos, LogoImage, MerchantLogos, Plugin, PluginRegistry
from whab.web.household import HouseholdAccess

WRITE = {"origin": ORIGIN}
REGISTER = "/transactions/2026-10/usd"


@contextmanager
def practice(home, name, *, enabled=True):
    fetched = []

    def fetch(key):
        fetched.append(key)
        if key == "missing":
            raise RuntimeError("private fixture failure")
        return LogoImage(PNG, "image/png")

    logos = Plugin("logos", "Fixture artwork", bank_logos=BankLogos(
        lambda institution: name if institution == "Practice Bank" else None, fetch,
        resolve_domain=lambda host: "website" if host == "practice.example.org" else None,
    ))
    merchants = Plugin("plaid", "Fictional merchant images", merchant_logos=MerchantLogos(fetch))
    session = BudgetSession.create(home, "sandbox", name)
    optional = (logos, merchants) if enabled else ()
    app = create_app(settings=settings(home), budget_session=session,
                     plugins=PluginRegistry((sqlite, web, *optional)))
    path = f"/budgets/{session.id}"
    with TestClient(app, base_url=BASE) as local:
        store = app.state.tracked_store
        store.save_item("fixture", "synthetic", "Practice Bank")
        account = dict(id="wallet", name="Practice wallet", institution="Practice Bank",
                       type="depository", balance=2000, currency="USD", source="plaid",
                       itemId="fixture", mask="0000")
        purchase = dict(id="order", accountId="wallet", date="2026-10-03", merchant="Practice Shop",
                        merchantLogo=f"shop-{name}", amount=100, pending=False, source="plaid",
                        inferredTransfer=False, suggestedCategoryId=None, pendingTransactionId=None)
        store.apply_sync("fixture", {
            "added": [purchase, dict(purchase, id="second", date="2026-10-02", merchantLogo="missing")],
            "modified": [], "removed": [],
        }, "first", [account, dict(account, id="other", name="Spare wallet", institution="Unknown")])
        client = TestClient(HouseholdAccess(app, replace(POLICY, budget_id=session.id)), base_url=ORIGIN)
        try:
            sign_in_editor(client)
            yield local, client, path, fetched
        finally:
            client.close()


def images(html, kind):
    return re.findall(fr'data-{kind}-logo data-logo-src="([^"]+)"', html)


def test_household_logo_placements_navigation_and_fallbacks(tmp_path):
    with practice(tmp_path, "north") as (local, client, path, fetched):
        assert "/api/plugins/logos/bank-logos/north" in local.get(path + REGISTER).text
        for headers in ({}, {"X-WHAB-Page-Fragment": "1"}, {"X-WHAB-Transactions-Fragment": "1"}):
            response = client.get(path + REGISTER, headers=headers)
            assert response.status_code == 200, response.text[:200]
            html = response.text
            bank = images(html, "bank")[0]
            merchant, missing = images(html, "merchant")
            assert all(re.fullmatch(path + r"/api/artwork/[0-9a-f]{32}", url)
                       for url in (bank, merchant, missing))
            for tag, marker in (("a", "sidebar-account"), ("div", "account-picker-option"),
                                ("td", "account-cell")):
                cells = re.findall(fr'<{tag} class="{marker}".*?</{tag}>', html, re.S)
                assert any(bank in images(cell, "bank") for cell in cells)
            assert 'class="merchant-mark" aria-hidden="true"><span>P</span>' in html
            assert "Practice Shop" in html and "Spare wallet" in html
            assert "/api/plugins/" not in html
        for headers in ({}, {"X-WHAB-Page-Fragment": "1"}):
            accounts = client.get(path + "/accounts", headers=headers).text
            assert images(accounts, "bank") == [bank, bank]
            assert 'aria-label="Account details for Spare wallet"' in accounts
            assert '<span aria-hidden="true">U</span></button>' in accounts
            for private in ("Change logo", "Enable Bank logos", "Retrieve logo", "bankWebsite",
                            "Fixture artwork", "Connect bank", "Plugin Marketplace", "/api/plugins/"):
                assert private not in accounts
        paged = client.get(path + REGISTER + "?tx_page=2", headers={
            "X-WHAB-Transactions-Fragment": "1", "X-WHAB-Transactions-Page-Size": "1",
            "X-WHAB-Transactions-Sidebar": "omit",
        })
        assert images(paged.text, "merchant") == [missing] and bank in images(paged.text, "bank")
        assert fetched == []
        # A routine edit before scrolling must not invalidate unrelated lazy images.
        assert client.patch(path + "/api/transactions/order", headers=WRITE, json={
            "workspace": "personal", "note": "Fictional edit",
        }).status_code == 200
        for url in (bank, merchant):
            result = client.get(url)
            assert result.status_code == 200 and result.content == PNG
            assert result.headers["content-type"] == "image/png"
            assert result.headers["cache-control"] == "no-store"
            assert result.headers["x-content-type-options"] == "nosniff"
            assert result.headers["referrer-policy"] == "no-referrer"
        result = client.get(missing)
        assert result.status_code == 404 and "private fixture" not in result.text
        assert fetched == ["north", "shop-north", "missing"]


def test_household_artwork_rejects_other_budgets_and_provider_requests(tmp_path):
    with practice(tmp_path / "a", "north") as (_, client, path, fetched), \
            practice(tmp_path / "b", "south") as (_, other, other_path, other_fetched):
        client.cookies.set("whab-budget", other_path.split("/")[-1])
        own_page = client.get(path + REGISTER).text
        other_page = other.get(other_path + REGISTER).text
        for kind in ("bank", "merchant"):
            url = images(own_page, kind)[0]
            foreign = images(other_page, kind)[0]
            assert client.get(foreign).status_code == 403
            assert client.get(foreign.replace(other_path, path)).status_code == 404
            assert client.get(url.replace(path, "")).status_code == 403
            assert client.get(url.replace(path, "/budgets/demo")).status_code == 403
            assert client.get(url + "?workspace=demo").status_code == 403
            assert client.get("http://house.example.test:9443" + url).status_code == 403
            for headers in ({"host": "localhost"}, {"origin": "https://elsewhere.example"},
                            {"sec-fetch-site": "cross-site"}, {"x-forwarded-host": "localhost"}):
                assert client.get(url, headers=headers).status_code == 403
            assert client.post(url, headers=WRITE, json={}).status_code == 405
        for route in ("artwork/south", "artwork/shop-south", "plugins/logos/bank-logos/north",
                      "plugins/plaid/merchant-logos/shop-south", "plugins/logos/settings",
                      "plugins/management", "banks/plaid/connections", "local/v1/status"):
            assert client.get(path + "/api/" + route).status_code in (403, 404)
        for action in ("bank-logo-preview", "logos/settings/actions/flush-cache"):
            assert client.post(path + "/api/plugins/" + action, headers=WRITE,
                               json={"website": "arbitrary.example.org"}).status_code == 404
        assert fetched == other_fetched == []
        assert client.get(images(own_page, "bank")[0]).content == PNG
        assert client.get(images(own_page, "merchant")[0]).content == PNG
        session = client.get("/api/access/status").json()["session"]
        assert client.post("/api/access/sign-out", headers=WRITE, json={"id": session}).json()["current"]
        for kind in ("bank", "merchant"):
            denied = client.get(images(own_page, kind)[0])
            assert denied.status_code == 403 and denied.headers["cache-control"] == "no-store"
        assert fetched == ["north", "shop-north"] and not other_fetched


def test_household_displays_locally_saved_website_but_cannot_configure_it(tmp_path):
    with practice(tmp_path, "north") as (local, client, path, fetched):
        account = path + "/api/accounts/other"
        payload = {"workspace": "personal", "bankWebsite": "practice.example.org"}
        assert local.patch(account, json=payload).status_code == 200
        assert "practice.example.org" in local.get(account + "/settings").text
        assert "bankWebsite" not in client.get(account + "/settings").text
        assert "bankWebsite" not in client.get(path + "/api/workspace").text
        for value in ("arbitrary.example.org", None):
            assert client.patch(account, headers=WRITE, json={**payload, "bankWebsite": value}).status_code == 403
        history = path + "/api/history"
        target = local.get(history).json()["data"]["entries"][0]["id"]
        for snapshot in ("true", "false"):
            assert "practice.example.org" not in client.get(
                history, params={"target": target, "snapshot": snapshot}
            ).text
        audit = client.post(history + "/search", headers=WRITE, json={
            "workspace": "personal", "filters": {"view": "events"},
        })
        assert audit.status_code == 200 and "practice.example.org" not in audit.text
        undo = {"action": "undo", "target": target, "workspace": "personal"}
        preview = local.post(history + "/preview", json=undo).json()
        assert client.post(history + "/preview", headers=WRITE, json=undo).status_code == 403
        assert client.post(history + "/apply", headers=WRITE, json={
            **undo, "revision": preview["revision"], "fingerprint": preview["data"]["fingerprint"],
            "requestId": "fictional-undo",
        }).status_code == 403
        assert client.patch(account, headers=WRITE, json={
            "workspace": "personal", "name": "Updated wallet",
        }).status_code == 200
        page = client.get(path + "/accounts").text
        assert "Updated wallet" in page and "practice.example.org" not in page
        url = images(page.split('data-inline-account="other"')[1], "bank")[0]
        assert client.get(url).content == PNG and fetched == ["website"]
        assert local.patch(account, json={**payload, "bankWebsite": None}).status_code == 200
        assert client.get(url).status_code == 404
        assert url not in client.get(path + "/accounts").text


def test_disabled_household_artwork_keeps_text_and_marks(tmp_path):
    with practice(tmp_path, "north", enabled=False) as (_, client, path, fetched):
        page = client.get(path + REGISTER)
        assert page.status_code == 200
        assert "Practice Shop" in page.text and "Practice wallet" in page.text
        assert "data-transaction-account-mark" in page.text
        assert "data-logo-src" not in page.text and fetched == []


def test_shared_merchant_artwork_rechecks_the_month_that_issued_each_link(tmp_path):
    with practice(tmp_path, "north") as (local, client, path, fetched):
        store = local.app.state.tracked_store
        purchase = dict(id="later", accountId="wallet", date="2026-11-03", merchant="Practice Shop",
                        merchantLogo="shop-north", amount=300, pending=False, source="plaid",
                        inferredTransfer=False, suggestedCategoryId=None, pendingTransactionId=None)
        store.apply_sync("fixture", {"added": [purchase], "modified": [], "removed": []}, "next")
        october = images(client.get(path + REGISTER).text, "merchant")[0]
        november = images(client.get(path + "/transactions/2026-11/usd").text, "merchant")[0]
        assert client.patch(path + "/api/transactions/later", headers=WRITE, json={
            "workspace": "personal", "date": "2026-12-03",
        }).status_code == 200
        assert fetched == []
        assert client.get(october).content == PNG
        assert client.get(november).status_code == 404
        assert fetched == ["shop-north"]
