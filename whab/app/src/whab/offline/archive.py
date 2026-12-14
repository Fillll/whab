"""Authenticated, streaming backup of a private stopped home. No archive extraction API."""

import hashlib
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from whab.plugins.effect_store import fsync_directory

MAGIC = b"WHAB-OFFLINE-1\n"
LIMIT = 16 * 1024 * 1024
CHUNK = 1024 * 1024
RECEIPT = ".whab-offline.json"


class Refused(ValueError):
    """Only fixed diagnostic codes may cross the CLI boundary."""


def require(ok, code="invalid_state"):
    if not ok:
        raise Refused(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def private(path, *, directory=False):
    info = path.lstat()
    require(
        info.st_uid == os.getuid()
        and (
            stat.S_ISDIR(info.st_mode)
            if directory
            else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        ),
        "unsafe_path",
    )
    return info


def absolute(value):
    path = Path(value)
    require(path.is_absolute() and path == path.resolve() and ".." not in path.parts, "unsafe_path")
    return path


@contextmanager
def reader(path):
    info = private(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        require(os.path.samestat(info, os.fstat(src.fileno())), "changed")
        yield src
        now = private(path)
        require(os.path.samestat(info, now) and info.st_ctime_ns == now.st_ctime_ns, "changed")


def fingerprint(path):
    with reader(path) as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def inventory(home):
    """Reject links, special files, mounted subtrees and unresolved SQLite writers."""
    root = private(home, directory=True)
    require(not root.st_mode & 0o077, "private_home_required")
    result = {}

    def visit(directory):
        for path in sorted(directory.iterdir()):
            if directory == home and path.name in ("run", RECEIPT):
                private(path, directory=path.name == "run")
                continue
            relative = path.relative_to(home).as_posix()
            require(len(result) < 100000 and len(relative) <= 4096 and "\\" not in relative)
            info = path.lstat()
            require(info.st_dev == root.st_dev and info.st_uid == root.st_uid, "unsafe_path")
            if stat.S_ISDIR(info.st_mode):
                require(path.name not in {".git", ".venv", "venv"}, "executable_tree")
                if path.name == "environments" and path.parent.name == "plugin-workers":
                    require(not any(path.iterdir()), "machine_worker_environment")
                result[relative] = None
                visit(path)
            else:
                require(not path.name.endswith(("-wal", "-shm", "-journal")), "unclean_database")
                require(not (info.st_mode & 0o111), "executable_tree")
                result[relative] = [info.st_size, fingerprint(path)]

    visit(home)
    require(
        ".env" in result and not private(home / ".env").st_mode & 0o077, "private_config_required"
    )
    return result


def encrypt(output, key, manifest, files):
    raw = canonical(manifest)
    require(len(raw) <= LIMIT)
    nonce = os.urandom(12)
    cipher = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    cipher.authenticate_additional_data(MAGIC)
    output.write(MAGIC + nonce)
    output.write(cipher.update(len(raw).to_bytes(4) + raw))
    for name, item in sorted(manifest["files"].items()):
        if item is not None:
            with reader(files(name)) as source:
                checksum = hashlib.sha256()
                while chunk := source.read(CHUNK):
                    checksum.update(chunk)
                    output.write(cipher.update(chunk))
                require(checksum.hexdigest() == item[1], "changed")
    output.write(cipher.finalize() + cipher.tag)
    output.flush()
    os.fsync(output.fileno())


@contextmanager
def decrypted(path, key):
    # Even directory names are confidential. Authenticate before parsing any field.
    with reader(path) as source, tempfile.TemporaryFile() as stream:
        require(source.read(len(MAGIC)) == MAGIC, "bad_archive")
        nonce = source.read(12)
        size = source.seek(-16, os.SEEK_END) - len(MAGIC) - len(nonce)
        require(size > 4, "bad_archive")
        cipher = Cipher(algorithms.AES(key), modes.GCM(nonce, source.read(16))).decryptor()
        cipher.authenticate_additional_data(MAGIC)
        source.seek(len(MAGIC) + len(nonce))
        while size:
            chunk = source.read(min(CHUNK, size))
            require(chunk, "bad_archive")
            size -= len(chunk)
            stream.write(cipher.update(chunk))
        stream.write(cipher.finalize())
        stream.seek(0)
        length = int.from_bytes(stream.read(4))
        require(0 < length <= LIMIT, "bad_archive")
        raw = stream.read(length)
        manifest = json.loads(raw)
        require(raw == canonical(manifest) and manifest["format"] == 1, "bad_archive")
        yield manifest, stream


def save(path, data):
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb"
    ) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def unpack(stage, manifest, stream):
    for name, item in sorted(manifest["files"].items()):
        relative = Path(name)
        require(
            relative.parts
            and not relative.is_absolute()
            and ".." not in relative.parts
            and str(relative) == name
            and "\\" not in name
            and relative.parts[0] not in ("run", RECEIPT),
            "unsafe_path",
        )
        dest = stage / relative
        if item is None:
            dest.mkdir(mode=0o700)
            continue
        remaining, expected = item
        require(type(remaining) is int and remaining >= 0, "bad_archive")
        checksum = hashlib.sha256()
        with os.fdopen(os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            while remaining:
                chunk = stream.read(min(CHUNK, remaining))
                require(chunk, "bad_archive")
                remaining -= len(chunk)
                checksum.update(chunk)
                out.write(chunk)
            require(checksum.hexdigest() == expected, "bad_archive")
            out.flush()
            os.fsync(out.fileno())
    require(not stream.read(1), "bad_archive")


def sync_tree(root):
    for directory, _, _ in os.walk(root, topdown=False):
        fsync_directory(directory)
