"""Audit acceptance. All names and records are invented, in temporary ledgers."""

from contextlib import closing
from copy import deepcopy
from uuid import uuid4

import pytest

from whab.domain.attribution import interface
from whab.domain.errors import StoreError
from whab.domain.history import validate_history
from whab.services.ledger import LedgerService


@pytest.fixture(params=["sqlite", "json"])
def storage(request, tmp_path):
    if request.param == "sqlite":
        from whab_plugin_sqlite import Store
    else:
        from whab_plugin_json import Store
    path = tmp_path / ("fictional." + request.param)
    backend = Store(path, month="2026-01")
    yield backend, Store, path
    backend.close()


def query(service, **values):
    return service.query("history", "personal", parameters={"audit": values})["data"]


def write(service, tx, payload, actor="Codex", sid="blue", **info):
    history = {"actor": actor, "actorKind": "agent", "sessionId": sid,
               "sessionName": "Same name", "instanceId": "worker-1", "parentSessionId": "parent",
               "reason": "Checked fixture", **info}
    kwargs = dict(request_id=str(uuid4()), expected_revision=service.revision, history=history)
    values = {"transactionId": tx, **payload}
    with interface.set("cli"):
        response = service.command("edit_transaction", "personal", values, **kwargs)
        assert service.command("edit_transaction", "personal", values, **kwargs) == response


def create(service):
    account = service.add_account("personal", {"name": "Fictional", "type": "depository", "balance": 9000})
    return [service.add_transaction("personal", {"accountId": account, "date": "2026-01-10",
            "merchant": f"Toy shop {n}", "amount": 1234+n, "categoryId": None}) for n in range(2)]


def test_transaction_to_session_and_restart(storage):
    backend, factory, path = storage
    service = LedgerService(backend)
    assert query(service)["total"] == 0
    tx, second = create(service)
    original = deepcopy(backend.export_budget("personal")["history"]["entries"])
    write(service, tx, {"categoryId": "groceries", "categoryAgent": "Codex", "note": "One"}, batchId="a")
    write(service, second, {"note": "Two"}, batchId="b")
    write(service, second, {"note": "Two"})  # idempotent
    write(service, tx, {"note": "Three"}, sid="red")
    write(service, tx, {"note": "Four"}, actor="Other", sid="red")
    with interface.set("web"):
        service.edit_transaction("personal", tx, category_id="dining")
    timeline = query(service, view="transaction", transaction=tx, field="category")
    assert len(timeline["events"]) == 2
    latest, first = timeline["events"]
    assert latest["actor"]["interface"] == "web"
    assert latest["actor"]["identitySource"] == "generic"
    assert first["session"]["id"] == "blue" and first["session"]["parentId"] == "parent"
    assert first["actor"]["interface"] == "cli" and first["reason"] == "Checked fixture"
    assert first["actor"]["identitySource"] == "declared"
    assert timeline["transaction"]["original"]["amount"] == 1234
    assert timeline["transaction"]["current"].get("categoryAgent") is None
    assert timeline["transaction"]["latest"]["memo"]["actor"]["name"] == "Other"
    assert query(service, view="show", eventId=first["eventId"])["events"] == [first]
    assert query(service, view="transaction", transaction=tx, original=True)["transaction"]["originalAvailable"]
    params = dict(view="session", sessionId="blue", agent="Codex", limit=1)
    page = query(service, **params)
    assert page["summary"]["transactions"] == 2 and page["summary"]["memoChanges"] == 2
    assert query(service, **params, before=page["next"])["events"] == [first]
    assert query(service, **params, batchId="a", payee="toy", category="Groceries", account="fictional",
                 actorType="agent", interface="cli", search="checked", since="2001-01-01", until="2199-01-01")["total"] == 1
    assert "events" not in query(service, **params, summary=True)
    assert query(service, view="sessions", agent="Codex")["total"] == 2
    with pytest.raises(StoreError, match="multiple agents"):
        query(service, view="session", sessionId="red")
    assert not service.query("history", "demo", parameters={"audit": {"view": "sessions"}})["data"]["sessions"]
    saved = backend.export_budget("personal")["history"]
    assert validate_history(saved)["entries"][:len(original)] == original
    bad = deepcopy(saved)
    bad["entries"][-2]["origin"]["sessionId"] = "wrong"
    with pytest.raises(StoreError, match="checksum"):
        validate_history(bad)
    backend.close()
    reopened = factory(path, month="2026-01")
    try:
        assert query(LedgerService(reopened), **params) == page
        assert reopened.export_budget("personal")["history"] == saved
    finally:
        reopened.close()


def test_legacy_missing_original_and_reversal(storage):
    backend, _, _ = storage
    service = LedgerService(backend)
    tx, _ = create(service)
    with backend.history_scope({"actor": "User", "actorKind": "user", "operation": "edit_transaction"}):
        backend.edit_transaction("personal", tx, note="Before")
    entry = query(service, transaction=tx)["events"][0]
    assert entry["session"] is None and entry["actor"]["interface"] is None
    for action in ["undo", "redo", "restore"]:
        preview = service.query("history_preview", "personal", parameters={"action": action,
            "target": entry["entryId"] if action != "restore" else "baseline"})
        service.command("history_apply", "personal", {k: v for k, v in preview["data"].items() if k != "changes"},
                        request_id=str(uuid4()), expected_revision=preview["revision"])
        assert query(service, transaction=tx)["events"][0]["action"] == action
    assert query(service, transaction=tx, view="transaction")["transaction"]["current"] is None
    for invalid in ({"view": "session"}, {"field": []}, {"before": "invalid"}, {"transaction": "never", "view": "transaction"},
                    {"limit": 101}, {"since": "invalid"}, {"since": "2027-01-01", "until": "2026-12-31"}):
        with pytest.raises(StoreError):
            query(service, **invalid)


def test_invalid_metadata_cannot_write_or_claim_identities(storage):
    service = LedgerService(storage[0])
    tx, _ = create(service)
    for invalid in ({"sessionId": "x"}, {"sessionName": "x", "actorKind": "agent"}, {"actor": "Fictional"},
                    {"origin": {"interface": "bank"}}, {"actorKind": "provider"}, {"reason": "line\nbreak"},
                    {"reason": "x"*501}, {"prompt": "hidden"}, {"accessToken": "fictional"}):
        with pytest.raises(StoreError):
            service.command("edit_transaction", "personal", {"transactionId": tx, "note": "bad"},
                            request_id=str(uuid4()), expected_revision=service.revision, history=invalid)
    assert query(service, transaction=tx)["total"] == 1


def test_native_projection_legacy_encoding_and_checksum(storage):
    import json

    from whab.domain.history import encode_history, read_history

    backend, _, _ = storage
    service = LedgerService(backend)
    create(service)
    original = backend.export_budget("personal")["history"]
    assert read_history(json.dumps(original)) == original
    assert read_history(json.dumps(original, separators=(",", ":"))) == original
    assert read_history(encode_history(original)) == original
    original["baseline"]["budgetStartMonth"] = "1950-01"
    with pytest.raises(StoreError, match="inconsistent"):
        read_history(encode_history(original))


def test_untouched_transaction_in_legacy_baseline(storage):
    backend, factory, path = storage
    service = LedgerService(backend)
    tx, second = create(service)
    data = backend.export_budget("personal")
    del data["history"]
    with closing(factory(path.parent / ("old-" + path.name), month="2026-01")) as legacy:
        legacy.restore_budget("personal", data)
        values = query(LedgerService(legacy), view="transaction", transaction=tx)["transaction"]
        assert not values["originalAvailable"] and values["current"]["amount"] == 1234
        legacy.edit_transaction("personal", second, note="Changed")
    with closing(factory(path.parent / ("old-" + path.name), month="2026-01")) as reopened:
        result = query(LedgerService(reopened), view="transaction", transaction=tx)
        assert result["transaction"]["earliestKnown"]["amount"] == 1234 and result["total"] == 0
