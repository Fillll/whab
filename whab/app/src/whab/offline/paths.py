"""Map only recognized host paths. Never follow an arbitrary path from an archive."""

import io
import json
import os
from pathlib import Path
from uuid import UUID

from dotenv import dotenv_values
from dotenv.parser import parse_stream

from whab.budgets.container import decode_container
from whab.budgets.document import validate_manifest
from whab.budgets.session import _read_source, container_digest
from whab.tls import validate_tls

from .archive import canonical, fingerprint, require, save
from .identities import ENVS, budget_scope


def configuration(home):
    text = (home / ".env").read_text()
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


def remap(root, files, origin, destination, external):
    """Validate before export and rebase only inside authenticated private staging."""
    found = set()
    primaries = {}
    copies = set()

    def relocate(value, *, optional=False):
        path = Path(value)
        require(
            path.is_absolute() and ".." not in path.parts and str(path) == value,
            "absolute_path_required",
        )
        if path.is_relative_to(origin):
            relative = str(path.relative_to(origin))
            require(
                (optional and relative not in files) or files.get(relative) is not None,
                "missing_reference",
            )
        else:
            require(value in external, "external_budget_needs_consent")
            found.add(value)
            relative = external[value]
        return str(destination / relative)

    def check_file(value, identifier, source=None, original=None):
        path = Path(value)
        if path.is_relative_to(origin):
            path = root / path.relative_to(origin)
        elif root != origin:
            path = root / external[value]
        require(
            path.suffix.lower() == ".whab" and path.stat().st_size <= 50 * 1024 * 1024,
            "budget_file",
        )
        raw = path.read_bytes()
        container = decode_container(raw)
        require(container.manifest["id"] == identifier, "budget_identity")
        content = container_digest(container)
        if source is not None:
            require(
                content in (source["content"], source.get("pending"))
                or (
                    original
                    and original["path"] == value
                    and original["digest"] == fingerprint(path)
                ),
                "stale_primary",
            )
        return content

    for env in ENVS:
        index = root / "budgets" / f"index-{env}.json"
        if not index.exists():
            continue
        entries = json.loads(index.read_bytes())
        require(type(entries) is list and len(entries) <= 1000, "index")
        ids = set()
        for row in entries:
            identifier = row["id"]
            require(
                row.keys() == {"id", "name", "path"}
                and str(UUID(identifier)) == identifier
                and identifier not in ids
                and type(row["name"]) is str
                and 0 < len(row["name"].strip()) <= 100,
                "index",
            )
            ids.add(identifier)
            base = index.parent / identifier / env
            path = row["path"]
            row["path"] = relocate(path)
            require(path not in primaries, "duplicate_path")
            primaries[path] = (identifier, env)
            locations = base / "storage-authority" / "instances.json"
            original = (
                json.loads(locations.read_bytes())["original"] if locations.exists() else None
            )
            check_file(path, identifier, _read_source(base / "source.json"), original)
        if root != origin:
            save(index, canonical(entries))

    for name in files:
        path = root / name
        if name.endswith("/storage-authority/instances.json"):
            state = json.loads(path.read_bytes())
            if state["original"]:
                saved = state["original"]
                saved["path"] = relocate(saved["path"])
                if root != origin:
                    save(path, canonical(state))
        if name.startswith("budgets/") and len(Path(name).parts) == 4:
            identifier, env, _ = budget_scope(Path(name))
            if path.name == "manifest.json":
                require(
                    validate_manifest(json.loads(path.read_bytes()))["id"] == identifier,
                    "budget_identity",
                )
            if path.name == "source.json":
                source = _read_source(path)
                if "manifest" in source:
                    require(source["manifest"]["id"] == identifier, "budget_identity")
            if path.name == "plugin-data.whab":
                check_file(str(origin / name), identifier)
            if path.name == "copies.json":
                rows = json.loads(path.read_bytes())
                require(type(rows) is list and len(rows) <= 20, "copies")
                for row in rows:
                    value = row["path"]
                    require(value not in copies and value not in primaries, "duplicate_path")
                    copies.add(value)
                    row["path"] = relocate(value, optional=row.get("content") is None)
                    if (
                        Path(value).is_relative_to(origin)
                        and str(Path(value).relative_to(origin)) not in files
                    ):
                        continue
                    require(
                        check_file(value, identifier) in (row.get("content"), row.get("pending")),
                        "stale_copy",
                    )
                if root != origin:
                    save(path, canonical(rows))

    config, rows = configuration(root)
    updates = {}
    for key in (
        "WHAB_HOME",
        "WHAB_BUDGET",
        "WHAB_BUDGET_COPIES",
        "WHAB_TLS_CERT_FILE",
        "WHAB_TLS_KEY_FILE",
    ):
        if not config.get(key):
            continue
        value = config[key]
        if key == "WHAB_HOME":
            require(value == str(origin), "configuration")
            updates[key] = str(destination)
        elif key == "WHAB_BUDGET_COPIES":
            updates[key] = os.pathsep.join(relocate(v) for v in value.split(os.pathsep))
        elif key.startswith("WHAB_TLS_") and not Path(value).is_absolute():
            require(".." not in Path(value).parts and value in files, "tls_reference")
        else:
            updates[key] = relocate(value)
    require(found == set(external), "unreferenced_external")
    if root != origin and updates:
        text = ""
        for row in rows:
            if row.key in updates:
                v = updates[row.key]
                require(not any(x in v for x in ("'", "\n", "\r", "\\")), "unsafe_path")
                text += f"{row.key}='{v}'\n"
            else:
                text += row.original.string
        save(root / ".env", text.encode())
    tls = []
    for key, default in (
        ("WHAB_TLS_CERT_FILE", "tls/server.crt"),
        ("WHAB_TLS_KEY_FILE", "tls/server.key"),
    ):
        value = Path(config.get(key) or default)
        tls.append(root / (value.relative_to(origin) if value.is_absolute() else value))
    if (
        any(path.exists() for path in tls)
        or config.get("WHAB_TLS_CERT_FILE")
        or config.get("WHAB_TLS_KEY_FILE")
    ):
        validate_tls(*tls)
    if (root / "tls/ca.key").exists():
        validate_tls(root / "tls/ca.crt", root / "tls/ca.key", authority=True)
    return len(primaries)
