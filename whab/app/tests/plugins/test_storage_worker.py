"""Real private worker/native receipts; fictional data and temporary homes only."""

import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from whab.domain.errors import StoreError
from whab.plugins import PluginError, StorageContext
from whab.plugins.storage_proxy import StorageWorkerProxy
from whab.plugins.storage_transfer import StorageOperation, canonical_storage_json
from whab.plugins.storage_worker import StorageWorker, storage_error
from whab.plugins.storage_worker_codec import HEADER, decode, encode
from whab.plugins.wire import WireError
from whab.services.ledger import LedgerService


def test_bulk_restore_payload_exceeding_individual_command_limit_survives_wire_round_trip():
    from whab.plugins.storage_transfer import MAX_OPERATION_BYTES, operation_limit

    value = {"files": {"budget.sqlite": "A" * (MAX_OPERATION_BYTES + 4)}, "existing": False}
    payload = canonical_storage_json(value, limit=operation_limit("prepare_budget_files"))
    operation = StorageOperation("fictional-large-restore", str(uuid4()), 0, "personal", "prepare_budget_files", payload)
    restored = decode(encode(operation))
    assert restored.payload == payload and restored.fingerprint == operation.fingerprint
    with pytest.raises(StoreError):
        canonical_storage_json(value)


@pytest.fixture(params=("sqlite", "json"))
def proxy(request, tmp_path):
    context = StorageContext(tmp_path, "sandbox", {})
    backend = StorageWorkerProxy(StorageWorker(request.param), context, tmp_path / "intents")
    yield backend
    backend.close()


def test_backend_is_owned_by_child_and_reopens_same_authority(proxy):
    evidence = proxy.commit_evidence()
    account = proxy.add_account("personal", {"name": "Fictional", "type": "depository", "balance": 12345})
    assert proxy.accounts("personal")[0]["id"] == account
    assert not hasattr(proxy, "db") and not hasattr(proxy, "state")
    assert proxy.worker._process.pid != __import__("os").getpid()
    assert proxy.worker.channel.family == "storage_worker"
    assert proxy.worker._process.stdin.closed and proxy.worker._process.stdout is None
    assert proxy.commit_evidence().authority_epoch == evidence.authority_epoch
    assert proxy.recover() == {"outcome": "unchanged"}
    assert proxy.accounts("personal")[0]["balance"] == 12345


def test_unknown_manual_creation_crosses_worker_with_atomic_name_guard(proxy, tmp_path):
    assert proxy.supports_manual_account_creation() is True
    service = LedgerService(proxy)
    payload = {"name": "Fictional 🏡 貯蓄", "type": "depository", "subtype": "savings",
               "onBudget": False, "currency": "EUR", "balance": 0,
               "balanceUnknown": True, "uniqueName": True}
    revision = service.revision
    response = service.command("add_account", "personal", payload,
        request_id="fictional-empty-register", expected_revision=revision)
    assert service.command("add_account", "personal", payload,
        request_id="fictional-empty-register", expected_revision=revision) == response
    before = proxy.commit_evidence()
    with pytest.raises(StoreError, match="already exists"):
        service.add_account("personal", payload)
    assert proxy.commit_evidence() == before
    row = proxy.accounts("personal")[0]
    assert row["id"] == response["data"] and row["balanceUnknown"] and row["balance"] == 0
    assert proxy.recover() == {"outcome": "unchanged"}
    assert proxy.accounts("personal") == [row] and proxy.transactions("personal") == []
    kind = proxy.worker.plugin_id
    proxy.close()
    replacement = StorageWorkerProxy(StorageWorker(kind), proxy.context, tmp_path / "intents")
    try:
        restarted = LedgerService(replacement)
        assert restarted.command("add_account", "personal", payload,
            request_id="fictional-empty-register", expected_revision=revision) == response
        assert replacement.accounts("personal") == [row]
        assert replacement.commit_evidence() == before
        assert len(replacement.budget_history("personal")["entries"]) == 1
    finally:
        replacement.close()


def test_retained_child_owns_sole_writer_before_absent_receipt_can_prove_noncommit(proxy, tmp_path):
    before = proxy.commit_evidence()
    operation = StorageOperation("not-yet-dispatched", before.authority_epoch, before.generation, "personal", "add_account",
                                 canonical_storage_json({"name": "Fictional pending", "type": "depository", "balance": 1}))
    proxy.intents.begin(operation, before)
    competing = StorageWorker(proxy.worker.plugin_id)
    reader = StorageWorker(proxy.worker.plugin_id)
    try:
        with pytest.raises(PluginError):
            competing.open(proxy.context)
        assert reader.open(replace(proxy.context, read_only=True)) == before
        assert reader.call("operation_receipt", operation.operation_id) is None
        assert proxy.worker.healthy
    finally:
        competing.close()
        reader.close()
    # Reaping the retained writer is a separate required action; an RO reader's
    # absence proof cannot clear its pending intent while that writer is alive.
    proxy.close()
    replacement = StorageWorkerProxy(StorageWorker(proxy.worker.plugin_id), proxy.context, tmp_path / "intents")
    try:
        assert replacement.worker_recovery_required()
        assert replacement.recover() == {"outcome": "not_committed"}
    finally:
        replacement.close()


def test_read_side_child_crash_fences_and_remains_explicitly_recoverable(proxy):
    faults = []
    proxy._on_unknown = faults.append
    proxy.worker._process.kill()
    proxy.worker._process.wait(timeout=5)
    with pytest.raises(PluginError):
        proxy.accounts("personal")
    assert proxy.worker_recovery_required() and faults == [proxy.worker.plugin_id]
    assert proxy.recover() == {"outcome": "unchanged"}
    assert proxy.accounts("personal") == []


def test_authority_control_uncertainty_retains_its_separate_recovery_owner(proxy, monkeypatch):
    faults = []
    proxy._on_unknown = faults.append
    before = proxy.commit_evidence()
    call = proxy.worker.call

    def lose(method, *args, **kwargs):
        result = call(method, *args, **kwargs)
        if method == "set_role":
            raise storage_error(proxy.worker.plugin_id, "storage_write_unknown")
        return result

    monkeypatch.setattr(proxy.worker, "call", lose)
    with pytest.raises(PluginError):
        proxy.set_role("owned-migration", before, "fenced")
    assert proxy.worker_recovery_required() and faults == []
    with pytest.raises(PluginError):
        proxy.recover()
    assert proxy.recover_control(before) == replace(before, role="fenced")
    assert proxy.commit_evidence().role == "fenced"
    proxy.set_role("owned-migration", proxy.commit_evidence(), "primary")
    assert proxy.recover() == {"outcome": "unchanged"}
    assert proxy.commit_evidence() == before


@pytest.mark.parametrize("conflict", ["financial_pending", "changed_generation", "financial_fault"])
def test_authority_control_reopen_never_clears_financial_or_content_uncertainty(proxy, conflict):
    before = proxy.commit_evidence()
    proxy._control_unknown = "set_role"
    if conflict == "financial_pending":
        operation = StorageOperation("pending-financial", before.authority_epoch, before.generation, "personal", "add_account",
                                     canonical_storage_json({"name": "Pending", "type": "depository", "balance": 1}))
        proxy.intents.begin(operation, before)
    elif conflict == "changed_generation":
        before = replace(before, generation=before.generation + 1)
    else:
        proxy._control_unknown = None
    with pytest.raises(PluginError):
        proxy.recover_control(before)
    if conflict != "changed_generation":
        assert proxy.worker.healthy


def test_reopened_native_snapshot_cannot_precede_retained_acknowledged_command(proxy, tmp_path):
    kind, context = proxy.worker.plugin_id, proxy.context
    proxy.close()
    path = context.home / "data" / ("whab-sandbox." + ("sqlite" if kind == "sqlite" else "json"))
    initial = path.read_bytes()
    active = StorageWorkerProxy(StorageWorker(kind), context, tmp_path / "intents")
    active.add_account("personal", {"name": "Acknowledged", "type": "depository", "balance": 77})
    active.close()
    acknowledged = path.read_bytes()
    journal = next((tmp_path / "intents").rglob("storage-intents.json"))
    retained = journal.read_bytes()
    path.write_bytes(initial)
    with pytest.raises(StoreError, match="precedes an acknowledged"):
        StorageWorkerProxy(StorageWorker(kind), context, tmp_path / "intents")
    assert journal.read_bytes() == retained
    path.write_bytes(acknowledged)
    restored = StorageWorkerProxy(StorageWorker(kind), context, tmp_path / "intents")
    try:
        assert restored.accounts("personal")[0]["balance"] == 77
    finally:
        restored.close()


def test_explicit_recovery_never_recreates_a_deleted_native_file(proxy):
    proxy.add_account("personal", {"name": "Acknowledged", "type": "depository", "balance": 5})
    suffix = "sqlite" if proxy.worker.plugin_id == "sqlite" else "json"
    path = proxy.context.home / "data" / ("whab-sandbox." + suffix)
    path.unlink()
    existing = set(path.parent.iterdir())
    with pytest.raises(PluginError):
        proxy.recover()
    assert not path.exists() and set(path.parent.iterdir()) <= existing
    assert proxy.worker_recovery_required()


def test_durable_ledger_replay_survives_host_restart_and_later_writes(proxy, tmp_path):
    ledger = LedgerService(proxy)
    initial = ledger.revision
    first = ledger.command("add_account", "personal", {"name": "Fictional", "type": "depository", "balance": 12},
                           request_id="stable-request", expected_revision=initial)
    second = ledger.command("add_category", "personal", {"name": "Later", "group": "Fictional", "target": 0},
                            request_id="later", expected_revision=ledger.revision)
    kind = proxy.worker.plugin_id
    proxy.close()
    replacement = StorageWorkerProxy(StorageWorker(kind), proxy.context, tmp_path / "intents")
    try:
        reopened = LedgerService(replacement)
        assert reopened.command("add_account", "personal", {"name": "Fictional", "type": "depository", "balance": 12},
                                request_id="stable-request", expected_revision=initial) == first
        assert reopened.revision != first["revision"]
        assert len(replacement.accounts("personal")) == 1
        assert second["data"] in {row["id"] for row in replacement.categories("personal")}
        with pytest.raises(ValueError, match="different"):
            reopened.command("add_account", "personal", {"name": "Changed", "type": "depository", "balance": 12},
                             request_id="stable-request", expected_revision=initial)
    finally:
        replacement.close()


@pytest.mark.parametrize("unknown", [False, True])
def test_lost_mutating_reply_fences_and_explicit_recovery_returns_original(proxy, monkeypatch, unknown):
    ledger = LedgerService(proxy)
    revision = ledger.revision
    call = proxy.worker.call
    payload = {"name": "Fictional", "type": "depository", "balance": 0 if unknown else 10}
    if unknown:
        payload.update(balanceUnknown=True, uniqueName=True)

    def lose(method, *args, **kwargs):
        result = call(method, *args, **kwargs)
        if method == "execute_operation":
            raise storage_error(proxy.worker.plugin_id, "storage_write_unknown")
        return result

    monkeypatch.setattr(proxy.worker, "call", lose)
    with pytest.raises(ValueError, match="unknown"):
        ledger.command("add_account", "personal", payload,
                       request_id="lost", expected_revision=revision)
    assert proxy.uncertain
    with pytest.raises(ValueError):
        proxy.add_category("personal", {"name": "Must wait", "target": 0})
    assert proxy.recover() == {"outcome": "committed"}
    response = ledger.command("add_account", "personal", payload,
                              request_id="lost", expected_revision=revision)
    assert response["data"] == proxy.accounts("personal")[0]["id"]
    assert len(proxy.accounts("personal")) == 1
    assert proxy.accounts("personal")[0].get("balanceUnknown", False) is unknown


def test_pre_execution_lost_reply_requires_explicit_proof_without_repeating(proxy, monkeypatch):
    call = proxy.worker.call

    def lose(method, *args, **kwargs):
        if method == "execute_operation":
            raise storage_error(proxy.worker.plugin_id, "storage_write_unknown")
        return call(method, *args, **kwargs)

    monkeypatch.setattr(proxy.worker, "call", lose)
    with pytest.raises(ValueError):
        proxy.add_account("personal", {"name": "Never sent", "type": "depository", "balance": 99})
    assert proxy.recover() == {"outcome": "not_committed"}
    assert proxy.accounts("personal") == []


def test_rejected_native_validation_clears_intent_without_false_success(proxy):
    before = proxy.commit_evidence()
    with pytest.raises(ValueError):
        proxy.add_account("personal", {"name": "Fictional", "type": "depository", "balance": True})
    assert proxy.commit_evidence() == before
    assert proxy.intents.snapshot()["pending"] is None
    assert not proxy.uncertain


def test_lost_host_receipt_publication_reply_reconciles_committed_result(proxy):
    publications = 0

    def fail_finish(boundary):
        nonlocal publications
        if boundary == "after_directory_fsync":
            publications += 1
            if publications == 2:
                raise OSError("fictional lost host completion reply")

    proxy.intents.store.fault = fail_finish
    with pytest.raises(ValueError, match="unknown"):
        proxy.add_account("personal", {"name": "Payload stays native", "type": "depository", "balance": 123})
    assert proxy.uncertain
    proxy.intents.store.fault = None
    assert proxy.recover() == {"outcome": "committed"}
    assert len(proxy.accounts("personal")) == 1
    assert b"Payload stays native" not in proxy.intents.store.path.read_bytes()


def test_explicit_operation_receipt_replay_checks_fingerprint_before_generation(proxy):
    before = proxy.commit_evidence()
    operation = StorageOperation(str(uuid4()), before.authority_epoch, before.generation, "personal", "add_account",
                                 canonical_storage_json({"name": "Fictional", "type": "depository", "balance": 1}))
    result = proxy.execute_operation(operation)
    assert proxy.execute_operation(operation).replayed
    assert proxy.operation_receipt(operation.operation_id) == result.receipt
    assert len(proxy.accounts("personal")) == 1


@pytest.mark.parametrize("kind", ["sqlite", "json"])
def test_read_only_worker_does_not_contend_with_active_writer(kind, tmp_path):
    context = StorageContext(tmp_path, "sandbox", {})
    writer = StorageWorkerProxy(StorageWorker(kind), context, tmp_path / "intents")
    reader = StorageWorker(kind)
    try:
        assert reader.open(StorageContext(tmp_path, "sandbox", {}, read_only=True)) == writer.commit_evidence()
        assert reader.call("accounts", "personal") == []
        before = writer.commit_evidence()
        command = StorageOperation(str(uuid4()), before.authority_epoch, before.generation, "personal", "add_category",
                                   canonical_storage_json({"name": "Blocked", "target": 0}))
        with pytest.raises(ValueError):
            reader.call("execute_operation", command)
        assert writer.commit_evidence() == before
    finally:
        reader.close()
        writer.close()


def test_storage_codec_retains_binary_and_rejects_untyped_objects():
    value = {"z": b"private ciphertext", "a": (b"receipt", None, True, 123)}
    assert decode(encode(value)) == value
    for unsupported in (Path("/private"), lambda: None, object(), 0.8):
        with pytest.raises((WireError, StoreError)):
            encode(unsupported)
    raw = encode(value)
    with pytest.raises(WireError):
        decode(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(WireError):
        decode(HEADER.pack(b"WHST", 99, 2, 0) + b"[]")


def test_legacy_or_remote_storage_cannot_silently_use_local_worker():
    with pytest.raises(ValueError):
        StorageWorker("client", python=sys.executable)


@pytest.mark.parametrize("changed", ["before", "receipt", "current"])
def test_durable_financial_receipt_cannot_validate_a_nonprimary_authority(proxy, changed):
    from whab.plugins.storage_intents import validate_receipt
    from whab.plugins.storage_transfer import evidence_record, read_evidence

    proxy.add_account("personal", {"name": "Acknowledged primary", "type": "depository", "balance": 9})
    row = proxy.intents.snapshot()["completed"][-1]
    receipt = proxy.operation_receipt(row["operation_id"])
    current = proxy.commit_evidence()
    if changed == "before":
        row["before"] = evidence_record(replace(read_evidence(row["before"]), role="fenced"))
    elif changed == "receipt":
        receipt = replace(receipt, evidence=replace(receipt.evidence, role="fenced"))
    else:
        current = replace(current, role="fenced")
    with pytest.raises(StoreError, match="does not match"):
        validate_receipt(row, receipt, current)


def test_financial_recovery_never_resumes_an_authority_fenced_native_instance(proxy):
    before = proxy.commit_evidence()
    proxy.set_role("explicit-authority-owner", before, "fenced")
    with pytest.raises(PluginError):
        proxy.recover()
    assert proxy.worker_recovery_required()


@pytest.mark.parametrize("kind", ["sqlite", "json"])
@pytest.mark.parametrize("conflict", ["older_generation", "same_generation_other_content"])
def test_preworker_acknowledged_baseline_cannot_regress_during_read_fault_recovery(kind, conflict, tmp_path):
    from whab.plugins import load_plugins
    from whab.plugins.storage import open_storage

    context = StorageContext(tmp_path, "sandbox", {})
    descriptor = load_plugins((kind,), _worker=True).storage_plugin(kind)
    native = open_storage(descriptor, context)
    native.close()
    path = tmp_path / "data" / ("whab-sandbox." + ("sqlite" if kind == "sqlite" else "json"))
    pristine = path.read_bytes()
    native = open_storage(descriptor, context)
    native.add_account("personal", {"name": "Fictional acknowledged before worker", "type": "depository", "balance": 77})
    expected = native.commit_evidence()
    native.close()
    acknowledged = path.read_bytes()
    replacement = pristine
    if conflict == "same_generation_other_content":
        path.write_bytes(pristine)
        other = open_storage(descriptor, context)
        other.add_account("personal", {"name": "Different fictional branch", "type": "depository", "balance": 88})
        assert other.commit_evidence().generation == expected.generation
        other.close()
        replacement = path.read_bytes()
        path.write_bytes(acknowledged)
    backend = StorageWorkerProxy(StorageWorker(kind), context, tmp_path / "intents")
    try:
        assert backend.commit_evidence() == expected
        assert backend.intents.snapshot()["completed"] == []
        backend.worker._process.kill()
        backend.worker._process.wait(timeout=5)
        with pytest.raises(PluginError):
            backend.accounts("personal")
        path.write_bytes(replacement)
        with pytest.raises(PluginError):
            backend.recover()
        assert backend.worker_recovery_required()
        assert path.read_bytes() == replacement
        path.write_bytes(acknowledged)
        assert backend.recover() == {"outcome": "unchanged"}
        assert backend.commit_evidence() == expected
        assert [row["balance"] for row in backend.accounts("personal")] == [77]
    finally:
        backend.close()


def test_history_actor_batch_and_reversal_survive_native_process_and_restart(proxy):
    service = LedgerService(proxy)
    service.command('add_account', 'personal', {'name':'Fictional history', 'type':'depository', 'balance':100},
                    request_id='fictional-history', expected_revision=service.revision,
                    history={'actor':'Codex','actorKind':'agent','batchId':'fictional-batch'})
    entries = service.query('history', 'personal')['data']['entries']
    assert entries[0]['actor'] == 'Codex' and entries[0]['batchId'] == 'fictional-batch'
    preview = service.query('history_preview', 'personal', parameters={'action':'undo','target':'fictional-batch'})
    service.command('history_apply', 'personal', {k:v for k,v in preview['data'].items() if k != 'changes'}, request_id='undo-history', expected_revision=preview['revision'])
    assert proxy.accounts('personal') == []
    assert proxy.budget_history('personal')['total'] == 2
    proxy.close()
    replacement = StorageWorkerProxy(StorageWorker(proxy.worker.plugin_id), proxy.context, proxy.context.home / 'new-intents')
    try:
        assert replacement.budget_history('personal')['total'] == 2
        assert replacement.budget_history('personal', target='fictional-batch')['entries'][0]['actor'] == 'Codex'
    finally:
        replacement.close()


def test_authored_native_refusal_remains_definitive_and_history_readable(proxy):
    service = LedgerService(proxy)
    service.add_account('personal', {'name':'Fictional cash','type':'depository','balance':1000})
    identifier = service.command('add_category','personal',{'name':'Fictional protected','group':'Goals','target':0},
        request_id='protected-child',expected_revision=service.revision)['data']
    start_month = service.query('portable', 'personal')['data']['budgetStartMonth']
    service.command('assign','personal',{'categoryId':identifier,'month':start_month,'assigned':100},
        request_id='zero-row',expected_revision=service.revision)
    before = proxy.commit_evidence()
    with pytest.raises(StoreError, match='1 nonzero monthly assignments.*0 zero-valued'):
        service.command('delete_category','personal',{'categoryId':identifier},request_id='refused-delete',expected_revision=service.revision)
    assert proxy.commit_evidence() == before and not proxy.uncertain
    assert proxy.intents.snapshot()['pending'] is None
    assert service.query('history','personal',parameters={'limit':5})['data']['total'] == 3
    with pytest.raises(StoreError, match='History cursor not found'):
        service.query('history','personal',parameters={'before':'fictional-missing'})
    assert proxy.budget_history('personal',limit=1)['total'] == 3
    assert proxy.category_deletion_status('personal',identifier)['assignments']['nonzeroMonths'] == [start_month]


def test_register_query_and_payee_names_cross_only_supported_storage_workers(proxy, monkeypatch):
    from starlette.datastructures import QueryParams

    from whab.services.ledger import RevisionConflict
    from whab.services.transaction_tags import Selection, TagIndex
    from whab.web.transaction_filters import register_columns

    service = LedgerService(proxy)
    account = service.add_account("personal", {"name": "Practice", "type": "depository", "balance": 10000})
    ids = [service.add_transaction("personal", {
        "accountId": account, "date": "2026-10-04", "merchant": name,
        "amount": amount, "categoryId": None, "note": "Blue",
    }) for name, amount in (("Straße", 100), ("STRASSE", 120), ("Garden", 300))]
    index = TagIndex({"tags": [{"id": "art", "name": "Art"}], "members": {ids[1]: ["art"]}}, {ids[0]}, True)
    options = dict(columns=register_columns(QueryParams("tx_memo=blue&tx_max=-1"), "USD", None, "personal"),
                   tag_index=index, tag_selection=Selection(set(ids)), sort=["tags:asc", "amount:desc"], page_size=1)
    supported = proxy.worker.plugin_id == "sqlite"
    assert hasattr(proxy, "transaction_register_query") == hasattr(proxy, "transaction_payees") == supported
    calls = []
    original = proxy.worker.call

    def record(name, *args, **kwargs):
        calls.append(name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(proxy.worker, "call", record)
    previous = proxy.commit_evidence()
    result = service.transaction_page("personal", None, "USD", **options)
    assert result["transactionPage"]["count"] == 3
    assert [row["id"] for row in result["transactions"]] == [ids[1]]
    assert service.transaction_payees("personal", None, "USD") == ["Garden", "STRASSE", "Straße"]
    assert previous == proxy.commit_evidence()
    if supported:
        assert {"transaction_register_query", "transaction_payees"} <= set(calls)
        assert {"transactions", "transaction_register", "transaction_register_filtered"}.isdisjoint(calls)
    revision = result["transactionPage"]["revision"]
    service.edit_transaction("personal", ids[1], note="Changed")
    after = service.transaction_page("personal", None, "USD", **options)
    assert after["transactionPage"]["count"] == 2 and after["transactionPage"]["revision"] != revision
    assert after["transactions"][0]["id"] == ids[0]
    with pytest.raises(RevisionConflict):
        service.command("edit_transaction", "personal", {"transactionId": ids[1], "note": "Stale"},
                        request_id="stale-register", expected_revision=revision)


def test_exact_category_report_uses_one_supported_worker_read_and_keeps_saved_edits(proxy, monkeypatch):
    from whab.services.transaction_tags import Selection

    ledger = LedgerService(proxy)
    account = ledger.add_account("personal", {"name": "Practice", "type": "depository", "balance": 0})
    tx = ledger.add_transaction("personal", {"accountId": account, "amount": 480, "categoryId": None,
                                             "merchant": "Market", "date": "2040-02-29"})
    ledger.add_transaction("personal", {"accountId": account, "amount": 160, "categoryId": None,
                                        "merchant": "Test", "date": "2040-02-28"})
    calls = []
    original = proxy.worker.call

    def record(name, *args, **kwargs):
        calls.append(name)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(proxy.worker, "call", record)

    def report():
        return ledger.insight_spending("personal", "2040-02", "2040-02", "USD", account_ids=[account],
                                       include_off_budget=True, tag_selection=Selection({tx}),
                                       date_bounds=("2040-02-27", "2040-02-29"))[0].uncategorized_cents

    previous = proxy.commit_evidence()
    calls.clear()
    assert report() == 480
    if proxy.worker.plugin_id == "sqlite":
        assert calls == ["category_spending_totals"]
    else:
        assert "category_spending_totals" not in calls
    assert previous == proxy.commit_evidence()
    ledger.edit_transaction("personal", tx, details={"amount": 250})
    assert report() == 250
