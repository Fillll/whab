"""Model-free subscription workflows, persistence and public mutation guarantees."""

import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from whab_plugin_subscriptions.api import Subscriptions, install_ai, scope
from whab_plugin_subscriptions.engine import Engine, configuration
from whab_plugin_subscriptions.plugin import plugin
from whab_plugin_web.plugin import plugin as web

from whab.app import create_app
from whab.config import Settings
from whab.plugins import InterfaceContext, PluginRegistry, StoreError


@pytest.fixture
def app(store, tmp_path):
    settings = Settings(tmp_path, 5173, "sandbox", "", "", "", False, "", "", ())
    return create_app(store=store, settings=settings, plugins=PluginRegistry((web, plugin)))


def payment(store, **values):
    account = store.add_account("personal", {"name": "Fictional account", "type": "depository", "balance": 10000})
    return store.add_transaction("personal", {"accountId": account, "date": "2026-10-15",
        "merchant": "Fictional plan", "amount": 1200, "categoryId": None, **values})


def test_subscriptions_need_no_budget_export(app, store, monkeypatch):
    """A budget may be readable even when it cannot be serialized for transfer."""
    identifier = payment(store, date="2024-02-14")
    service = app.state.ledger_service
    path = "/api/plugin-settings/subscriptions"
    body = {"workspace": "personal", "month": "2024-02", "currency": "USD", "action": "insight"}

    def unavailable(*args, **kwargs):
        raise StoreError("Invalid or unsupported local storage transfer records.")

    monkeypatch.setattr(store, "export_budget", unavailable)
    with TestClient(app, base_url="https://127.0.0.1:5173") as client:
        with monkeypatch.context() as empty:
            empty.setattr(store, "transactions", unavailable)
            preview = client.post(path, json={**body, "preview": True})
            assert preview.status_code == 200
            assert preview.json()["revision"] == service.revision
            assert preview.json()["data"]["estimatedMonthly"] == 0
            assert [row["amount"] for row in preview.json()["data"]["months"]] == [0] * 6
        row = client.post(path, json={**body, "action": "status"}).json()["transactions"][0]
        saved = client.post(path, json={**body, "action": "override", "transactionId": identifier,
            "fingerprint": row["fingerprint"], "decision": {"isSubscription": True, "cadence": "monthly", "score": 1}})
        assert saved.status_code == 200
        preview = client.post(path, json={**body, "preview": True}).json()
        detail = client.post(path, json={**body, "filters": {"payee": ["Fictional plan"]}}).json()
        assert preview["revision"] == detail["revision"] == service.revision
        assert preview["data"]["estimatedMonthly"] == detail["data"]["actualMonth"] == 1200
        assert preview["data"]["months"] == detail["data"]["months"][-6:]
        assert detail["data"]["byPayee"][0]["name"] == "Fictional plan"


def test_manual_http_and_feature_commands_preserve_ledger_and_reuse_new_payments(app, store):
    identifier = payment(store)
    client = TestClient(app, base_url="https://127.0.0.1:5173")
    body = {"workspace": "personal", "month": "2026-10", "currency": "USD", "action": "status"}
    path = "/api/plugin-settings/subscriptions"
    with client:
        status = client.post(path, json=body).json()
        assert status["classificationMode"] == "manual" and not status["aiAvailable"]
        assert client.post(path, json={**body, "action": "job"}).json() == {"status": "idle"}
        for action in ("configure", "classify", "start", "stop"):
            assert client.post(path, json={**body, "action": action}).status_code == 400
        assert client.post(path, json={**body, "action": "set-mode", "mode": "ai"}).status_code == 400
        assert client.post(path, json={**body, "action": "set-mode", "mode": "manual"}).status_code == 200
        row = status["transactions"][0]
        assert client.post(path, json={**body, "action": "override", "transactionId": identifier,
            "fingerprint": row["fingerprint"], "decision": {}}).status_code == 400
        service = app.state.ledger_service
        feature = {"pluginId": "subscriptions", "action": "report", "parameters": {"month": "2026-10", "currency": "USD"}}
        read = service.query("feature", "personal", parameters=feature)
        assert "config" not in read["data"]
        assert service.query("features", "personal")["data"]["subscriptions"]["commands"] == ["set_label"]
        before = store.export_budget()
        payload = {"pluginId": "subscriptions", "action": "set_label", "parameters": {
            "transactionId": identifier, "fingerprint": row["fingerprint"], "isSubscription": True, "cadence": "monthly"}}
        result = service.command("feature", "personal", payload, request_id="label-one", expected_revision=read["revision"])
        assert result["data"]["saved"]
        insight = {**body, "action": "insight"}
        view = client.post(path, json=insight).json()
        assert view["revision"] == result["revision"]
        assert view["data"]["estimatedMonthly"] == 1200
        assert client.post(path, json={**insight, "workspace": "demo"}).json()["data"]["activePlans"] == 0
        assert client.post(path, json={**insight, "currency": "JPY"}).json()["data"]["currencyMinorUnits"] == 0
        assert client.post(path, json={**insight, "filters": {"payee": []}}).json()["data"]["actualMonth"] == 0
        assert client.post(path, json={**insight, "preview": True, "filters": {"payee": []}}).status_code == 400
        assert client.post(path, json={**insight, "filters": {"unknown": []}}).status_code == 400
        assert service.command("feature", "personal", payload, request_id="label-one", expected_revision=read["revision"]) == result
        assert store.export_budget() == before
        assert client.post(path, json=body).json()["estimatedMonthly"] == 1200
        old = store.transactions("personal")[0]
        store.add_transaction("personal", {"accountId": old["accountId"], "date": "2026-11-15",
            "merchant": old["merchant"], "amount": 1200, "categoryId": None})
        report = service.query("feature", "personal", parameters={**feature, "parameters": {"month": "2026-11", "currency": "USD"}})["data"]
        assert all(row["status"] == "subscription" for row in report["transactions"])
        assert all(row["source"] == "manual" for row in report["transactions"])
        assert service.query("feature", "demo", parameters=feature)["data"]["estimatedMonthly"] == 0
        # The compatibility UI route uses the same explicit mutation semantics.
        assert client.post(path, json={**body, "action": "override", "transactionId": identifier,
            "fingerprint": row["fingerprint"], "decision": {"isSubscription": False, "cadence": "unknown", "score": 1}}).status_code == 200


@pytest.mark.parametrize("value", [{}, {"month": "bad", "currency": "USD"}, {"month": "2026-13", "currency": "USD"}, {"month": "2026-10", "currency": "usd"}])
def test_report_scope_validation(value):
    with pytest.raises(StoreError):
        scope(value)


def test_public_validation_absent_context_and_preserved_legacy_configuration(app):
    service = app.state.ledger_service
    feature = service.feature_adapter("subscriptions")
    for params in ({}, {"month": "2026-10", "currency": "USD", "extra": True}):
        with pytest.raises(StoreError):
            feature.query("personal", "report", params)
    with pytest.raises(StoreError):
        feature.command("personal", "set_label", {})
    with pytest.raises(StoreError):
        configuration({})
    detached = Subscriptions(InterfaceContext(type(service)(object()), {}, "sandbox", "other"))
    with pytest.raises(StoreError):
        detached.budget("personal")
    install_ai(service, lambda context: object())
    with pytest.raises(StoreError):
        install_ai(service, lambda context: object())
    # The public collaboration context retains the base namespace, never secrets.
    assert feature.context.budget is not None


def test_ai_packages_cannot_be_imported_by_model_free_plugins():
    code = '''
import importlib.abc, sys
class BlockAI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("whab_plugin_ai", "whab_plugin_llm", "whab_plugin_subscriptions_ai", "sklearn")):
            raise RuntimeError("AI import forbidden")
sys.meta_path.insert(0, BlockAI())
from whab.plugins import load_plugins
registry = load_plugins(("sqlite", "web", "subscriptions", "cli", "server"))
assert {p.id for p in registry.descriptors()} == {"sqlite", "web", "subscriptions", "cli", "server"}
'''
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_mode_and_saved_file_errors_are_authored(app):
    feature = app.state.ledger_service.feature_adapter("subscriptions")
    feature.budget("personal").write_file("classification-mode.json", b"invalid")
    with TestClient(app, base_url="https://127.0.0.1:5173") as client:
        response = client.post("/api/plugin-settings/subscriptions", json={"workspace": "personal", "month": "2026-10", "currency": "USD", "action": "status"})
        assert response.status_code == 400
    feature.budget("personal").write_file("subscriptions.json", json.dumps({"version": 1, "config": {}, "labels": {}}).encode())
    with pytest.raises(StoreError):
        Engine(feature.budget("personal"))


def test_opening_classification_excludes_saved_subscription_labels_without_erasing_them(app, store):
    identifier = payment(store)
    feature = app.state.ledger_service.feature_adapter('subscriptions')
    _, rows = feature.snapshot('personal')
    from whab_plugin_subscriptions.api import fingerprint
    feature.command('personal', 'set_label', {'transactionId': identifier, 'fingerprint': fingerprint(rows[0]),
                                            'isSubscription': True, 'cadence': 'monthly'})
    saved = feature.budget('personal').read_file('subscriptions.json')
    category = store.add_category('personal', {'name': 'Not a payment', 'group': 'Technical', 'kind': 'opening_balance'})
    store.edit_transaction('personal', identifier, category)
    report = feature.query('personal', 'report', {'month': '2026-10', 'currency': 'USD'})
    assert report['transactions'][0]['status'] == 'excluded'
    assert report['estimatedMonthly'] == report['actualMonth'] == report['unclassified'] == 0
    _, rows = feature.snapshot('personal')
    assert rows[0]['categoryKind'] == 'opening_balance'
    with pytest.raises(StoreError, match='posted expense'):
        feature.command('personal', 'set_label', {'transactionId': identifier, 'fingerprint': fingerprint(rows[0]),
                                                'isSubscription': True, 'cadence': 'monthly'})
    assert feature.budget('personal').read_file('subscriptions.json') == saved


def test_tag_edits_preserve_category_and_report_the_same_payments(app, store):
    first = payment(store)
    second = payment(store, merchant="Fictional A")
    invalid = payment(store, amount=-450)
    service = app.state.ledger_service
    with TestClient(app, base_url="https://127.0.0.1:5173") as client:
        def tags(action, code=200, **fields):
            result = client.post("/api/transaction-tags", json={"workspace": "personal", "action": action, **fields})
            assert result.status_code == code, result.text[:250]
            return result.json()

        assert tags("list")["subscriptionAvailable"]
        assert not service.tags.index("personal").subscriptions
        tags("create", name="Work", color="#AABBCC")
        changes = dict(transactionIds=[first, second], tags=["Subscription", "Work"], agent="Codex", cadence="monthly")
        preview = tags("assign", dryRun=True, **changes)
        assert len(preview["data"]) == 4 and tags("history")["data"] == []
        assert len(tags("assign", expectedRevision=preview["revision"], **changes)["data"]) == 4
        assert service.tags.index("personal").subscriptions == {first, second}
        audit = service.query("history", "personal", parameters={"audit":{"field":"subscription", "transaction":first}})["data"]
        assert audit["total"] == 1 and audit["summary"]["tagsAssigned"] == 2
        assert audit["events"][0]["actor"]["name"] == "Codex"
        assert any(part["field"] == "subscription" and part["after"]["cadence"] == "monthly"
                   for part in audit["events"][0]["changes"])
        assert all(event["actor"]["name"] == "Codex" for event in tags("history")["data"])
        entry = {"workspace": "personal", "month": "2026-10", "currency": "USD", "action": "status"}
        result = client.post("/api/plugin-settings/subscriptions", json=entry).json()
        row = next(row for row in result["transactions"] if row["id"] == first)
        assert row["status"] == "subscription" and row["cadence"] == "monthly"

        def report(**filters):
            return client.post("/api/plugin-settings/subscriptions",
                json={**entry, "action": "insight", "tags": filters}).json()["data"]["actualMonth"]

        assert report(tag=["Work"]) == 2400
        assert report(untagged=["1"]) == 0
        assert report(exclude_tag=["Subscription"]) == 0
        tags("remove", transactionIds=[first], tags=["Subscription"])
        assert report(tag=["Work"]) == 1200
        engine = service.feature_adapter("subscriptions")
        assert service.tags.index("personal").subscriptions == {second}
        assert service.tags.index("personal").subscriptions == {second}
        assert tags("history", transactionIds=[first])["data"][0]["actor"]["kind"] == "user"
        tags("assign", 400, transactionIds=[first, invalid], tags=["Subscription"])
        with pytest.raises(StoreError, match="billing"):
            engine.transaction_tags("personal", ids=[first], adding=True, cadence="impossible")
        from unittest.mock import Mock
        engine.ai = Mock()
        engine.transaction_tags("personal", ids=[first], adding=True)
        engine.ai.require_idle.assert_called_once_with("personal")
        engine.ai = None
        assert client.post("/api/plugin-settings/subscriptions", json={**entry, "action": "override",
            "transactionId": first, "fingerprint": row["fingerprint"],
            "decision": {"isSubscription": True, "cadence": "annual", "score": 1}}).status_code == 200
        assert service.tags.index("personal").subscriptions == {first, second}
        tags("remove", transactionIds=[first, second], tags=["subscription", "work"])
        assert not service.tags.index("personal").subscriptions


def test_tag_edits_are_scoped_to_selected_payments(app, store):
    from whab_plugin_subscriptions.api import fingerprint

    identifier = payment(store)
    feature = app.state.ledger_service.feature_adapter("subscriptions")
    _, rows = feature.snapshot("personal")
    peer = payment(store, accountId=rows[0]["accountId"], date="2026-09-15")
    actor = {"kind": "agent", "name": "Codex"}
    feature.transaction_tags("personal", ids=[identifier], adding=True, actor=actor, save=True)
    history = feature.transaction_tags("personal", history=True)
    assert feature.transaction_tags("personal", ids=[identifier], adding=True, actor=actor, save=True) == []
    assert feature.transaction_tags("personal", history=True) == history
    assert feature.transaction_tags("personal") == [identifier]
    feature.command("personal", "set_label", {
        "transactionId": identifier, "fingerprint": fingerprint(rows[0]),
        "isSubscription": True, "cadence": "monthly"})
    assert set(feature.transaction_tags("personal")) == {identifier, peer}
    feature.transaction_tags("personal", ids=[peer], adding=False, actor=actor, save=True)
    assert feature.transaction_tags("personal") == [identifier]
    assert feature.transaction_tags("personal", history=True)[-1]["action"] == "remove"
