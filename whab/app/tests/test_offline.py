"""Synthetic offline migration fixtures. Never initialize a service or provider."""

import json
import os
import secrets
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from whab_plugin_sqlite import Store

from tests.receipt_images import png
from whab.budgets.session import BudgetSession
from whab.hosting import process_lock
from whab.offline import identities, runtime
from whab.offline.archive import Refused, inventory, save
from whab.plugins import StorageContext, effect_store
from whab.plugins.bank_continuations import BankContinuations, ContinuationScope
from whab.plugins.bank_crypto import BankCipher
from whab.plugins.storage_worker import _writer_owner
from whab.plugins.ui_selection import UISelectionStore
from whab.services.bank_connections import BankConnections
from whab.services.bank_profiles import BankProfiles

VOLUME = "darwin-volume-uuid:" + "3" * 32


def filesystem(monkeypatch, volume):
    for module in (identities, effect_store):
        monkeypatch.setattr(module, "filesystem_identity", lambda fd: volume)


def ledger(home, identifier="default"):
    directory = home / "data"
    directory.mkdir(mode=0o700, exist_ok=True, parents=True)
    return Store(
        directory / "whab-sandbox.sqlite",
        budget_id=identifier,
        environment="sandbox",
        month="2026-10",
    )


@pytest.fixture
def stopped(tmp_path, monkeypatch, request):
    if getattr(request, "param", True):
        filesystem(monkeypatch, VOLUME)
    tmp_path.chmod(0o700)
    home = tmp_path / "fictional"
    home.mkdir(mode=0o700)
    key = secrets.token_hex(32)
    save(home / ".env", f"TOKEN_ENCRYPTION_KEY={key}\nWHAB_ENV=sandbox\nWHAB_UI=web\n".encode())
    save(tmp_path / "transfer-key", os.urandom(32))
    save(home / "plugins.json", b'{"version":1,"plugins":[]}')
    UISelectionStore(home, "default", "sandbox", "web").close()
    with (
        _writer_owner(StorageContext(home, "sandbox", {}), "sqlite"),
        closing(ledger(home)) as store,
    ):
        store.add_account("personal", {"name": "Practice", "type": "depository", "balance": 45600})
    return home


def action(home, op="export", token=None, include=()):
    return runtime.transfer(
        op,
        home,
        "sandbox",
        home.parent / "transfer-key",
        home.parent / "bundle" if op != "verify" else None,
        apply=token,
        include=include,
    )


def apply(home, op="export", include=()):
    fingerprint = action(home, op, include=include)["fingerprint"]
    return action(home, op, fingerprint, include=include)


def test_roundtrip(stopped, monkeypatch):
    home = stopped
    cipher = BankCipher((home / ".env").read_text().splitlines()[0].split("=")[1])
    registry = BankConnections(home, "sandbox", cipher)
    profiles = BankProfiles(registry, "plaid", "default", ("client",), {})
    profiles.save("practice", {"client": "fictional"})
    principal = profiles.principal({"client": "fictional"})
    item = {
        "id": "synthetic",
        "storedIdentity": "synthetic",
        "institutionName": "Fixture",
        "token": cipher.encrypt_token("illustrative", "synthetic"),
        "status": "connected",
    }
    registry.register("plaid", item, "default", profile_id="practice", profile_principal=principal)
    with closing(ledger(home)) as db:
        db.save_item(item["id"], registry.reference("plaid", item["id"]), "Fixture")
    scope = ContinuationScope("default", "sandbox", "plaid", 1)

    def continuations(root):
        return BankContinuations(
            root / "plugin-workers/bank-continuations/sandbox/plaid",
            "default",
            "sandbox",
            "plaid",
            seal=cipher.seal,
            open=cipher.open,
        )

    queue = continuations(home)
    pending = queue.begin(scope, "link", secret=b"fictional only")
    queue.close()
    save(home / "plugin-workers/bank-sync-policy-sandbox.json", b'{"plaid":10800}')
    saved = []
    index = []
    for idx in range(2):
        session = BudgetSession.create(home, "sandbox", f"Practice {idx}", ("extra",))
        with closing(ledger(session.storage_home, session.id)) as db:
            session.bind(db)
            account = db.add_account(
                "personal", {"name": "Wallet", "type": "depository", "balance": 50000}
            )
            tx = db.add_transaction(
                "personal",
                {
                    "accountId": account,
                    "date": "2026-10-02",
                    "merchant": "Fixture",
                    "amount": 125,
                    "categoryId": "groceries",
                },
            )
            db.save_receipt("personal", tx, png())
            registry.register(
                "plaid", item, session.id, profile_id="practice", profile_principal=principal
            )
            db.save_item(item["id"], registry.reference("plaid", item["id"]), "Fixture")
            db.apply_sync(item["id"], {"added": [], "removed": [], "modified": []}, f"cursor-{idx}")
            session.write_file("extra", "sample.bin", b"preserved")
            session.checkpoint()
            db.edit_transaction("personal", tx, note="Recorded")
            session.checkpoint()
            saved.append(
                (session.id, tx, db.export_budget(), db.get_item(item["id"]), db.commit_evidence())
            )
            index.append({"id": session.id, "path": str(session.path), "name": session.name})
    save(home / "budgets/index-sandbox.json", json.dumps(index).encode())
    before = inventory(home)
    export = apply(home)
    assert inventory(home) == before and export["ledgers"] == 3
    raw = (home.parent / "bundle").read_bytes()
    assert b"Practice" not in raw and b"TOKEN_ENCRYPTION_KEY" not in raw
    filesystem(monkeypatch, None)
    target = home.parent / "linux"
    preview = action(target, "restore")
    assert not target.exists()
    result = action(target, "restore", preview["fingerprint"])
    assert result == action(target, "verify") == action(target, "restore", preview["fingerprint"])
    assert inventory(home) == before
    for name in (
        "plugins.json",
        "plugin-workers/bank-sync-policy-sandbox.json",
        "plugin-workers/bank-connections/sandbox/connections.json",
    ):
        assert (home / name).read_bytes() == (target / name).read_bytes()
    for name in (
        "visual-ui/visual-selection.json",
        "plugin-workers/native-storage/sqlite/sandbox/storage-writer.json",
    ):
        original = json.loads((home / name).read_bytes())
        current = json.loads((target / name).read_bytes())
        assert original["format"] == 2 and current["format"] == 1
        assert current["body"] == original["body"] and current["revision"] == original["revision"]
    queue = continuations(target)
    assert queue.secret(scope, pending.identifier) == b"fictional only"
    queue.close()
    connections = BankConnections(target, "sandbox", cipher)
    assert BankProfiles(connections, "plaid", "default", ("client",), {}).config("practice") == {
        "client": "fictional"
    }
    with _writer_owner(StorageContext(target, "sandbox", {}), "sqlite"):
        pass
    for row, (identifier, tx, budget, bank, evidence) in zip(
        json.loads((target / "budgets/index-sandbox.json").read_bytes()), saved, strict=True
    ):
        assert Path(row["path"]).is_relative_to(target)
        assert connections.access("plaid", "synthetic", identifier) == "illustrative"
        for _ in range(2):
            session = BudgetSession.open(target, "sandbox", row["path"])
            with closing(ledger(session.storage_home, identifier)) as db:
                session.bind(db)
                assert db.export_budget() == budget and db.get_receipt("personal", tx) == png()
                assert db.get_item(item["id"]) == bank and db.commit_evidence() == evidence
                assert session.read_file("extra", "sample.bin") == b"preserved"
    (home.parent / "bundle").rename(home.parent / "first")
    apply(target)
    filesystem(monkeypatch, VOLUME)
    assert apply(home.parent / "replacement", "restore")["ledgers"] == 3


def test_refuse_locked_changed_and_unsafe(stopped):
    for path in (
        "run/sandbox/host.lock",
        "visual-ui/visual-selection.json.lock",
        "plugin-workers/native-storage/sqlite/sandbox/storage-writer.json.lock",
    ):
        with process_lock(stopped / path), pytest.raises((Refused, BlockingIOError, ValueError)):
            action(stopped)
    token = action(stopped)["fingerprint"]
    save(stopped / "note", b"changed")
    with pytest.raises(Refused, match="stale_preview"):
        action(stopped, token=token)
    (stopped / "redirect").symlink_to(stopped / ".env")
    with pytest.raises(Refused):
        action(stopped)
    (stopped / "redirect").unlink()
    path = stopped / "visual-ui/visual-selection.json.lock"
    old = path.with_suffix(".old")
    path.rename(old)
    save(path, old.read_bytes())
    with pytest.raises(Refused, match="journal_identity"):
        action(stopped)


def test_interruption_and_tamper(stopped, monkeypatch):
    apply(stopped)
    dest = stopped.parent / "new-home"
    token = action(dest, "restore")["fingerprint"]
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "publish", lambda *_: (_ for _ in ()).throw(OSError()))
        with pytest.raises(OSError):
            action(dest, "restore", token)
        assert not dest.exists()
    assert action(dest, "restore", token)["status"] == "verified"
    save(dest / "do-not-overwrite", b"new work")
    with pytest.raises(Refused, match="changed"):
        action(dest, "restore", token)
    assert (dest / "do-not-overwrite").read_bytes() == b"new work"
    archive = stopped.parent / "bundle"
    save(archive, archive.read_bytes()[:-1] + bytes([archive.read_bytes()[-1] ^ 1]))
    with pytest.raises(InvalidTag):
        action(stopped.parent / "other", "restore")
    assert not (stopped.parent / "other").exists()


@pytest.mark.parametrize("stopped", [False], indirect=True)
def test_cli_is_offline_and_private(stopped):
    command = [
        sys.executable,
        "-I",
        "-m",
        "whab",
        "offline",
        "export",
        "--home",
        str(stopped),
        "--environment",
        "sandbox",
        "--key-file",
        str(stopped.parent / "transfer-key"),
        "--archive",
        str(stopped.parent / "bundle"),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["status"] == "preview"
    assert not (stopped / "run/sandbox/host.json").exists()
    save(stopped / ".env", b"TOKEN_ENCRYPTION_KEY=do-not-output\n")
    result = subprocess.run(command, capture_output=True, text=True)
    assert (
        result.returncode != 0
        and "do-not-output" not in result.stderr
        and "Traceback" not in result.stderr
    )


def test_budget_outside_home_requires_specific_opt_in(stopped):
    path = stopped.parent / "travel.whab"
    session = BudgetSession.create(stopped, "sandbox", "Travel", path=path)
    with closing(ledger(session.storage_home, session.id)) as store:
        session.bind(store)
        session.checkpoint()
        session.add_copy("Other", str(session.storage_home / "another.whab"))
        session.checkpoint()
    save(
        stopped / "budgets/index-sandbox.json",
        json.dumps([{"id": session.id, "name": "Travel", "path": str(path)}]).encode(),
    )
    with pytest.raises(Refused, match="external_budget_needs_consent"):
        action(stopped)
    apply(stopped, include=(path,))
    target = stopped.parent / "restored"
    apply(target, "restore")
    row = json.loads((target / "budgets/index-sandbox.json").read_bytes())[0]
    assert (
        Path(row["path"]).is_relative_to(target)
        and Path(row["path"]).read_bytes() == path.read_bytes()
    )
    opened = BudgetSession.open(target, "sandbox", row["path"])
    assert Path(opened.destinations[0]["path"]).is_relative_to(target)


def test_unchanged_receipt_required_and_no_destination_overwrite(stopped):
    apply(stopped)
    dest = stopped.parent / "existing"
    dest.mkdir(mode=0o700)
    with pytest.raises(Refused, match="destination_exists"):
        action(dest, "restore")
    with pytest.raises(Refused, match="stale_preview"):
        action(stopped.parent / "other", "restore", "0" * 64)
    archive = stopped.parent / "bundle"
    with pytest.raises(Refused, match="archive_exists"):
        action(stopped)
    assert archive.exists()


def test_cross_scope_and_duplicate_file_ownership_refused(stopped):
    record = stopped / "visual-ui/visual-selection.json"
    data = json.loads(record.read_bytes())
    data["scope"]["budget_id"] = "some-other-id"
    save(record, json.dumps(data).encode())
    with pytest.raises(Refused, match="scope"):
        action(stopped)
    os.link(record, stopped / "duplicated")
    with pytest.raises(Refused, match="unsafe_path"):
        action(stopped)
