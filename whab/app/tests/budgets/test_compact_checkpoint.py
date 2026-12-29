"""Scaled, fictional file-only recovery through the storage proxy and wire codec."""

import copy
import io
import random
import zipfile
from contextlib import closing
from hashlib import sha256

import pytest

from tests.plugins.test_storage_proxy_outcomes import FaultWorker
from tests.receipt_images import png
from whab.budgets import container
from whab.budgets import session as session_module
from whab.budgets.session import BudgetSession
from whab.plugins import StorageContext, StoreError, load_plugins
from whab.plugins.storage_proxy import StorageWorkerProxy
from whab.plugins.storage_worker_codec import METHODS, bind_call, decode, encode

COMPACT = "export_compact_budget_files"
PAYLOAD = "plugins/sqlite/budget.sqlite"
ATTACHMENT = "plugins/legacy-fixture/proof.pdf"


class PacketWorker(FaultWorker):
    """Run native storage in process with actual framed portable read arguments and replies."""

    def open(self, context):
        evidence = super().open(context)
        self.methods = tuple(name for name in METHODS if callable(getattr(self.backend, name, None)))
        self.compactions = 0
        return evidence

    def call(self, method, *args, **kwargs):
        if method in {COMPACT, "export_budget_file_changes", "export_budget_files"}:
            args, kwargs = decode(encode((args, kwargs)))
            values = bind_call(method, args, kwargs)
            if method == COMPACT:
                self.compactions += 1
            return decode(encode(super().call(method, **values)))
        return super().call(method, *args, **kwargs)


def storage(session):
    plugin = load_plugins(("sqlite",), _worker=True).storage_plugin("sqlite")
    session.storage_payload_paths = plugin.storage_payload_paths
    return StorageWorkerProxy(PacketWorker(plugin, "healthy"),
        StorageContext(session.storage_home, "sandbox", {}), session.home / "intents")


def expanded(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        return sum(member.file_size for member in archive.infolist())


@pytest.mark.parametrize("unknown_storage_file", [False, True])
def test_aggregate_capacity_recovers_without_replaying_a_committed_edit(tmp_path, monkeypatch, unknown_storage_file):
    session = BudgetSession.create(tmp_path / "first", "sandbox", "Paper", ("legacy-fixture",),
                                   path=tmp_path / "paper.whab")
    plugin = session.plugin_record("legacy-fixture")
    plugin.update(enabled=False, settings={"mode": "fictional"}, state={"schema": 7})
    retained = {ATTACHMENT: b"%PDF-1.4\n" + b"fictional evidence\n" * 1000 + b"%%EOF\n"}
    if unknown_storage_file:
        retained["plugins/sqlite/unknown.bin"] = b"opaque" * 100
    with closing(storage(session)) as proxy:
        session.bind(proxy)
        account = proxy.add_account("personal", {"name": "Paper", "type": "depository", "balance": 500})
        tx = proxy.add_transaction("personal", {
            "accountId": account, "date": "2026-10-02", "merchant": "Books", "amount": 125, "categoryId": None,
        })
        proxy.save_receipt("personal", tx, png())
        session.files.update(retained)
        session.checkpoint()
        assert session.status == "saved" and not proxy.worker.compactions
        old = session.path.read_bytes()
        manifest, files = copy.deepcopy(session.manifest), session.files.copy()
        limit = expanded(old) + 1
        monkeypatch.setattr(container, "MAX_BUNDLE_BYTES", limit)
        methods = proxy.worker.methods
        proxy.worker.methods = tuple(name for name in methods if name != COMPACT)
        before = proxy.commit_evidence()
        proxy.edit_transaction("personal", tx, note="Kept exactly once")
        committed = proxy.commit_evidence()
        assert committed.generation == before.generation + 1
        receipt = proxy.operation_receipt(committed.operation_id)
        assert receipt is not None
        regular = proxy.export_budget_files()["budget.sqlite"]
        assert len(regular) < limit < len(regular) + len(retained[ATTACHMENT])
        for _ in range(2):
            session.checkpoint()
            assert session.status == "pending" and session.path.read_bytes() == old
            assert session.files == files
        proxy.worker.methods = methods
        session.checkpoint()
        assert session.status == "saved" and proxy.worker.compactions == 1
        assert proxy.commit_evidence() == committed
        assert proxy.operation_receipt(committed.operation_id) == receipt
        packed = session.path.read_bytes()
        decoded = container.decode_container(packed)
        assert expanded(packed) <= limit and len(packed) <= limit
        assert decoded.manifest == manifest
        assert decoded.files == {**retained, PAYLOAD: session.files[PAYLOAD]}
        assert len(decoded.files[PAYLOAD]) < len(regular)
        proxy.edit_transaction("personal", tx, note="A later change")
        session.checkpoint()
        assert session.status == "saved" and proxy.worker.compactions == 1
        assert session.files[PAYLOAD].startswith(decoded.files[PAYLOAD])
        expected = proxy.export_budget()
        assert expected["history"]["entries"][-1]["changes"]
    restored = BudgetSession.open(tmp_path / "second", "sandbox", session.path)
    with closing(storage(restored)) as proxy:
        restored.bind(proxy)
        assert restored.status == "saved"
        assert proxy.export_budget() == expected
        assert proxy.get_receipt("personal", tx) == png()
        assert restored.manifest == manifest
        assert all(restored.files[key] == value for key, value in retained.items())


def test_incompressible_archive_stays_pending_and_preserves_all_prior_bytes(tmp_path, monkeypatch):
    session = BudgetSession.create(tmp_path, "sandbox", "Paper", ("legacy-fixture",))
    with closing(storage(session)) as proxy:
        session.bind(proxy)
        prior = session.path.read_bytes()
        opaque = random.Random(9).randbytes(120000)
        session.files[ATTACHMENT] = opaque
        monkeypatch.setattr(container, "MAX_BUNDLE_BYTES", len(opaque) + 20)
        session.checkpoint()
        assert proxy.worker.compactions == 1 and session.status == "pending"
        assert session.path.read_bytes() == prior and session.files[ATTACHMENT] == opaque


def test_direct_plugin_file_uses_compact_storage_only_on_safe_atomic_write(tmp_path, monkeypatch):
    session = BudgetSession.create(tmp_path, "sandbox", "Paper", ("legacy-fixture",))
    with closing(storage(session)) as proxy:
        session.bind(proxy)
        session.files["plugins/sqlite/future.bin"] = b"unknown but retained"
        session.checkpoint()
        prior = session.path.read_bytes()
        local = session.storage_home / "plugin-data.whab"
        original_local = local.read_bytes()
        files = session.files.copy()
        before = proxy.commit_evidence()
        attachment = b"%PDF-1.4\n" + b"paper" * 700 + b"%%EOF"
        monkeypatch.setattr(container, "MAX_BUNDLE_BYTES", expanded(prior) + 1)
        for guard, value in (("_namespace_depth", 1), ("_namespace_failed", True),
                             ("storage_payload_paths", ()), ("storage_payload_paths", ("missing",))):
            with monkeypatch.context() as patch:
                patch.setattr(session, guard, value)
                with pytest.raises(container.ContainerSizeError):
                    session.write_file("legacy-fixture", "proof.pdf", attachment)
        assert not proxy.worker.compactions
        with monkeypatch.context() as patch:
            def fail(*args):
                raise OSError("Fictional write failure")

            patch.setattr(session_module, "atomic_write", fail)
            with pytest.raises(StoreError, match="previous contents"):
                session.write_file("legacy-fixture", "proof.pdf", attachment)
        assert session.files == files and local.read_bytes() == original_local
        assert session.path.read_bytes() == prior
        session.write_file("legacy-fixture", "proof.pdf", attachment)
        assert session.status == "saved" and proxy.commit_evidence() == before
        assert len(session.files[PAYLOAD]) < len(files[PAYLOAD])
        for path in (session.path, local):
            saved = container.decode_container(path.read_bytes())
            assert saved.files == {**files, PAYLOAD: session.files[PAYLOAD], ATTACHMENT: attachment}
        assert session.read_file("legacy-fixture", "proof.pdf") == attachment


def test_compaction_never_bypasses_verification_or_drops_payloads(tmp_path, monkeypatch):
    session = BudgetSession.create(tmp_path, "sandbox", "Paper")
    with closing(storage(session)) as proxy:
        session.bind(proxy)
        previous = session.files.copy()
        old = previous[PAYLOAD]
        monkeypatch.setattr(container, "MAX_BUNDLE_BYTES", len(old))
        with monkeypatch.context() as patch:
            patch.setattr(proxy, "export_budget_file_changes", lambda *_: {"patches": [{
                "name": "budget.sqlite", "base": sha256(old).hexdigest(), "digest": "0" * 64,
                "size": len(old), "chunks": [],
            }]})
            with pytest.raises(StoreError, match="digest"):
                session.bundle()
        assert proxy.worker.compactions == 0
        with monkeypatch.context() as patch:
            patch.setattr(container, "MAX_CONTAINER_FILES", 1)
            with pytest.raises(StoreError, match="file count"):
                session.bundle()
        assert proxy.worker.compactions == 0
        with monkeypatch.context() as patch:
            patch.setattr(proxy, COMPACT, lambda _: {"other": b"oops"})
            with pytest.raises(StoreError, match="every payload path"):
                session.bundle()
        assert session.files == previous
