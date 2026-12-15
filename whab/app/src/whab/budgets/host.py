"""One application hosts isolated budgets and their plugin runtimes."""

import asyncio
import base64
import binascii
import copy
import json
import shutil
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from whab.domain.errors import StoreError
from whab.domain.money import currency_code
from whab.plugins import PluginError
from whab.plugins.configuration import read_selection
from whab.web.navigation import budget_key, page_url, valid_route_key
from whab.web.schemas import valid_month

from .aliases import RouteAliases
from .container import decode_container, encode_container
from .credentials import encrypt_credentials
from .document import atomic_write, encode_bundle, new_manifest
from .runtime import RuntimeTransitionError
from .session import BudgetSession, container_digest

COOKIE = "whab-budget"
_CONTROL_PATHS = frozenset({"/api/plugins/runtime", "/api/plugins/runtime/cleanup", "/api/plugins/catalog", "/api/plugins/management/recover", "/api/storage/status", "/api/storage/recover", "/api/storage/copies", "/api/storage/remote/status", "/api/storage/remote/selection", "/api/storage/remote/recover", "/api/storage/remote/finish", "/api/ui/status", "/api/ui/recover", "/api/ui/views"})


def runtime_control(path):
    return path in _CONTROL_PATHS or path.startswith(("/api/ui/views/", "/api/local/v1/"))


def request_password(request):
    """Read an explicitly supplied password without putting it in a URL or body."""
    value = request.headers.get("x-budget-password")
    encoding = request.headers.get("x-budget-password-encoding")
    if value is None:
        if encoding is not None:
            raise StoreError("Supply a budget password with its encoding header.")
        return None
    try:
        if len(value) > 8192:
            raise ValueError
        if encoding == "base64":
            password = base64.b64decode(value, validate=True).decode("utf-8")
        elif encoding is None:
            value.encode("ascii")
            password = value
        else:
            raise ValueError
        if len(password.encode("utf-8")) > 4096:
            raise ValueError
        return password
    except (ValueError, UnicodeError, binascii.Error):
        raise StoreError("Use a valid ASCII password header or UTF-8 password encoded as base64.") from None


class NameBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)


class CopyBody(NameBody):
    path: str = Field(min_length=1, max_length=4096)


class PluginDataBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    settings: dict | None = None
    state: dict | None = None


class BudgetHost:
    def __init__(self, settings, *, original_settings=None):
        self.settings = settings
        # A portable startup overrides storage, UI and plugins for its own budget only.
        self._original = replace(original_settings or settings, budget_path=None, copy_paths=(), budget_password=None)
        self._original_instance = None
        self.applications = {}
        self.contexts = []
        self.default_id = "default"
        self._legacy_export = None
        self._exports = {}
        self._open_lock = asyncio.Lock()
        self._connection_lock = asyncio.Lock()
        self._recent_path = settings.home / "budgets" / f"index-{settings.plaid_env}.json"
        self.recent = self._read_recent()
        self.route_aliases = RouteAliases(settings.home / "budgets" / f"routes-{settings.plaid_env}.json")

    def _budget_aliases(self):
        names = {identifier: entry["name"] for identifier, entry in self.recent.items()}
        names.update({identifier: session.name if session else "My budget" for identifier, (_, session) in list(self.applications.items())})
        reserved = {identifier: identifier for identifier in names}
        reserved.update(home="default", demo="demo")
        return self.route_aliases.update("budgets", [{"id": identifier, "name": name} for identifier, name in names.items()], reserved=reserved)

    def route_key(self, identifier):
        if identifier == "demo":
            return "demo"
        return self._budget_aliases().get(identifier, budget_key(identifier))

    def resolve_key(self, key):
        if key == "demo":
            return self.default_id
        if key == "home":
            return "default"
        self._budget_aliases()
        if key in self.applications or key in self.recent:
            return key
        return self.route_aliases.resolve("budgets", key)

    def budget_route_keys(self, identifier):
        if identifier == "demo":
            return ["demo"]
        self._budget_aliases()
        return list(dict.fromkeys([budget_key(identifier), *self.route_aliases.aliases("budgets", identifier)]))

    def account_slugs(self, identifier, workspace, accounts):
        return self.route_aliases.update(f"accounts:{identifier}:{workspace}", accounts)

    def resolve_account_slug(self, identifier, workspace, slug):
        return self.route_aliases.resolve(f"accounts:{identifier}:{workspace}", slug)

    def _read_recent(self):
        if not self._recent_path.exists():
            return {}
        try:
            with self._recent_path.open("rb") as source:
                raw = source.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError()
            entries = json.loads(raw)
            if type(entries) is not list or len(entries) > 1000:
                raise ValueError()
            result = {}
            for entry in entries:
                if (
                    type(entry) is not dict or entry.keys() != {"id", "name", "path"}
                    or type(entry["id"]) is not str or str(UUID(entry["id"])) != entry["id"]
                    or entry["id"] in result
                    or type(entry["name"]) is not str or not entry["name"].strip()
                    or len(entry["name"]) > 100 or "\x00" in entry["name"]
                    or type(entry["path"]) is not str or len(entry["path"]) > 4096
                    or "\x00" in entry["path"] or not Path(entry["path"]).is_absolute()
                ):
                    raise ValueError()
                result[entry["id"]] = entry
            return result
        except (ValueError, TypeError, AttributeError, OSError):
            raise StoreError("The recent budget list is unreadable. Repair its device-local index before opening WHAB.") from None

    def _remember(self, session):
        entry = {"id": session.id, "name": session.name, "path": str(session.path)}
        updated = {key: value for key, value in self.recent.items() if key != session.id}
        updated[session.id] = entry
        updated = dict(list(updated.items())[-1000:])
        raw = json.dumps(list(updated.values())).encode()
        while len(raw) > 1024 * 1024:
            updated.pop(next(iter(updated)))
            raw = json.dumps(list(updated.values())).encode()
        try:
            atomic_write(self._recent_path, raw)
        except OSError:
            raise StoreError("The recent budget list could not be saved. Check this device's runtime directory.") from None
        self.recent = updated

    def register(self, app, session):
        budget_id = session.id if session else "default"
        self.default_id = budget_id
        self.applications[budget_id] = (app, session)
        # A command-line-opened budget is already active. Remember it in memory;
        # ordinary open/activate requests persist the registry after startup.
        if session:
            self.recent[budget_id] = {"id": budget_id, "name": session.name, "path": str(session.path)}

    async def remember_current(self):
        """Persist the startup budget only after its services started successfully."""
        async with self._open_lock:
            _, session = self.applications[self.default_id]
            if session:
                await run_in_threadpool(self._remember, session)

    async def _probe_original(self):
        """Called under _open_lock. Pin the first proved identity for this owner."""
        from .storage_upgrade import existing_builtin_instance

        if self._original_instance is None:
            self._original_instance = await run_in_threadpool(existing_builtin_instance, self._original)
        return self._original_instance

    async def local_catalog(self):
        if "default" in self.applications:
            return self.list(self.default_id)
        async with self._open_lock:
            result = self.list(self.default_id)
            if "default" not in self.applications:
                try:
                    if await self._probe_original():
                        result["budgets"].append({"id": "default", "name": "My budget", "active": False})
                except (ValueError, OSError):
                    # An unavailable original must not block access to a named budget.
                    pass
            return result

    async def activate_original(self):
        async with self._open_lock:
            if "default" not in self.applications:
                await self._start(None)

    async def discover_connections(self, provider):
        """Migrate dormant/disabled budgets using public storage, without bank HTTP."""
        unavailable = []
        identity_keys = next((app.state.bank_lifecycle.profile_keys[provider]
            for app, _ in self.applications.values() if app.state.bank_lifecycle.profile_keys.get(provider)), ())
        async with self._connection_lock, self._open_lock:
            for identifier in sorted(set(self.recent) | set(self.applications) | {'default'}):
                try:
                    current = self.applications.get(identifier)
                    if current is not None:
                        await run_in_threadpool(current[0].state.bank_lifecycle.migrate_connections, provider, identity_keys)
                        continue
                    session = None
                    if identifier != 'default':
                        session = await run_in_threadpool(BudgetSession.open, self.settings.home,
                            self.settings.plaid_env, self.recent[identifier]['path'])
                        if session.id != identifier:
                            raise StoreError('Budget identity changed.')
                    app = await self._child_app(session, maintenance=True)
                    if app is None:
                        continue
                    async with app.router.lifespan_context(app):
                        if app.state.bank_lifecycle.allow_banks:
                            await run_in_threadpool(app.state.bank_lifecycle.migrate_connections, provider, identity_keys)
                except Exception:
                    unavailable.append(identifier)
        return unavailable

    async def bank_event(self, source_budget, provider, item, sync, reconnect):
        source = self.applications.get(source_budget)
        if source is None:
            return
        connections = source[0].state.bank_lifecycle.connections
        record = await run_in_threadpool(connections.get, provider, item)
        if reconnect:
            await run_in_threadpool(connections.update, provider, item, status='reconnect',
                error='The bank connection requires a scoped update through its provider.')
        if not sync:
            return
        for identifier, state in record['attachments'].items():
            if identifier == source_budget or state != 'attached':
                continue

            try:
                await self.activate(identifier)
                app = self.applications[identifier][0]
                bank = app.state.banks.get(provider)
                if bank is not None and app.state.bank_jobs.automatic(provider):
                    await bank.notify_sync(item)
            except Exception:
                # An unavailable budget retains its cursor; its next scheduled or
                # explicit sync replays all updates from that cursor.
                continue

    def active_bank(self, provider):
        return next((app.state.banks[provider] for app, _ in self.applications.values()
                     if provider in app.state.banks), None)

    async def close(self):
        async with self._open_lock:
            failure = None
            for context in reversed(self.contexts):
                try:
                    await context.__aexit__(None, None, None)
                except Exception as error:
                    failure = failure or error
            self.contexts.clear()
            if failure:
                raise failure

    async def open(self, raw=None, name=None, as_copy=False, password=None):
        async with self._open_lock:
            return await self._open(raw=raw, name=name, as_copy=as_copy, password=password)

    async def create_empty(self, name, path=None):
        """Create a separate empty local authority without inheriting features."""
        manifest = new_manifest(name, storage="sqlite")
        name = manifest["name"]
        async with self._open_lock:
            if name.casefold() in {"default", "demo", "budget", "plugin", "api", "budget_name"}:
                raise StoreError("Choose a budget name other than a reserved command or workspace name.")
            if any(name.casefold() in {row["name"].casefold(), row["id"].casefold()}
                   for row in self.list(self.default_id)["budgets"]):
                raise StoreError("That budget name is already registered. Choose another name or use its existing ID.")
            if path is not None:
                path = Path(path).expanduser()
                if not path.is_absolute() or path.suffix.lower() != ".whab":
                    raise StoreError("Choose an absolute .whab file location.")
                if path.exists():
                    raise StoreError("Choose an unused budget file location.")
            session = BudgetSession.create(self.settings.home, self.settings.plaid_env, name, storage="sqlite", path=path)
            # BudgetSession's first save also refuses a file created after the
            # existence check; creation never grants overwrite authority.
            await self._start(session)
            return {"id": session.id, "name": session.name, "path": str(session.path), "storage": "sqlite"}

    async def activate(self, budget_id, password=None):
        async with self._open_lock:
            if budget_id in self.applications:
                _, session = self.applications[budget_id]
                if session:
                    await run_in_threadpool(self._remember, session)
                return
            entry = self.recent.get(budget_id)
            if entry is None:
                raise HTTPException(404, "Open this budget file before selecting it.")
            session = await run_in_threadpool(
                BudgetSession.open, self.settings.home, self.settings.plaid_env, entry["path"],
                password=password,
            )
            if session.id != budget_id:
                raise StoreError("The saved budget file now contains a different budget. Open the intended file explicitly.")
            await self._start(session)

    async def _open(self, raw=None, name=None, as_copy=False, password=None):
        if raw is not None:
            container = await run_in_threadpool(decode_container, raw, password=password)
            manifest = container.manifest
            if as_copy:
                manifest["id"] = str(uuid4())
                if container.legacy_ledger is not None:
                    raw = await run_in_threadpool(encode_bundle, manifest, container.legacy_ledger)
                else:
                    credential_blob = await run_in_threadpool(encrypt_credentials, manifest["id"], container.credentials, password) if container.credential_blob is not None else None
                    raw = await run_in_threadpool(encode_container, manifest, container.files, credential_blob)
                container = await run_in_threadpool(decode_container, raw, password=password)
            budget_id = manifest["id"]
            if budget_id in self.applications:
                _, current = self.applications[budget_id]
                current_container = await run_in_threadpool(
                    lambda: decode_container(current.bundle(preserve_credentials=True), password=current.password),
                )
                if container_digest(container) != container_digest(current_container):
                    raise StoreError("A different revision of this budget is already open. Open this file as a separate budget to keep both revisions.")
                return current
            path = self.settings.home / "budgets" / budget_id / self.settings.plaid_env / "opened.whab"
            if path.exists():
                try:
                    previous = decode_container(path.read_bytes(), password=password)
                except StoreError:
                    raise StoreError("The saved budget could not be verified as this credential revision. Open this file as a separate budget to keep both revisions.") from None
                if container_digest(container) != container_digest(previous):
                    raise StoreError("A different saved revision of this budget is already on this device. Open this file as a separate budget to keep both revisions.")
            await run_in_threadpool(atomic_write, path, raw)
            session = BudgetSession(
                self.settings.home, self.settings.plaid_env, manifest, path=path,
                ledger=container.legacy_ledger, files=container.files,
                credentials=container.credentials, credential_blob=container.credential_blob,
                password=password,
            )
        else:
            session = BudgetSession.create(
                self.settings.home, self.settings.plaid_env, name,
                self.settings.plugins, "sqlite",
            )
        await self._start(session)
        return session

    async def import_new(self, source_id, plugin_id, fingerprint, data, operation, name="Imported budget"):
        """Create an isolated import target; a durable operation identity makes retries safe."""
        try:
            if str(UUID(operation)) != operation:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise StoreError("Choose a valid import operation ID.") from None
        async with self._open_lock:
            target = self.settings.home / "budgets" / operation / self.settings.plaid_env
            receipt_path = target / "import-operation.json"
            identity = {"source": source_id, "plugin": plugin_id, "fingerprint": fingerprint}
            resumed = receipt_path.exists()
            if resumed:
                try:
                    with receipt_path.open("rb") as source:
                        saved = json.loads(source.read(4097))
                except (OSError, ValueError):
                    raise StoreError("The import operation record could not be read. Preserve this budget before trying another import.") from None
                if saved != identity:
                    raise HTTPException(409, "This import operation belongs to another export. Preview the intended export again.")
            elif target.exists() or operation in self.applications or operation in self.recent:
                raise HTTPException(409, "This import operation is already in use. Preview this export again.")

            def load_session():
                saved_path = target / "budget.whab"
                if resumed and saved_path.exists():
                    session = BudgetSession.open(self.settings.home, self.settings.plaid_env, saved_path)
                    if session.id != operation or session.manifest["storage"] != "sqlite":
                        raise StoreError("The import target no longer matches this operation.")
                    return session
                manifest_path = target / "manifest.json"
                if resumed and manifest_path.exists():
                    try:
                        with manifest_path.open("rb") as source:
                            manifest = json.loads(source.read(2 * 1024 * 1024 + 1))
                    except (OSError, ValueError):
                        raise StoreError("The import target's saved manifest could not be read.") from None
                    if type(manifest) is not dict or manifest.get("id") != operation or manifest.get("storage") != "sqlite":
                        raise StoreError("The import target no longer matches this operation.")
                else:
                    manifest = new_manifest(name, (*self.settings.plugins, plugin_id), "sqlite")
                    manifest["id"] = operation
                return BudgetSession(self.settings.home, self.settings.plaid_env, manifest)

            result = None

            async def populate(app):
                nonlocal result
                importer = getattr(app.state.tracked_store, "import_workspace", None)
                if not callable(importer):
                    raise StoreError("The new budget's storage plugin does not support file imports.")
                result = await run_in_threadpool(importer, "personal", plugin_id, fingerprint, data)
                if app.state.budget_session.status != "saved":
                    raise StoreError("The imported budget could not be saved. Check this device's runtime directory and retry.")

            if operation in self.applications:
                await populate(self.applications[operation][0])
            else:
                try:
                    session = await run_in_threadpool(load_session)
                    if not resumed:
                        await run_in_threadpool(atomic_write, receipt_path, json.dumps(identity).encode())
                    await self._start(session, prepare=populate)
                except Exception as error:
                    # No catalog entry is published until parsing, importing and
                    # checkpointing succeed. Preserve interrupted prior attempts.
                    if not resumed:
                        await run_in_threadpool(shutil.rmtree, target, True)
                        try:
                            await run_in_threadpool(target.parent.rmdir)
                        except OSError:
                            pass
                    self._exports.pop(operation, None)
                    if isinstance(error, OSError):
                        raise StoreError("The imported budget could not be saved. Check this device's runtime directory and retry.") from None
                    raise
            return {
                **result, "id": operation,
                "url": page_url(self.route_key(operation), "accounts", currency=data.currency),
                "opened": True,
            }

    async def _child_app(self, session, *, maintenance=False):
        from whab.app import create_app

        instance = None
        if session is None:
            instance = await self._probe_original()
            if instance is None:
                return None
            selected = await run_in_threadpool(read_selection, self._original.home)
            settings = self._original if selected is None else replace(self._original, plugins=selected)
        else:
            settings = replace(self.settings, budget_path=session.path, storage=session.manifest["storage"], plugins=session.selection, copy_paths=())
        return await run_in_threadpool(create_app, settings=settings, budget_session=session, budget_host=self,
                                       _child=True, _bank_maintenance=maintenance, _existing_default=instance)

    async def _start(self, session, prepare=None):
        app = await self._child_app(session)
        if app is None:
            raise HTTPException(404, "Budget not found")
        context = app.router.lifespan_context(app)
        await context.__aenter__()
        try:
            if prepare is not None:
                await prepare(app)
            if session is not None:
                await run_in_threadpool(self._remember, session)
        except Exception:
            await context.__aexit__(None, None, None)
            raise
        self.contexts.append(context)
        self.applications[session.id if session else "default"] = (app, session)

    def list(self, current_id):
        entries = {key: {"id": key, "name": entry["name"], "active": key == current_id} for key, entry in self.recent.items()}
        entries.update({
            key: {"id": key, "name": session.name if session else "My budget", "active": key == current_id}
            for key, (_, session) in self.applications.items()
        })
        return {"budgets": [
            entry for entry in entries.values()
        ]}

    def router(self, store, settings, session, storage_config=None, *, storage_file_exports=False, namespace_effects=None):
        router = APIRouter()
        current_id = session.id if session else "default"

        def bundle_bytes(workspace, include_credentials, password):
            storage_id = session.manifest["storage"] if session else (store.storage_plugin_id or settings.storage)
            if workspace == "demo":
                if include_credentials:
                    raise StoreError("Demo budget downloads cannot include connection credentials.")
                snapshot = getattr(store, "export_budget", None)
                if not callable(snapshot):
                    raise StoreError("This storage plugin cannot export the demo budget.")
                images = getattr(store, "receipt_ids", None)
                if storage_file_exports or (callable(images) and images("demo")):
                    exporter = getattr(store, "export_budget_files", None)
                    if not callable(exporter):
                        raise StoreError("This storage plugin cannot export receipt images with the demo budget.")
                    # The storage capability exports a sanitized workspace image;
                    # a fresh identity never carries personal plugin data or credentials.
                    manifest = new_manifest("Demo budget", storage=storage_id)
                    return encode_container(manifest, {
                        f"plugins/{storage_id}/{name}": raw
                        for name, raw in exporter("demo").items()
                    })
                # Demo is a separate ledger, not the active portable budget's
                # identity, plugin data or remote connection reference.
                return encode_bundle(new_manifest("Demo budget"), snapshot("demo"))
            document = session
            if document is None:
                if self._legacy_export is None or self._legacy_export.manifest["storage"] != storage_id:
                    self._legacy_export = BudgetSession.create(settings.home, settings.plaid_env, "My budget", settings.plugins, storage_id)
                document = self._legacy_export
                document.store = store
                document.storage_config = storage_config or {}
            return document.bundle(include_credentials=include_credentials, password=password)

        def export_bytes(workspace, include_credentials, password):
            with store.lock:
                return bundle_bytes(workspace, include_credentials, password)

        self._exports[current_id] = export_bytes

        def download(raw):
            return Response(raw, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="budget.whab"'})

        def activate(budget_id):
            response = JSONResponse({"id": budget_id, "opened": True, "url": page_url(self.route_key(budget_id))})
            response.set_cookie(COOKIE, budget_id, httponly=True, samesite="strict", secure=True)
            return response

        @router.get("/budget-recovery")
        def recover():
            response = RedirectResponse("/", status_code=303)
            response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=True)
            return response

        @router.get("/api/budgets")
        async def list_budgets(request: Request):
            if "whab.budget_key" in request.scope:
                result = await self.local_catalog()
                identifier = request.scope["whab.budget_id"]
                aliases = await run_in_threadpool(self._budget_aliases)
                for entry in result["budgets"]:
                    entry["url"] = page_url(aliases.get(entry["id"], budget_key(entry["id"])))
                    entry["active"] = entry["id"] == identifier
                result["budgets"].append({"id": "demo", "name": "Demo budget", "active": identifier == "demo", "url": page_url("demo")})
                return result
            return self.list(current_id)

        @router.get("/api/budget")
        def current(request: Request):
            storage_id = session.manifest["storage"] if session else (store.storage_plugin_id or settings.storage)
            if request.scope.get("whab.budget_key") == "demo":
                return {"id": "demo", "name": "Demo budget", "portable": False, "storage": storage_id, "copies": [], "plugins": [], "missingPlugins": []}
            if session:
                return session.projection()
            return {"id": "default", "name": "My budget", "portable": False, "storage": storage_id, "copies": [], "plugins": list(settings.plugins), "missingPlugins": []}

        @router.post("/api/budget/new")
        async def new(body: NameBody):
            opened = await self.open(name=body.name)
            return activate(opened.id)

        @router.post("/api/budget/open")
        async def open_budget(request: Request, as_copy: bool = False):
            opened = await self.open(raw=await request.body(), as_copy=as_copy, password=request_password(request))
            return activate(opened.id)

        @router.post("/api/budgets/{budget_id}/activate")
        async def select(budget_id: str, request: Request):
            if budget_id == "demo":
                return JSONResponse({"id": "demo", "opened": True, "url": page_url("demo")})
            if budget_id == "default" and "whab.budget_key" in request.scope:
                await self.activate_original()
            else:
                await self.activate(budget_id, password=request_password(request))
            return activate(budget_id)

        @router.get("/api/budget/export")
        def export(request: Request, include_credentials: bool = False, workspace: Literal["personal", "demo"] = "personal"):
            return download(export_bytes(workspace, include_credentials, request_password(request)))

        @router.get("/api/budgets/{budget_id}/export")
        async def export_budget(budget_id: str, request: Request, include_credentials: bool = False, workspace: Literal["personal", "demo"] = "personal"):
            if "whab.budget_id" in request.scope and request.scope["whab.budget_id"] != budget_id:
                raise HTTPException(400, "Budget does not match this download address.")
            password = request_password(request)
            if budget_id not in self.applications:
                await self.activate(budget_id, password=password)
            application, _session = self.applications[budget_id]
            runtime = application.state.budget_runtime
            async with runtime.request():
                raw = await run_in_threadpool(self._exports[budget_id], workspace, include_credentials, password)
            return download(raw)

        @router.post("/api/budget/save")
        def save():
            if session is None:
                raise HTTPException(400, "Open a portable budget before saving copies.")
            session.checkpoint()
            return session.projection()

        @router.post("/api/budget/copies")
        def add_copy(body: CopyBody):
            if session is None:
                raise HTTPException(400, "Open a portable budget before adding a save destination.")
            session.add_copy(body.name, body.path)
            return session.projection()

        @router.get("/api/budget/plugins/{plugin_id}")
        def plugin_data(plugin_id: str):
            with store.lock:
                record = session.plugin_record(plugin_id) if session else None
                if record is None:
                    raise HTTPException(404, "Plugin is not part of this portable budget.")
                return copy.deepcopy(record)

        @router.put("/api/budget/plugins/{plugin_id}")
        def save_plugin_data(plugin_id: str, body: PluginDataBody):
            if session is None:
                raise HTTPException(400, "Open a portable budget before saving its plugin data.")
            with store.lock:
                handled = namespace_effects is not None and namespace_effects.save_plugin_data(
                    session, plugin_id, settings=body.settings, state=body.state)
                if not handled:
                    session.save_plugin_data(plugin_id, settings=body.settings, state=body.state)
                return copy.deepcopy(session.plugin_record(plugin_id))

        return router


class BudgetRuntimeRequests:
    """Pin one generation through the entire ASGI response, including threads."""

    def __init__(self, app, runtime):
        self.app = app
        self.runtime = runtime

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or runtime_control(scope["path"]):
            await self.app(scope, receive, send)
            return
        try:
            async with self.runtime.request():
                await self.app(scope, receive, send)
        except RuntimeTransitionError as error:
            await JSONResponse({"error": str(error), "code": error.code}, status_code=503,
                               headers={"Cache-Control": "no-store"})(scope, receive, send)


class BudgetDispatch:
    def __init__(self, app, host):
        self.app = app
        self.host = host

    async def _dispatch(self, target, identifier, scope, receive, send):
        if scope["type"] != "http" or runtime_control(scope["path"]):
            await target(scope, receive, send)
            return
        # A catalog download deliberately reaches the default controller before
        # password validation opens its requested budget. Pin that controller;
        # the export handler acquires the requested runtime after activation.
        application, _session = self.host.applications.get(identifier, self.host.applications[self.host.default_id])
        runtime = getattr(application.state, "budget_runtime", None)
        if runtime is None:
            await target(scope, receive, send)
            return
        try:
            async with runtime.request():
                await target(scope, receive, send)
        except RuntimeTransitionError as error:
            await JSONResponse({"error": str(error), "code": error.code}, status_code=503,
                               headers={"Cache-Control": "no-store"})(scope, receive, send)

    def _local(self, scope):
        headers = dict(scope.get("headers", ()))
        try:
            hostname = urlsplit("http://" + headers.get(b"host", b"").decode("latin-1")).hostname
        except ValueError:
            return False
        origin = headers.get(b"origin")
        origins = {f"https://{host}:{self.host.settings.port}".encode() for host in ("localhost", "127.0.0.1")}
        return (
            hostname in {"localhost", "127.0.0.1"}
            and (origin is None or origin in origins)
            and headers.get(b"sec-fetch-site") != b"cross-site"
        )

    @staticmethod
    async def _unavailable(scope, receive, send, reason=None):
        message = reason or "This budget is unavailable. Select or reopen its file before continuing."
        response = (
            JSONResponse({"error": message}, status_code=409)
            if scope["path"].startswith("/api/") or "/api/" in scope["path"]
            else HTMLResponse(
                f'<h1>Budget unavailable</h1><p>{escape(message)}</p>'
                '<a href="/budget-recovery">Return to the startup budget</a>', status_code=409,
            )
        )
        response.headers["Cache-Control"] = "no-store"
        await response(scope, receive, send)

    async def _scoped(self, scope, receive, send):
        # Scoped routes are always local, even if their tail resembles a public
        # webhook. Check this before opening any saved budget runtime.
        if not self._local(scope):
            await JSONResponse({"error": "Local access only"}, status_code=403)(scope, receive, send)
            return
        parts = scope["path"].split("/")
        key = parts[2] if len(parts) > 2 else ""
        tail = "/" + "/".join(parts[3:])
        try:
            if not valid_route_key(key):
                raise ValueError
            if tail.startswith(("/api/", "/static/", "/plugins/", "/imports/", "/banks/", "/ui/")):
                if tail.endswith("/webhook"):
                    raise ValueError
            else:
                short_transaction = (len(parts) == 5 and parts[3] == "transactions" or
                                     len(parts) == 6 and valid_route_key(parts[3]) and parts[4] == "transactions")
                if tail == "/accounts":
                    month, currency = "current-month", "usd"
                elif short_transaction:
                    month, currency = parts[-1], "usd"
                else:
                    account_route = len(parts) == 7 and valid_route_key(parts[3]) and parts[4] == "transactions"
                    if not account_route and (len(parts) != 6 or not valid_route_key(parts[3])):
                        raise ValueError
                    month, currency = parts[-2:]
                if currency != currency.lower():
                    raise ValueError
                if month != "current-month":
                    valid_month(month)
                currency_code(currency.upper())
        except (ValueError, StoreError):
            await JSONResponse({"error": "Budget address not found"}, status_code=404)(scope, receive, send)
            return
        from whab.web.routes.local import authenticated

        original_query = key == "default" and tail.startswith("/api/") and authenticated(scope)
        original_download = key == "home" and scope["method"] == "GET" and tail == "/api/budgets/default/export"
        if (original_query or original_download) and "default" not in self.host.applications:
            try:
                await self.host.activate_original()
            except HTTPException:
                await JSONResponse({"error": "Budget not found"}, status_code=404)(scope, receive, send)
                return
            except (ValueError, OSError):
                await self._unavailable(scope, receive, send)
                return
        try:
            identifier = self.host.resolve_key(key)
        except StoreError:
            await self._unavailable(scope, receive, send)
            return
        entry = self.host.applications.get(identifier)
        if entry is None:
            if identifier not in self.host.recent:
                await JSONResponse({"error": "Budget not found"}, status_code=404)(scope, receive, send)
                return
            if tail == f"/api/budgets/{identifier}/export":
                # The catalog download handler validates an explicit password
                # before reopening a saved runtime, without selecting it.
                entry = self.host.applications[self.host.default_id]
            else:
                try:
                    await self.host.activate(identifier)
                except PluginError as error:
                    await self._unavailable(scope, receive, send, str(error))
                    return
                except (StoreError, HTTPException):
                    await self._unavailable(scope, receive, send)
                    return
                entry = self.host.applications[identifier]
        scoped = dict(scope)
        scoped["whab.budget_key"] = "demo" if key == "demo" else self.host.route_key(identifier)
        scoped["whab.budget_id"] = "demo" if key == "demo" else identifier
        scoped["whab.workspace"] = "demo" if key == "demo" else "personal"
        scoped["whab.personal_key"] = self.host.route_key(self.host.default_id)
        scoped["whab.routing"] = self.host
        if tail.startswith(("/api/", "/static/", "/plugins/", "/imports/", "/banks/", "/ui/")):
            scoped["path"] = tail
            scoped["raw_path"] = tail.encode("utf-8")
            if tail.startswith("/api/"):
                query = parse_qsl(scope.get("query_string", b"").decode("utf-8"), keep_blank_values=True)
                # ISO currency values remain uppercase inside the API contract.
                query = [(name, value.upper() if name == "currency" else value) for name, value in query]
                if not any(name == "workspace" for name, _ in query):
                    query.append(("workspace", scoped["whab.workspace"]))
                scoped["query_string"] = urlencode(query).encode()
        target = self.app if identifier == self.host.default_id else entry[0]
        await self._dispatch(target, identifier, scoped, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            # Reject before cookie dispatch can activate a saved runtime or route remotely.
            if scope.get("scheme") != "https":
                response = JSONResponse({"error": "HTTPS is required"}, status_code=400, headers={"Cache-Control": "no-store"})
                await response(scope, receive, send)
                return
            scope = {**scope, "whab.routing": self.host}
            if scope["path"] == "/" and any(
                name == "oauth_state_id"
                for name, _ in parse_qsl(scope.get("query_string", b"").decode("utf-8"))
            ):
                # The per-tab continuation bridge selects the originating budget.
                # A shared or stale cookie must never activate a different runtime.
                target = self.app
                selected_id = self.host.default_id
                for identifier, (application, _) in self.host.applications.items():
                    if application.state.ui_plugin and application.state.bank_ui_available:
                        target = self.app if identifier == self.host.default_id else application
                        selected_id = identifier
                        break
                await self._dispatch(target, selected_id, scope, receive, send)
                return
            if scope["path"].startswith("/budgets/"):
                await self._scoped(scope, receive, send)
                return
            prefix = "/remote/v1/budgets/"
            if scope["path"].startswith(prefix):
                budget_id = scope["path"][len(prefix):].partition("/")[0]
                entry = self.host.applications.get(budget_id)
                if entry and budget_id != self.host.default_id:
                    await self._dispatch(entry[0], budget_id, scope, receive, send)
                    return
                # A remote request selects its budget explicitly. Cookies cannot
                # redirect it, and unauthenticated requests never start runtimes.
                await self._dispatch(self.app, self.host.default_id, scope, receive, send)
                return
            from http.cookies import SimpleCookie

            cookies = SimpleCookie()
            for key, value in scope.get("headers", ()):
                if key == b"cookie":
                    try:
                        cookies.load(value.decode("latin-1"))
                    except Exception:
                        pass
            selected = cookies.get(COOKIE)
            budget_id = selected.value if selected else self.host.default_id
            entry = self.host.applications.get(budget_id)
            control = (
                scope["path"] in {"/budget-recovery", "/api/budgets", "/api/budget/open", "/api/budget/new"}
                or scope["path"].startswith("/api/budgets/")
            )
            if selected and not entry and not control and self._local(scope):
                if budget_id not in self.host.recent:
                    await self._unavailable(scope, receive, send)
                    return
                try:
                    await self.host.activate(budget_id)
                except PluginError as error:
                    await self._unavailable(scope, receive, send, str(error))
                    return
                except (StoreError, HTTPException):
                    await self._unavailable(scope, receive, send)
                    return
                entry = self.host.applications.get(budget_id)
            if entry and budget_id != self.host.default_id:
                await self._dispatch(entry[0], budget_id, scope, receive, send)
                return
        await self._dispatch(self.app, self.host.default_id, scope, receive, send)
