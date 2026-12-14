"""Select stopped runtime state before opening files or acquiring operation locks."""

import io
import os
import stat
from pathlib import Path

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from whab.journal_recovery import _NAMES

from .archive import RECEIPT, fingerprint, private, reader, require

ENVS = ("sandbox", "production")

# Host-owned state. Never infer this list from currently enabled plugins or recent
# budgets. Disabled, pending and archived state must also make the round trip.
_RUNTIME = {
    "budgets",
    "data",
    "jobs",
    "tls",
    "plugin-workers",
    "plugin-recovery-archive",
    "visual-ui",
    "remote-client",
    "storage-authority",
    "storage-instances",
    "relocated-budgets",
}
_FILES = {
    ".env",
    "plugins.json",
    ".plugin-recovery.lock",
    "settings.json",
    "custom-settings.json",
}
# These are names at the *outer* checkout boundary only. A plugin's data file
# called README.md, for example, is still data.
_SOURCE = {
    "app",
    "docs",
    "launchers",
    "src",
    "devtools",
    "plugins",
    "scripts",
    "tests",
    ".github",
    ".build",
    "build",
    "dist",
}
_OPAQUE = {
    ".venv",
    "venv",
    ".git",
    "WHAB.app",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "htmlcov",
    "cache",
}
_SOURCE |= _OPAQUE
_METADATA = {
    ".env.example",
    ".gitignore",
    "AGENTS.md",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "architecture.md",
    "conftest.py",
    "pyproject.toml",
    ".coverage",
    "coverage.xml",
    "WHAB.pkg",
    "WHAB.dmg",
    "whab.log",
    "whab.pid",
    "whab.sock",
}


def root_info(home, runtime_only):
    info = private(home, directory=True)
    # Legacy checkouts can be searchable. No other principal may replace
    # runtime roots. The destination always uses the ordinary private policy.
    require(not info.st_mode & (0o022 if runtime_only else 0o077), "private_home_required")
    return info


def configuration(home):
    path = home / ".env"
    info = private(path)
    require(not info.st_mode & 0o077 and info.st_size <= 1024 * 1024, "private_config_required")
    with reader(path) as stream:
        text = stream.read().decode("utf-8")
    rows = list(parse_stream(io.StringIO(text)))
    keys = [item.key for item in rows if item.key]
    require(
        not any(item.error for item in rows)
        and len(keys) == len(set(keys))
        and "\x00" not in text
        and "${" not in text,
        "configuration",
    )
    return dotenv_values(stream=io.StringIO(text), interpolate=False), rows


def _custom_tls(home):
    config, _ = configuration(home)
    paths = set()
    for key in ("WHAB_TLS_CERT_FILE", "WHAB_TLS_KEY_FILE"):
        if value := config.get(key):
            path = home / value
            require(path.is_relative_to(home) and ".." not in path.parts, "tls_reference")
            paths.add(path)
    return paths


def check_copy_location(relative):
    # Pending copies need not exist yet. They must never be silently recreated
    # inside a tree omitted by the export.
    require(
        relative.parts
        and relative.parts[0] not in _SOURCE | {"run"}
        and not relative.parts[0].endswith(".egg-info"),
        "missing_reference",
    )


def _check_checkout(tree):
    """Check names only. Never open, import or lock source or follow aliases."""
    device = tree.lstat().st_dev
    pending = [tree]
    visited = 0
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                visited += 1
                require(visited <= 100000, "ambiguous_entry")
                name = entry.name
                if name in _OPAQUE or name.endswith(".egg-info"):
                    continue
                # Source packages can themselves be named budgets or data.
                # A second home at the old launch location is ambiguous.
                if directory == tree and tree.name in {
                    "app",
                    "docs",
                    "launchers",
                    "cache",
                    "build",
                    "dist",
                    ".build",
                }:
                    require(name not in _RUNTIME | _FILES, "nested_runtime")
                require(
                    name
                    not in _NAMES
                    | {
                        ".env",
                        "plugins.json",
                        ".plugin-recovery.lock",
                        "index-sandbox.json",
                        "index-production.json",
                    }
                    and not name.startswith((".whab-", ".plugins-"))
                    and not name.lower().endswith(
                        (".whab", ".sqlite", ".sqlite3", ".db", ".bak", ".key")
                    )
                    and ".whab." not in name.lower(),
                    "nested_runtime",
                )
                if tree.name != "cache" and entry.is_dir(follow_symlinks=False):
                    require(entry.stat(follow_symlinks=False).st_dev == device, "unsafe_path")
                    pending.append(Path(entry.path))


def _excluded(home, path):
    if path.name == ".DS_Store" and path.relative_to(home).parts[0] not in _RUNTIME:
        private(path)
        return True
    if path.parent != home:
        return False
    if (
        path.name in _METADATA
        or path.name.startswith((".whab-", "whab-"))
        and path.suffix in {".pid", ".sock"}
    ):
        require(not path.is_dir() and not path.is_symlink(), "ambiguous_entry")
        return True
    if path.name not in _SOURCE and not path.name.endswith(".egg-info"):
        return False
    if (path.name in {".venv", "venv", ".git"} and path.is_symlink()) or (
        path.name == ".git" and path.is_file()
    ):
        return True
    require(path.is_dir() and not path.is_symlink(), "ambiguous_entry")
    if path.name not in _OPAQUE or path.name == "cache":
        _check_checkout(path)
    return True


def _runtime_file(home, path, tls):
    relative = path.relative_to(home)
    if relative.parts[0] in _RUNTIME:
        return len(relative.parts) > 1
    if path in tls or path.suffix.lower() == ".whab":
        return True
    if relative.parts[0] == "settings" and path.suffix in {".json", ".toml", ".ini"}:
        return True
    return path.parent == home and (
        path.name in _FILES
        or (
            path.name.startswith((".whab-", ".plugins-"))
            and path.suffix.lower() not in {".py", ".pyc", ".sh", ".so", ".dylib", ".whl", ".js"}
        )
    )


def members(home, *, runtime_only=False):
    """Prune checkout trees before reading contents. Validate every selected ancestor."""
    root = root_info(home, runtime_only)
    tls = _custom_tls(home) if runtime_only else set()
    visited = 0

    def visit(directory):
        nonlocal visited
        count = 0
        for path in sorted(directory.iterdir()):
            if directory == home and path.name in ("run", RECEIPT):
                private(path, directory=path.name == "run")
                continue
            if runtime_only and _excluded(home, path):
                continue
            relative = path.relative_to(home)
            visited += 1
            require(visited <= 100000 and len(str(relative)) <= 4096 and "\\" not in str(relative))
            info = path.lstat()
            require(info.st_dev == root.st_dev and info.st_uid == root.st_uid, "unsafe_path")
            if runtime_only:
                require(not info.st_mode & 0o022, "unsafe_path")
            if stat.S_ISDIR(info.st_mode):
                require(path.name not in {".git", ".venv", "venv"}, "executable_tree")
                if path.name == "environments" and path.parent.name == "plugin-workers":
                    require(not any(path.iterdir()), "machine_worker_environment")
                if runtime_only and relative.parts[0] not in _RUNTIME:
                    require(path.name not in _FILES | _SOURCE, "ambiguous_entry")
                yield path, None
                yield from visit(path)
            else:
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe_path")
                require(not path.name.endswith(("-wal", "-shm", "-journal")), "unclean_database")
                require(not info.st_mode & 0o111, "executable_tree")
                if runtime_only:
                    require(_runtime_file(home, path, tls), "unclassified_entry")
                yield path, info.st_size
            count += 1
        if runtime_only and directory != home and not count:
            require(
                directory.relative_to(home).parts[0] in _RUNTIME | {"settings"},
                "unclassified_entry",
            )

    yield from visit(home)


def inventory(home, *, runtime_only=False):
    result = {}
    for path, size in members(home, runtime_only=runtime_only):
        name = path.relative_to(home).as_posix()
        result[name] = None if size is None else [size, fingerprint(path)]
    require(
        ".env" in result and not private(home / ".env").st_mode & 0o077, "private_config_required"
    )
    return result
