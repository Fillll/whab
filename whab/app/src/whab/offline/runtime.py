"""Offline-only, non-overwriting publication of a complete, stopped runtime."""

import ctypes
import hashlib
import hmac
import json
import os
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

from whab import __version__
from whab.plugins.effect_store import fsync_directory

from .archive import (
    RECEIPT,
    absolute,
    canonical,
    decrypted,
    encrypt,
    fingerprint,
    private,
    reader,
    require,
    save,
    sync_tree,
    unpack,
)
from .check import inspect
from .identities import exclusive
from .paths import remap
from .selection import ENVS, inventory


def proof(key, purpose, value):
    return hmac.digest(
        key, b"whab-offline:" + purpose.encode() + b"\0" + canonical(value), "sha256"
    ).hex()


def publish(directory, destination):
    # Ordinary rename() can replace an intervening empty directory.
    libc = ctypes.CDLL(None, use_errno=True)
    source, target = os.fsencode(directory), os.fsencode(destination)
    if sys.platform == "darwin":
        status = libc.renamex_np(source, target, 4)  # RENAME_EXCL
    elif sys.platform.startswith("linux"):
        status = libc.renameat2(-100, source, -100, target, 1)  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise ValueError
    require(status == 0, "publish_failed")
    fsync_directory(destination.parent)


def reviewable(home, key_file):
    home, key_file = absolute(home), absolute(key_file)
    require(
        not key_file.is_relative_to(home) and not private(key_file).st_mode & 0o077,
        "private_key_required",
    )
    with reader(key_file) as source:
        key = source.read(33)
    require(len(key) == 32, "private_key_required")
    return home, key


def selection_summary(files, selection):
    names = [name for name, entry in files.items() if entry is not None]
    return {
        "selection": selection,
        "file_count": len(names),
        "portable_files": sum(name.lower().endswith(".whab") for name in names),
    }


def export(home, archive, key, environment, include, apply, runtime_only):
    require(not archive.exists(), "archive_exists")
    selection = "runtime-only" if runtime_only else "whole-home"
    scratch = (
        tempfile.TemporaryDirectory(dir=archive.parent, prefix=".whab-export-")
        if apply is not None
        else nullcontext()
    )
    with scratch as tmp:
        with exclusive(home, runtime_only=runtime_only) as locks:
            files = inventory(home, runtime_only=runtime_only)
            external = {}
            for value in include:
                path = absolute(value)
                require(
                    not path.is_relative_to(home)
                    and path.suffix.lower() == ".whab"
                    and str(path) not in external,
                    "external_path",
                )
                directory = "relocated-budgets"
                files[directory] = None
                name = directory + "/" + hashlib.sha256(os.fsencode(path)).hexdigest() + ".whab"
                require(name not in files, "duplicate_path")
                files[name] = [private(path).st_size, fingerprint(path)]
                external[str(path)] = name
            outside = {v: Path(k) for k, v in external.items()}

            def locate(name):
                return outside.get(name, home / name)

            scoped = remap(home, files, home, home, external, runtime_only=runtime_only)
            checks = inspect(home, files, locks)
            manifest = {
                "format": 1,
                "version": __version__,
                "source": str(home),
                "files": files,
                "environment": environment,
                "external": external,
                "checks": checks,
                "saved": scoped,
                "selection": selection,
            }
            token = proof(key, "export", [manifest, str(archive)])
            result = {
                "status": "preview",
                "fingerprint": token,
                "saved": scoped,
                **selection_summary(files, selection),
                **checks,
            }
            if apply is None:
                return result
            require(hmac.compare_digest(token, apply), "stale_preview")
            candidate = Path(tmp) / "archive"
            with candidate.open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                encrypt(out, key, manifest, locate)
            observed = inventory(home, runtime_only=runtime_only)
            for name, path in outside.items():
                observed[name] = [private(path).st_size, fingerprint(path)]
                observed.setdefault("relocated-budgets", None)
            require(observed == files, "changed")
            with decrypted(candidate, key) as (written, _):
                require(written == manifest, "archive_verification")
        publish(candidate, archive)
        return {**result, "status": "exported"}


def receipt(home, key, environment, token, files, selection):
    # Keep pre-selection whole-home receipts verifiable.
    state = [str(home), environment, token, files]
    record = {"format": 1, "fingerprint": token}
    if selection is not None:
        require(selection in ("runtime-only", "whole-home"), "selection")
        record["selection"] = selection
        state.append(selection)
    record["mac"] = proof(key, "published", state)
    return record


def verify(home, key, environment, token=None):
    with exclusive(home) as locks:
        files = inventory(home)
        path = home / RECEIPT
        require(private(path).st_size <= 1024, "receipt")
        doc = json.loads(path.read_bytes())
        require(token is None or token == doc["fingerprint"], "different_restore")
        require(
            doc == receipt(home, key, environment, doc["fingerprint"], files, doc.get("selection")),
            "changed",
        )
        stats = inspect(home, files, locks)
        saved = remap(home, files, home, home, {})
        return {
            "status": "verified",
            "fingerprint": doc["fingerprint"],
            "saved": saved,
            **selection_summary(files, doc.get("selection", "whole-home")),
            **stats,
        }


def restore(home, archive, key, environment, apply):
    require(not private(home.parent, directory=True).st_mode & 0o022, "unsafe_parent")
    with decrypted(archive, key) as (manifest, stream):
        require(
            manifest["version"] == __version__ and manifest["environment"] == environment,
            "wrong_scope_or_version",
        )
        selection = manifest.get("selection", "whole-home")
        require(selection in ("whole-home", "runtime-only"), "selection")
        token = proof(key, "restore", [manifest, str(home)])
        require(apply is None or hmac.compare_digest(token, apply), "stale_preview")
        if home.exists():
            require((home / RECEIPT).is_file(), "destination_exists")
            return verify(home, key, environment, token)
        with tempfile.TemporaryDirectory(dir=home.parent, prefix=".whab-restore-") as tmp:
            stage = Path(tmp)
            unpack(stage, manifest, stream)
            require(inventory(stage) == manifest["files"], "archive_contents")
            with exclusive(stage) as locks:
                saved = remap(
                    stage, manifest["files"], Path(manifest["source"]), home, manifest["external"]
                )
                stats = inspect(stage, manifest["files"], locks, rebind=True)
                require(
                    saved == manifest["saved"] and stats == manifest["checks"],
                    "archive_verification",
                )
                files = inventory(stage)
                require(inspect(stage, files, locks) == stats, "rebind_failed")
                result = {
                    "status": "preview",
                    "fingerprint": token,
                    "saved": saved,
                    **selection_summary(files, selection),
                    **stats,
                }
                if apply is None:
                    return result
                save(
                    stage / RECEIPT,
                    canonical(receipt(home, key, environment, token, files, selection)),
                )
                sync_tree(stage)
            publish(stage, home)
    return verify(home, key, environment, token)


def transfer(
    action, home, environment, key_file, archive=None, *, include=(), apply=None, runtime_only=False
):
    require(environment in ENVS, "scope")
    home, key = reviewable(home, key_file)
    require(action == "export" or not (include or runtime_only), "unexpected_options")
    if action == "verify":
        require(not (apply or archive), "unexpected_options")
        return verify(home, key, environment)
    archive = absolute(archive)
    require(not archive.is_relative_to(home) and archive != Path(key_file), "unsafe_path")
    if action == "export":
        return export(home, archive, key, environment, include, apply, runtime_only)
    require(action == "restore", "unexpected_options")
    return restore(home, archive, key, environment, apply)
