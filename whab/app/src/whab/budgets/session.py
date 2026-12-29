"""An opened budget owns its plugin setup; private runtime files stay on this device."""

import copy
import io
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from types import MappingProxyType

from whab.domain.errors import StoreError
from whab.plugins import API_VERSION, BudgetContext
from whab.plugins.sdk import valid_plugin_name

from .compression import DeflateCache
from .container import (
    BudgetContainer,
    ContainerSizeError,
    decode_container,
    encode_container,
    validate_file_name,
)
from .credentials import encrypt_credentials
from .document import (
    MAX_BUNDLE_BYTES,
    MAX_MANIFEST_BYTES,
    _json,
    atomic_write,
    digest,
    encode_bundle,
    new_manifest,
    portable_values,
    upgrade_manifest,
    validate_manifest,
)

MAX_SOURCE_BYTES = MAX_MANIFEST_BYTES + 1024


def content_digest(manifest, ledger, credential_blob=None, *, file_digest=None):
    if type(ledger) is dict and all(type(value) is bytes for value in ledger.values()):
        ledger = {name: file_digest(name, value) if file_digest is not None else digest(value)
                  for name, value in sorted(ledger.items())}
    content = [manifest, ledger]
    if credential_blob is not None:
        content.append({"credential": digest(credential_blob)})
    return digest(json.dumps(content, sort_keys=True, separators=(",", ":")).encode())


def container_digest(container, *, file_digest=None):
    return content_digest(container.manifest, container.legacy_ledger if container.legacy_ledger is not None else container.files, container.credential_blob, file_digest=file_digest)


def _read_bytes(path, limit=MAX_BUNDLE_BYTES):
    # A maximum-size read preallocates 50 MiB even for a tiny saved file.
    # Read through EOF in bounded chunks, including a byte beyond the limit
    # so growth during the read cannot bypass the size check.
    with Path(path).open("rb") as source, io.BytesIO() as result:
        while chunk := source.read(min(64 * 1024, limit + 1 - result.tell())):
            result.write(chunk)
            if result.tell() > limit:
                raise StoreError("The saved budget record exceeds the supported size.")
        return result.getvalue()


def _read_source(path):
    if not path.exists():
        return None
    try:
        value = _json(_read_bytes(path, MAX_SOURCE_BYTES))
        if type(value) is dict and value.get("formatVersion") == 2:
            required = {"formatVersion", "selectionOnly", "restoreRequired", "content", "manifest"}
            if (not required <= value.keys() or value.keys() - (required | {"pending", "restorePending"})
                    or type(value["formatVersion"]) is not int or value["selectionOnly"] is not True
                    or type(value["restoreRequired"]) is not bool
                    or ("pending" in value and "restorePending" in value)
                    or ("pending" in value and value["restoreRequired"])
                    or ("restorePending" in value and not value["restoreRequired"])):
                raise ValueError()
            value["manifest"] = validate_manifest(value["manifest"])
            fingerprints = {key: value[key] for key in ("content", "pending", "restorePending") if key in value}
        else:
            fingerprints = value
        if (
            type(fingerprints) is not dict or "content" not in fingerprints
            or fingerprints.keys() - {"content", "pending", "restorePending"}
            or ("pending" in fingerprints and "restorePending" in fingerprints)
        ):
            raise ValueError()
        for key, fingerprint in fingerprints.items():
            if key == "content" and fingerprint is None:
                continue
            if (
                type(fingerprint) is not str or len(fingerprint) != 64
                or any(character not in "0123456789abcdef" for character in fingerprint)
            ):
                raise ValueError()
        return value
    except (ValueError, OSError, TypeError):
        raise StoreError("The budget's local recovery record is unreadable.") from None


def recovery_source(previous, manifest, incoming):
    """Upgrade only the selection journal; never assert that a ledger was restored.

    The complete manifest and its original source fingerprint share one atomic
    decision. A crash cannot expose a selection marker without its metadata.
    Unversioned native recovery records keep their exact legacy representation
    until this explicit metadata-only save upgrades them.
    """
    manifest = validate_manifest(manifest)
    value = {key: previous[key] for key in ("content", "pending", "restorePending") if previous and key in previous}
    if previous is None:
        value["content"] = incoming
    value.update(formatVersion=2, selectionOnly=True, manifest=manifest,
                 restoreRequired=previous.get("restoreRequired", "restorePending" in previous) if previous else True)
    raw = json.dumps(value, ensure_ascii=False).encode()
    if len(raw) > MAX_SOURCE_BYTES:
        raise StoreError("The budget's saved plugin setup exceeds the supported size.")
    return value, raw


def _flush_source_home(home, directory):
    home, directory = Path(home).resolve(), Path(directory).resolve()
    while directory.is_relative_to(home):
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if directory == home:
            break
        directory = directory.parent


class BudgetSession:
    def __init__(self, home, environment, manifest, *, path=None, ledger=None, files=None,
                 credentials=None, credential_blob=None, password=None):
        self.home = Path(home)
        self.environment = environment
        self.manifest = validate_manifest(manifest)
        self.path = Path(path).expanduser().resolve() if path else None
        self.ledger = ledger
        self.files = dict(files or {})
        self._payload_hashes = {}
        self._compression_cache = DeflateCache()
        self._validated_bundle = None
        self.credentials = credentials or {}
        self.credential_blob = credential_blob
        self.password = password
        self.storage_config = {}
        self.storage_payload_paths = ()
        self._has_payload = files is not None
        self.storage_home = self.home / "budgets" / self.id / environment
        self.lock = RLock()
        self.store = None
        self.after_checkpoint = None
        self._namespace_depth = 0
        self._namespace_pending = False
        self._namespace_failed = False
        self._namespace_batch_failed = False
        self.missing_plugins = []
        self.destinations = []
        self.status = "saved"
        self._file_digest = digest(_read_bytes(self.path)) if self.path and self.path.exists() else None
        self._incoming_content = content_digest(self.manifest, self.ledger if self.ledger is not None else self.files, self.credential_blob)
        from .storage_runtime import prepare_session_authority, storage_manifest
        preserved_original = prepare_session_authority(self)
        from .remote_runtime import prepare_remote_session
        preserved_original = prepare_remote_session(self) or preserved_original
        self._source = _read_source(self.storage_home / "source.json")
        if self.storage_authority and (
            self._source is None
            or not (self.storage_home / "manifest.json").is_file()
            or not (self.storage_home / "plugin-data.whab").is_file()
        ):
            raise StoreError("The migrated budget's local plugin recovery state is unavailable; restore it before opening this budget.")
        if (self.ledger is not None or self._has_payload) and self._source is not None:
            incoming = self._incoming_content
            if not preserved_original and incoming not in (self._source["content"], self._source.get("pending")):
                raise StoreError("This budget differs from the copy already opened on this device. Export the recovered budget before opening a different revision.")
            saved_manifest = self.storage_home / "manifest.json"
            if self._source.get("formatVersion") == 2:
                recovered = self._source["manifest"]
                if self.storage_authority or self.remote_authority:
                    recovered = storage_manifest(recovered, self.manifest["storage"])
                if recovered["id"] != self.id or recovered["storage"] != self.manifest["storage"]:
                    raise StoreError("The budget's saved plugin setup belongs to another budget or storage plugin.")
                self.manifest = recovered
            elif "restorePending" not in self._source and saved_manifest.exists():
                try:
                    recovered = validate_manifest(json.loads(_read_bytes(saved_manifest, MAX_MANIFEST_BYTES)))
                    if self.storage_authority or self.remote_authority:
                        recovered = storage_manifest(recovered, self.manifest["storage"])
                    if recovered["id"] != self.id or recovered["storage"] != self.manifest["storage"]:
                        raise ValueError()
                    self.manifest = recovered
                except (ValueError, OSError):
                    raise StoreError("The budget's saved plugin setup is unreadable.") from None
            saved_files = self.storage_home / "plugin-data.whab"
            if ("restorePending" not in self._source or self._source.get("formatVersion") == 2) and saved_files.exists():
                recovered = decode_container(_read_bytes(saved_files))
                if recovered.manifest["id"] != self.id or (not (self.storage_authority or self.remote_authority) and recovered.manifest["storage"] != self.manifest["storage"]):
                    raise StoreError("The budget's saved plugin files are unreadable.")
                self.files = recovered.files
        if self.remote_authority:
            origin = self.remote_authority["origin_plugin"]
            target = self.remote_authority["choice"]["plugin"]
            old, new = f"plugins/{origin}/connection.json", f"plugins/{target}/connection.json"
            if new not in self.files and old in self.files:
                self.files[new] = self.files[old]
        if self.storage_authority:
            # Native authority was explicitly journalled. Its data is validated
            # before bind; portable source snapshots cannot overwrite it.
            self.ledger = None
            self._has_payload = False
        self._load_copies()

    @classmethod
    def open(cls, home, environment, path, password=None):
        try:
            raw = _read_bytes(Path(path).expanduser())
            container = decode_container(raw, password=password)
        except OSError:
            raise StoreError("The budget file could not be opened. Check its location and permissions.") from None
        return cls(home, environment, container.manifest, path=path, ledger=container.legacy_ledger,
                   files=container.files if container.legacy_ledger is None else None,
                   credentials=container.credentials, credential_blob=container.credential_blob, password=password)

    @classmethod
    def create(cls, home, environment, name, plugins=(), storage="sqlite", path=None):
        session = cls(home, environment, new_manifest(name, plugins, storage), path=path)
        # Creation grants no right to replace a file already present at this path,
        # including a file that appeared after the caller checked availability.
        session._file_digest = None
        return session

    @property
    def id(self):
        return self.manifest["id"]

    @property
    def name(self):
        return self.manifest["name"]

    @property
    def selection(self):
        return tuple(p["id"] for p in self.manifest["plugins"] if p["enabled"] and p["id"] != self.manifest["storage"])

    def _load_copies(self):
        path = self.storage_home / "copies.json"
        if not path.exists():
            return
        try:
            data = json.loads(_read_bytes(path, MAX_MANIFEST_BYTES))
            if type(data) is not list or len(data) > 20:
                raise ValueError()
            destinations = []
            paths = set()
            for entry in data:
                if (
                    type(entry) is not dict or not {"name", "path"} <= entry.keys()
                    or entry.keys() - {"name", "path", "content", "pending"}
                    or type(entry["name"]) is not str or not entry["name"].strip()
                    or len(entry["name"]) > 100 or "\x00" in entry["name"]
                    or type(entry["path"]) is not str or len(entry["path"]) > 4096
                    or "\x00" in entry["path"] or not Path(entry["path"]).is_absolute()
                ):
                    raise ValueError()
                target = Path(entry["path"]).resolve()
                if target == self.path or target in paths:
                    raise ValueError()
                for key in ("content", "pending"):
                    fingerprint = entry.get(key)
                    if key == "content" and fingerprint is None:
                        continue
                    if key in entry and (
                        type(fingerprint) is not str or len(fingerprint) != 64
                        or any(character not in "0123456789abcdef" for character in fingerprint)
                    ):
                        raise ValueError()
                paths.add(target)
                destinations.append({**entry, "path": str(target), "content": entry.get("content"), "status": "pending"})
            self.destinations = destinations
        except (ValueError, OSError):
            raise StoreError("Saved budget copy destinations are invalid.") from None

    def bind(self, store):
        """Restore only into a new isolated backend; never replace an existing ledger."""
        self.store = store
        worker_recovery = getattr(store, "worker_recovery_required", None)
        if callable(worker_recovery) and worker_recovery():
            # Keep the original restore/checkpoint evidence untouched until
            # native request recovery has proved this instance's exact state.
            return
        if self.storage_authority:
            self.checkpoint()
            return
        if self.ledger is None and self._has_payload:
            prepare = getattr(store, "prepare_budget_files", None)
            if not callable(prepare):
                raise StoreError("This storage plugin cannot open its saved budget files.")
            existing = self._source is not None and "restorePending" not in self._source and not self._source.get("restoreRequired", False)
            if not existing:
                incoming = content_digest(self.manifest, self.files, self.credential_blob)
                initial = ({**self._source, "restorePending": incoming, "restoreRequired": True}
                           if self._source and self._source.get("formatVersion") == 2 else {"content": incoming, "restorePending": incoming})
                try:
                    atomic_write(self.storage_home / "source.json", json.dumps(initial).encode())
                except OSError:
                    raise StoreError("The budget's recovery record could not be saved; its files were not restored.") from None
                self._source = initial
            payload = self.files_for(self.manifest["storage"])
            if self.storage_payload_paths:
                payload = {name: raw for name, raw in payload.items() if name in self.storage_payload_paths}
            prepare("personal", payload, existing=existing)
        if self.ledger is not None and (self._source is None or "restorePending" in self._source or self._source.get("restoreRequired", False)):
            incoming = content_digest(self.manifest, self.ledger)
            restore = getattr(store, "restore_budget", None)
            # The restore contract detaches external provider balance snapshots.
            expected = copy.deepcopy(self.ledger)
            if callable(restore):
                for account in expected["accounts"]:
                    if account["source"] not in {"manual", "demo"}:
                        account["stale"] = True
            expected_digest = content_digest(None, expected)
            if self._source is None or self._source.get("formatVersion") == 2:
                initial = ({**self._source, "restorePending": expected_digest, "restoreRequired": True}
                           if self._source else {"content": incoming, "restorePending": expected_digest})
                try:
                    atomic_write(self.storage_home / "source.json", json.dumps(initial).encode())
                except OSError:
                    raise StoreError("The budget's recovery record could not be saved; its ledger was not restored.") from None
                self._source = initial
            export = getattr(store, "export_budget", None)
            current = export("personal") if callable(export) else None
            if content_digest(None, current) != self._source["restorePending"]:
                if not callable(restore):
                    raise StoreError("This storage plugin cannot restore a portable budget, and its ledger differs from this file.")
                restore("personal", self.ledger)
        elif self.ledger is not None:
            export = getattr(store, "export_budget", None)
            current = export("personal") if callable(export) else None
            # A recovery marker can survive deletion of the local backend. Rehydrate
            # a pristine replacement instead of overwriting the portable original.
            if (
                current is not None
                and not any(current[key] for key in ("accounts", "transactions", "assignments"))
                and content_digest(self.manifest, current) not in (self._source["content"], self._source.get("pending"))
            ):
                restore = getattr(store, "restore_budget", None)
                if not callable(restore):
                    raise StoreError("The local ledger is empty and cannot restore this saved budget.")
                restore("personal", self.ledger)
        self.ledger = None
        if self.path is None:
            self.path = self.storage_home / "budget.whab"
        self.checkpoint()

    def plugin_record(self, plugin_id):
        if not valid_plugin_name(plugin_id):
            raise StoreError("Invalid plugin ID.")
        return next((p for p in self.manifest["plugins"] if p["id"] == plugin_id), None)

    def save_selection(self, selection, *, state_versions=None, retained=()):
        with self.lock:
            if type(selection) not in {tuple, list} or any(not valid_plugin_name(name) for name in selection):
                raise StoreError("Choose valid plugin IDs for this budget.")
            updated = copy.deepcopy(self.manifest)
            state_versions = state_versions or {}
            if any(name not in {record["id"] for record in updated["plugins"]} and version != 1 for name, version in state_versions.items()):
                updated = upgrade_manifest(updated)
            current = {p["id"]: p for p in updated["plugins"]}
            for plugin in current.values():
                plugin["enabled"] = plugin["id"] in selection or plugin["id"] == self.manifest["storage"]
            for plugin_id in (*selection, *retained):
                if plugin_id not in current:
                    current[plugin_id] = {"id": plugin_id, "enabled": plugin_id in selection, "apiVersion": API_VERSION, "settings": {}, "state": {}}
                    if updated["formatVersion"] == 3:
                        current[plugin_id]["stateVersion"] = state_versions.get(plugin_id, 1)
            updated["plugins"] = list(current.values())
            self._save_manifest(updated)

    def save_plugin_data(self, plugin_id, settings=None, state=None):
        with self.lock:
            if self.plugin_record(plugin_id) is None:
                raise StoreError("This plugin is not part of the budget.")
            updated = copy.deepcopy(self.manifest)
            record = next(p for p in updated["plugins"] if p["id"] == plugin_id)
            for key, value in (("settings", settings), ("state", state)):
                if value is not None:
                    if type(value) is not dict:
                        raise StoreError("Plugin settings and state must be objects.")
                    record[key] = portable_values(value)
            self._save_manifest(updated)

    def _save_manifest(self, value):
        validated = validate_manifest(value)
        metadata_only = self.store is None and (self.ledger is not None or self._has_payload)
        try:
            if metadata_only:
                source, raw = recovery_source(self._source, validated, self._incoming_content)
                atomic_write(self.storage_home / "source.json", raw)
                _flush_source_home(self.home, self.storage_home)
                self._source = source
            else:
                atomic_write(self.storage_home / "manifest.json", json.dumps(validated).encode())
        except OSError:
            if metadata_only:
                raise StoreError("The budget's plugin setup could not be confirmed. Refresh its saved recovery record before retrying.") from None
            raise StoreError("The budget's plugin setup could not be saved; its previous settings are unchanged.") from None
        self.manifest = validated
        self.checkpoint()

    def context(self, plugin_id):
        record = self.plugin_record(plugin_id) or {"settings": {}, "state": {}}
        return BudgetContext(
            self.id,
            MappingProxyType(copy.deepcopy(record["settings"])),
            MappingProxyType(copy.deepcopy(record["state"])),
            lambda value: self.save_plugin_data(plugin_id, state=value),
            lambda name: self.read_file(plugin_id, name),
            lambda name, raw: self.write_file(plugin_id, name, raw),
            lambda name: self.delete_file(plugin_id, name),
        )

    def files_for(self, plugin_id):
        if not valid_plugin_name(plugin_id):
            raise StoreError("Invalid plugin ID.")
        prefix = f"plugins/{plugin_id}/"
        return {key[len(prefix):]: value for key, value in self.files.items() if key.startswith(prefix)}

    def _file_key(self, plugin_id, name):
        if self.plugin_record(plugin_id) is None or type(name) is not str or name in {"settings.json", "state.json"}:
            raise StoreError("Choose a data file within this plugin's budget namespace.")
        return validate_file_name(f"plugins/{plugin_id}/{name}")

    def read_file(self, plugin_id, name):
        with self.lock:
            return self.files.get(self._file_key(plugin_id, name))

    def _compact_storage(self, files, paths):
        """Replace only known storage members in a private candidate. Never publish here."""
        if self._namespace_depth or self._namespace_failed or not paths:
            return None
        prefix = f"plugins/{self.manifest['storage']}/"
        if any(prefix + name not in files for name in paths):
            return None
        compact = getattr(self.store, "export_compact_budget_files", None)
        if not callable(compact):
            return None
        replacement = compact("personal")
        if type(replacement) is not dict or replacement.keys() != set(paths):
            raise StoreError("The compact storage export must retain every payload path.")
        return {**files, **{prefix + name: data for name, data in replacement.items()}}

    def _save_files(self, files):
        try:
            raw = encode_container(self.manifest, files)
        except ContainerSizeError:
            candidate = self._compact_storage(files, self.storage_payload_paths)
            if candidate is None:
                raise
            raw = encode_container(self.manifest, candidate)
            files = candidate
        try:
            atomic_write(self.storage_home / "plugin-data.whab", raw)
        except OSError:
            raise StoreError("The plugin file could not be saved; its previous contents are unchanged.") from None
        self.files = files
        self.checkpoint()

    def write_file(self, plugin_id, name, raw):
        with self.lock:
            if plugin_id == self.manifest["storage"]:
                raise StoreError("Storage payload files are managed by the storage backend.")
            if type(raw) is not bytes:
                raise StoreError("Plugin files must contain bytes.")
            key = self._file_key(plugin_id, name)
            self._save_files({**self.files, key: raw})

    def delete_file(self, plugin_id, name):
        with self.lock:
            if plugin_id == self.manifest["storage"]:
                raise StoreError("Storage payload files are managed by the storage backend.")
            key = self._file_key(plugin_id, name)
            self._save_files({name: raw for name, raw in self.files.items() if name != key})

    def bundle(self, *, include_credentials=False, password=None, preserve_credentials=False):
        with self.lock:
            if self._namespace_depth or self._namespace_failed:
                raise StoreError("Recover the complete plugin namespace before exporting this budget.")
            return self._bundle(include_credentials=include_credentials, password=password,
                                preserve_credentials=preserve_credentials)

    def _payload_digest(self, name, raw):
        cached = self._payload_hashes.get(name)
        if cached is not None and (cached[0] is raw or cached[0] == raw):
            return cached[1]
        from hashlib import sha256
        # A portable append retains the exact preceding bytes. SHA's copied
        # state therefore verifies only the new suffix without trusting any
        # checksum supplied by the storage worker. Changed prefixes rehash.
        if cached is not None and raw.startswith(cached[0]):
            state = cached[2].copy()
            state.update(memoryview(raw)[len(cached[0]):])
        else:
            state = sha256(raw)
        value = state.hexdigest()
        self._payload_hashes[name] = (raw, value, state)
        return value

    def _bundle(self, *, include_credentials=False, password=None, preserve_credentials=False):
        export_files = getattr(self.store, "export_budget_files", None)
        if callable(export_files):
            with self.lock:
                plugin_id = self.manifest["storage"]
                prefix = f"plugins/{plugin_id}/"
                generated = {prefix + name for name in self.storage_payload_paths}
                files = {key: value for key, value in self.files.items()
                         if key not in generated and (self.storage_payload_paths or not key.startswith(prefix))}
                prepared = None
                export_changes = getattr(self.store, "export_budget_file_changes", None)
                if callable(export_changes):
                    from .file_changes import prepare_file_changes
                    previous = {key[len(prefix):]: value for key, value in self.files.items() if key.startswith(prefix)}
                    def payload_digest(name, raw):
                        return self._payload_digest(prefix + name, raw)
                    changes = export_changes("personal", {name: payload_digest(name, raw) for name, raw in previous.items()})
                    prepared = prepare_file_changes(previous, changes, digest_file=payload_digest)
                    payload = prepared.files
                else:
                    payload = export_files("personal")
                if type(payload) is not dict:
                    raise StoreError("This storage plugin returned invalid budget files.")
                if self.storage_payload_paths and payload.keys() != set(self.storage_payload_paths):
                    raise StoreError("The storage export does not match its declared payload paths.")
                files.update({prefix + name: raw for name, raw in payload.items()})
                blob = self.credential_blob if preserve_credentials else None
                if include_credentials:
                    if plugin_id != "client":
                        raise StoreError("Only remote client credentials can be included in this budget file.")
                    profile = {key: value for key, value in self.storage_config.items()
                               if key in {"CLIENT_URL", "CLIENT_TOKEN", "CLIENT_BUDGET_ID"}}
                    blob = encrypt_credentials(self.id, {plugin_id: profile}, password)
                def encode():
                    return encode_container(self.manifest, files, credential_blob=blob, compression_cache=self._compression_cache)
                try:
                    if prepared is not None and prepared.pending:
                        from concurrent.futures import ThreadPoolExecutor
                        # Finish verification even on overflow. A bad patch must never
                        # be replaced with a fresh export to sidestep its digest.
                        with ThreadPoolExecutor(max_workers=1) as executor:
                            verified = executor.submit(prepared.verify)
                            try:
                                raw = encode()
                            finally:
                                verified.result()
                    else:
                        raw = encode()
                except ContainerSizeError:
                    candidate = self._compact_storage(files, payload.keys())
                    if candidate is None:
                        raise
                    files = candidate
                    raw = encode()
                self._validated_bundle = (raw, BudgetContainer(validate_manifest(self.manifest), files, credential_blob=blob))
                self.files = files
                self._payload_hashes = {name: value for name, value in self._payload_hashes.items() if name in files}
                return raw
        export = getattr(self.store, "export_budget", None)
        if not callable(export):
            raise StoreError("This storage plugin cannot export a portable budget.")
        if include_credentials or self.files:
            raise StoreError("This storage plugin does not support plugin-owned budget files.")
        self._validated_bundle = None
        return encode_bundle(self.manifest, export("personal"))

    @contextmanager
    def namespace_materialization(self):
        """Defer exports/copy notifications until complete effect recovery succeeds.

        The caller owns the authoritative namespace journal. Nested callbacks
        may save individual native files; none can publish a partial container.
        A failed batch keeps exports fenced until a later complete recovery batch.
        """
        with self.lock:
            outer = self._namespace_depth == 0
            if outer:
                self._namespace_batch_failed = False
            self._namespace_depth += 1
            failed = False
            try:
                yield
            except BaseException:
                failed = self._namespace_batch_failed = self._namespace_failed = True
                raise
            finally:
                self._namespace_depth -= 1
                if outer:
                    self._namespace_failed = self._namespace_batch_failed
                    if not self._namespace_failed and self._namespace_pending:
                        self._namespace_pending = False
                        self.checkpoint()
                    elif self._namespace_failed and not failed:
                        raise StoreError("The plugin namespace still requires complete recovery before exporting.")

    def checkpoint(self):
        if self.store is None:
            return
        with self.lock:
            if self._namespace_depth or self._namespace_failed:
                self._namespace_pending = True
                self.status = "pending"
                for destination in self.destinations:
                    destination["status"] = "pending"
                return
            try:
                raw = self.bundle(preserve_credentials=True)
                verified = self._validated_bundle
                container = verified[1] if verified is not None and verified[0] is raw else decode_container(raw, password=self.password)
                self._validated_bundle = None
                candidate = container_digest(container, file_digest=self._payload_digest)
                atomic_write(self.storage_home / "manifest.json", json.dumps(self.manifest).encode())
                if container.legacy_ledger is None:
                    # The ordinary archive is already validated and contains no
                    # credentials. Encrypted remote credentials stay source-only.
                    local_raw = raw if container.credential_blob is None else encode_container(self.manifest, self.files)
                    atomic_write(self.storage_home / "plugin-data.whab", local_raw)
                source = {"content": self._source["content"] if self._source else None, "pending": candidate}
                # Journal before replacing files, so either revision can reopen after interruption.
                atomic_write(self.storage_home / "source.json", json.dumps(source).encode())
                self._source = source
            except Exception:
                self.status = "pending"
                for destination in self.destinations:
                    destination["status"] = "pending"
                return
            self.status = "saved"
            try:
                existing = _read_bytes(self.path) if self.path.exists() else None
                if self._file_digest is None and existing is not None:
                    if container_digest(decode_container(existing, password=self.password)) != candidate:
                        raise StoreError("Another revision occupies this budget file location.")
                    # An interrupted first save can leave an identical file without
                    # a known byte digest. Adopt it without replacing its contents.
                    self._file_digest = digest(existing)
                else:
                    if existing is not None and digest(existing) != self._file_digest:
                        raise OSError("Budget file changed outside this session")
                    self._write_copy(self.path, raw, self._file_digest if existing is not None else None)
                    self._file_digest = digest(raw)
                complete = {"content": candidate}
                atomic_write(self.storage_home / "source.json", json.dumps(complete).encode())
                self._source = complete
            except (OSError, StoreError):
                self.status = "pending"
            for destination in self.destinations:
                try:
                    path = Path(destination["path"])
                    current = self._check_copy_content(destination, candidate)
                    if current is not None and current == destination.get("pending"):
                        self._copy_marker(destination, content=current)
                    # Keep the previous and candidate content until the replacement is
                    # durably recorded. A restarted session can recognize either copy.
                    self._copy_marker(destination, pending=candidate)
                    current = self._check_copy_content(destination, candidate)
                    if current != candidate:
                        self._write_copy(path, raw, current)
                    self._copy_marker(destination, content=candidate)
                    destination["status"] = "saved"
                except (OSError, StoreError):
                    destination["status"] = "pending"
            if self.after_checkpoint:
                try:
                    self.after_checkpoint()
                except Exception:
                    pass

    def _check_copy_content(self, destination, candidate):
        path = Path(destination["path"])
        if not path.exists():
            return None
        container = decode_container(_read_bytes(path), password=self.password)
        if container.manifest["id"] != self.id:
            raise StoreError("Another budget occupies this destination.")
        current = container_digest(container)
        if current not in (destination.get("content"), destination.get("pending"), candidate):
            raise StoreError("This budget copy changed elsewhere. Preserve both revisions before replacing it.")
        return current

    @staticmethod
    def _write_copy(path, raw, current):
        if current is not None:
            atomic_write(path, raw)
            return
        # Publishing a new destination must never replace a file that appears
        # after the existence check. A same-filesystem hard link is exclusive.
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix=".whab-copy-", dir=path.parent) as staging:
            prepared = Path(staging) / "budget.whab"
            atomic_write(prepared, raw)
            os.link(prepared, path)

    def _persist_copies(self, destinations):
        values = [
            {key: item[key] for key in ("name", "path", "content", "pending") if key in item}
            for item in destinations
        ]
        atomic_write(self.storage_home / "copies.json", json.dumps(values).encode())

    def _copy_marker(self, destination, *, content=None, pending=None):
        staged = copy.deepcopy(self.destinations)
        updated = staged[self.destinations.index(destination)]
        if pending is not None:
            updated["pending"] = pending
        else:
            updated["content"] = content
            updated.pop("pending", None)
        self._persist_copies(staged)
        if pending is not None:
            destination["pending"] = pending
        else:
            destination["content"] = content
            destination.pop("pending", None)

    def add_copy(self, name, path):
        if type(name) is not str or not name.strip() or len(name) > 100 or "\x00" in name or type(path) is not str or len(path) > 4096 or "\x00" in path or not Path(path).is_absolute():
            raise StoreError("Give the copy a name and an absolute file location.")
        target = Path(path).expanduser().resolve()
        if target == self.path or any(Path(item["path"]) == target for item in self.destinations) or len(self.destinations) >= 20:
            raise StoreError("Choose a new budget copy location (at most 20).")
        if target.exists():
            raise StoreError("Choose an unused file location for this budget copy.")
        destinations = [*self.destinations, {"name": name.strip(), "path": str(target), "content": None, "status": "pending"}]
        try:
            self._persist_copies(destinations)
        except OSError:
            raise StoreError("The budget copy destination could not be saved.") from None
        self.destinations = destinations
        self.checkpoint()

    def projection(self):
        return {
            "id": self.id, "name": self.name, "portable": True,
            "storage": self.manifest["storage"],
            "copies": [{"name": "Budget file", "status": self.status}, *[{"name": item["name"], "status": item["status"]} for item in self.destinations]],
            "plugins": copy.deepcopy(self.manifest["plugins"]), "missingPlugins": list(self.missing_plugins),
        }


class TrackedStorage:
    """Checkpoint portable files after committed writes, including bank synchronization."""

    MUTATIONS = frozenset({"apply_transaction_void", "apply_transfer_match", "apply_transfer_matches", "repair_transfers", "edit_transactions", "classify_accounts", "rename_category", "add_category_group", "move_category", "delete_category", "delete_category_group", "add_account", "update_account", "add_category", "add_transaction", "edit_transaction", "edit_transaction_details", "review_transactions", "assign", "assign_next_month", "set_rollover_mode", "apply_sync", "import_workspace", "save_item", "set_item_status", "disconnect_item", "save_receipt", "delete_receipt", "restore_budget", "restore_budget_files", "execute_operation", "history_apply"})

    def __init__(self, store, session=None):
        self.store = store
        self.session = session
        self.lock = session.lock if session else RLock()
        self.on_mutation = None
        self.after_ingestion = None
        self.after_bank_commit = None
        self.after_commit = None
        self.storage_plugin_id = None

    def retarget(self, backend, runtime, plugin_id):
        """Control-plane replacement after the entire budget has gated/drained."""
        status = runtime.status()
        if status["admission"] != "gated" or status["active_leases"]:
            raise StoreError("Storage replacement requires a drained budget runtime.")
        with self.lock:
            self.store = backend
            self.storage_plugin_id = plugin_id
            if self.session:
                self.session.store = backend

    def confirm_saved(self, replayed):
        """Acknowledge public commands only after the primary portable save.

        Exact retries may finish a pending checkpoint without rerunning native
        operations. Healthy retries retain their zero-write receipt path.
        """
        with self.lock:
            if self.session is None:
                return True
            if replayed and self.session.status == "pending":
                self.session.checkpoint()
            return self.session.status == "saved"

    def __getattr__(self, name):
        member = getattr(self.store, name)
        if not callable(member):
            return member

        def invoke(*args, **kwargs):
            with self.lock:
                result = getattr(self.store, name)(*args, **kwargs)
                if name not in self.MUTATIONS or (name == "execute_operation" and result.replayed):
                    return result
                if self.on_mutation:
                    self.on_mutation()
                effective_name = args[0].name if name == "execute_operation" else name
                if effective_name == "apply_sync" and self.after_bank_commit:
                    changes = (json.loads(args[0].payload)["changes"] if name == "execute_operation"
                               else args[1] if len(args) > 1 else kwargs["changes"])
                    self.after_bank_commit(changes)
                if self.session:
                    self.session.checkpoint()
                if effective_name in {"apply_sync", "import_workspace"} and self.after_ingestion:
                    self.after_ingestion()
                if self.after_commit:
                    try:
                        self.after_commit()
                    except Exception:
                        # Native financial success is independent of copy work.
                        pass
                return result

        return invoke
