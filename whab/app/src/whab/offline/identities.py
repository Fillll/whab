"""Stopped ownership proof. No provider, worker, recovery or replay is started here."""

import base64
import fcntl
import os
import re
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import UUID

from whab.journal_recovery import _NAMES, _host_lock, _owner
from whab.plugins.effect_store import decode, encode
from whab.plugins.filesystem_identity import filesystem_identity

from .archive import private, require, save

ENVS = ("sandbox", "production")


def budget_scope(relative):
    parts = relative.parts
    if parts[0] != "budgets":
        return "default", None, relative
    require(len(parts) >= 4 and str(UUID(parts[1])) == parts[1] and parts[2] in ENVS, "scope")
    return parts[1], parts[2], Path(*parts[3:])


@contextmanager
def exclusive(home):
    """Cover every environment, outstanding native child and private operation lock."""
    require(not private(home, directory=True).st_mode & 0o077, "private_home_required")
    locks = {}
    with ExitStack() as owners:
        for env in ENVS:
            path = home / "run" / env / "host.lock"
            if path.exists():
                private(path)
            owners.enter_context(_host_lock(home, env))
        root_info = private(home, directory=True)
        host_info = {
            home / "run" / env / "host.lock": private(home / "run" / env / "host.lock")
            for env in ENVS
        }
        for path in sorted(home.rglob("*.lock")):
            require(path.resolve() == path, "unsafe_path")
            if path in {home / "run" / env / "host.lock" for env in ENVS}:
                continue
            info = private(path)
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            owners.callback(os.close, fd)
            require(os.path.samestat(os.fstat(fd), info), "changed")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locks[path] = fd
        yield locks
        require(
            os.path.samestat(root_info, private(home, directory=True))
            and all(os.path.samestat(info, private(path)) for path, info in host_info.items()),
            "changed",
        )
        for path, fd in locks.items():
            require(os.path.samestat(private(path), os.fstat(fd)), "changed")


def journal_scope(relative, scope):
    budget, environment, local = budget_scope(relative)
    env = scope["environment"]
    require(
        environment in (None, env) and scope.get("budget", scope.get("budget_id")) == budget,
        "scope",
    )
    plugin = scope.get("plugin", scope.get("plugin_id"))
    expected = {
        "visual-selection.json": "visual-ui",
        "remote-client.json": "remote-client",
        "storage-writer.json": f"plugin-workers/native-storage/{plugin}/{env}",
        "namespace-effects.json": f"plugin-workers/namespace-effects/{env}/{plugin}",
        "bank-continuations.json": f"plugin-workers/bank-continuations/{env}/{plugin}",
        "storage-upgrade.json": f"plugin-workers/storage/{plugin}",
        "storage-intents.json": f"plugin-workers/storage-intents/{scope.get('instance_id')}",
    }
    if relative.name == "storage-writer.json" and local.parts[0] == "storage-instances":
        local = Path(*local.parts[2:])
    require(str(local.parent) == expected[relative.name], "scope")


def validate_journals(home, files, locks, cipher, *, rebind=False):
    """Only an already authenticated source may be rebound in unpublished staging."""
    result = {}
    for name in files:
        path = home / name
        if path.name.removesuffix(".lock") not in _NAMES:
            continue
        if path.name.endswith(".lock"):
            require(name[:-5] in files, "orphan_lock")
            continue
        lock = path.with_name(path.name + ".lock")
        fd = locks[lock]
        info = os.fstat(fd)
        require(not (info.st_mode | private(path).st_mode) & 0o077, "unsafe_path")
        token = os.pread(fd, 65, 0)
        require(re.fullmatch(rb"[0-9a-f]{32}\n", token), "journal_token")
        require(path.stat().st_size <= 128 * 1024 * 1024, "journal")
        raw = path.read_bytes()
        record = decode(raw, 128 * 1024 * 1024)
        require(
            record.keys() == {"format", "scope", "body", "lock", "revision"}
            and type(record["format"]) is int
            and record["format"] in (1, 2)
            and type(record["revision"]) is int
            and 0 <= record["revision"] < 2**53,
            "journal",
        )
        validate, limit = _owner(path.name, record)
        require(len(raw) <= limit, "journal")
        journal_scope(Path(name), record["scope"])
        validate(record["body"])
        if path.name == "bank-continuations.json":
            for row in record["body"]["records"]:
                for field in ("input", "response", "result", "native_request"):
                    if row.get(field) is not None:
                        aad = encode(
                            {
                                "scope": record["scope"],
                                "generation": row["generation"],
                                "id": row["id"],
                                "stage": field,
                            },
                            4096,
                        )
                        cipher.open(base64.b64decode(row[field], validate=True), aad)
        expected = {"token": token[:-1].decode(), "inode": str(info.st_ino)}
        volume = filesystem_identity(fd)
        require(record["lock"]["token"] == expected["token"], "journal_token")
        if rebind:
            record["format"] = 2 if volume else 1
        if record["format"] == 2:
            require(volume, "journal_volume")
            expected["volume"] = volume
        else:
            expected["device"] = str(info.st_dev)
        if rebind:
            record["lock"] = expected
            save(path, encode(record, limit))
        require(expected == record["lock"], "journal_identity")
        result[name] = record
    return result
