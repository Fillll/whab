"""Passkey-authorized household browser routes."""

import re
from urllib.parse import parse_qsl, urlencode

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from whab.budgets.container import encode_container
from whab.budgets.document import new_manifest
from whab.budgets.runtime import RuntimeTransitionError
from whab.household_accounts import Accounts
from whab.web.errors import install_error_handlers
from whab.web.household_access import browser_app, private_plugins, resolve
from whab.web.middleware import install_middleware
from whab.web.navigation import budget_key, page_url, valid_route_key
from whab.web.routes.ledger import create_router as ledger_router
from whab.web.routes.receipts import create_router as receipts_router

_PAGE = re.compile(
    r"(?:accounts|(?:(?:[a-z0-9]+(?:-[a-z0-9]+)*/)?transactions|budget|insights|subscriptions)"
    r"/(?:current-month|[0-9]{4}-[0-9]{2})(?:/[a-z]{3})?)"
)


def permitted(scope, authority):
    if scope.get("scheme") != "https":
        return False
    values = {}
    for name, value in scope["headers"]:
        name = name.lower()
        if name.startswith((b"x-forwarded-", b"x-original-", b"x-rewrite-")) or name in {
            b"forwarded",
            b"authorization",
            b"proxy-authorization",
            b"x-whab-interface",
            b"x-whab-budget-password",
            b"x-http-method-override",
        }:
            return False
        if name in (b"host", b"origin", b"sec-fetch-site"):
            if name in values:
                return False
            values[name] = value
    if values.get(b"host") != authority.encode():
        return False
    if values.get(b"sec-fetch-site", b"none") not in (b"same-origin", b"none"):
        return False
    if scope["method"] not in ("GET", "HEAD") or b"origin" in values:
        return values.get(b"origin") == ("https://" + authority).encode()
    return True


class _Routing:
    """Only the configured household keys and this ledger's account slugs are visible."""

    def __init__(self, host, keys):
        self.keys = keys
        self.account_slugs = host.account_slugs
        self.resolve_account_slug = host.resolve_account_slug

    def budget_route_keys(self, identifier):
        return list(self.keys)


def _surface(state, policy, *, shared=True, demo=False):
    # Reuse the budget's existing services. This isolated router has no startup,
    # worker, provider, general plugin API, budget switcher or administrative API.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    install_middleware(app, None, household_authority=policy.authority)
    install_error_handlers(app)
    for router in (
        *state.household_routes(display_name=policy.display_name if shared else None, demo=demo),
        ledger_router(state.ledger_service, household=True),
        receipts_router(state.receipt_service),
    ):
        app.include_router(router)

    if demo:
        return app
    app.include_router(private_plugins(state.plugin_manager))

    @app.get("/api/budget/export")
    def download():
        # Use the portable ledger projection. Never include the runtime manifest,
        # opaque plugin files, credentials, mappings or remote client configuration.
        store = state.tracked_store
        storage = state.storage_plugin
        if storage not in ("json", "sqlite") or not callable(
            getattr(store, "export_budget_files", None)
        ):
            raise HTTPException(403)
        with store.lock:
            files = store.export_budget_files("personal")
            manifest = new_manifest("Household budget", storage=storage)
            raw = encode_container(
                manifest, {f"plugins/{storage}/{key}": value for key, value in files.items()}
            )
        return Response(
            raw,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="budget.whab"'},
        )

    return app


# Only the packaged Web sign-in document and its fixed dependencies are public.
_ENTRY = {
    "/access": ("templates/household-entry.html", "text/html"),
    "/access/entry.css": ("static/household-entry.css", "text/css"),
    "/access/entry.js": ("static/household-entry.js", "text/javascript"),
    "/access/household-auth.js": ("static/household-auth.js", "text/javascript"),
    "/access/household-setup.js": ("static/household-setup.js", "text/javascript"),
    "/access/household-session.js": ("static/household-session.js", "text/javascript"),
    "/access/logo.svg": ("static/logo.svg", "image/svg+xml"),
}


def _bookmark(scope, tail):
    """Only full browser navigations may show sign-in in place of the requested page."""
    headers = dict(scope["headers"])
    return (
        scope["method"] == "GET"
        and b"text/html" in headers.get(b"accept", b"")
        and not any(k.startswith(b"x-whab-") for k in headers)
        and _PAGE.fullmatch(tail)
    )


class HouseholdAccess:
    """Externally reachable only via the separate, SNI-checked TLS socket."""

    def __init__(self, owner, policy):
        self.state = owner.state
        self.policy = policy
        self.identifier = policy.budget_id
        permanent_key = budget_key(self.identifier)
        self.key = policy.alias or permanent_key
        if (
            self.state.host.default_id != self.identifier
            or self.state.ledger_service.budget_id != self.identifier
            or self.state.ui_plugin != "web"
            or self.state.storage_plugin not in ("sqlite", "json")
        ):
            raise ValueError("Select the configured startup budget and the local Web interface.")
        # Neither incoming names nor bookmarks participate in local budget discovery.
        keys = (permanent_key, self.key) if policy.alias else (permanent_key,)
        self.routing = _Routing(self.state.host, keys)
        self.app = _surface(self.state, policy)
        self.accounts = Accounts(self.state.host.settings, policy)
        self.state.host.household_accounts = self.accounts
        self.access = browser_app(self.state.host, self.accounts, policy, self.key)
        self.private = {}
        with self.state.budget_runtime.lease() as lease:
            files = lease.service("visual").bundle.resources.files
            if any(name not in files for name, _ in _ENTRY.values()):
                raise ValueError("Install the matching Web plugin for household sign-in.")
            self.entry = {
                path: Response(files[name], media_type=mime, headers={
                    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                })
                for path, (name, mime) in _ENTRY.items()
            }

    def route(self, scope, generation, *, routing=None, identifier=None, key=None):
        routing = routing or self.routing
        identifier = identifier or self.identifier
        key = key or self.key
        workspace = "demo" if identifier == "demo" else "personal"
        path = scope["path"]
        raw = scope.get("raw_path", b"").lower()
        if (
            any(part in ("", ".", "..") for part in path.split("/")[1:])
            or any(v in raw for v in (b"%2f", b"%5c", b"%00", b"%25"))
            or "\\" in path
            or any(ord(c) < 32 for c in path)
        ):
            return None
        if not path.startswith("/budgets/"):
            return None
        requested_key, _, tail = path.removeprefix("/budgets/").partition("/")
        if requested_key not in routing.keys:
            return None
        query = scope.get("query_string", b"")
        if tail.startswith("api/"):
            if tail.startswith("api/budgets/"):
                if tail != f"api/budgets/{identifier}/export":
                    return None
                tail = "api/budget/export"
            if tail == "api/status" or (
                workspace == "demo"
                and tail
                not in {
                    "api/workspace",
                    "api/ui/preferences",
                    "api/ui/theme",
                    "api/receipts",
                    "api/receipts/index",
                }
            ):
                return None
            if scope.get("whab.read_only") and tail in ("api/export", "api/budget/export"):
                return None
            if (
                scope.get("whab.read_only")
                and scope["method"] not in ("GET", "HEAD")
                and not (
                    scope["method"] == "POST"
                    and tail
                    in {
                        "api/receipts/index",
                        "api/subscriptions/insight",
                        "api/subscriptions/report",
                        "api/history/search",
                        "api/transfers/query",
                        "api/property/sale",
                    }
                )
            ):
                return None
            if tail.startswith("api/access/") and not getattr(
                scope.get("whab.identity"), "owner", False
            ):
                return None
            try:
                values = parse_qsl(
                    query.decode(), keep_blank_values=True, errors="strict", max_num_fields=4096
                )
            except ValueError:
                return None
            if any(
                (k == "workspace" and v != workspace)
                or k in ("include_credentials", "as_copy", "budget_id", "budgetId")
                for k, v in values
            ):
                return None
            values = [
                (k, v.upper() if k == "currency" else v) for k, v in values if k != "workspace"
            ]
            query = urlencode([*values, ("workspace", workspace)]).encode()
            path = "/" + tail
        elif tail.startswith(f"ui/{generation}/static/"):
            path = "/" + tail
        elif _PAGE.fullmatch(tail):
            # Search forms and pagination also derive links from the request path.
            path = f"/budgets/{key}/{tail}"
        else:
            return None
        return {
            **scope,
            "path": path,
            "raw_path": path.encode(),
            "query_string": query,
            "headers": [(k, v) for k, v in scope["headers"] if k.lower() != b"cookie"],
            "whab.workspace": workspace,
            "whab.budget_key": key,
            "whab.budget_id": identifier,
            "whab.personal_key": key,
            "whab.routing": routing,
        }

    async def _budget(self, scope, receive, send, key, user):
        """Resolve only the session's ledger. A URL can never select a different one."""
        if not user:
            return False
        identifier = user.budget_id
        demo = identifier == "demo"
        startup = identifier == self.identifier
        permission = user.permission(identifier)
        routing = self.routing if startup else _Routing(self.state.host, (budget_key(identifier),))
        if not permission or key not in routing.keys:
            return False
        if startup or demo:
            state = self.state
        else:
            entry = self.state.host.applications.get(identifier)
            if not entry:
                return False
            state = entry[0].state
        scope = {**scope, "whab.read_only": permission == "view"}
        async with state.budget_runtime.request() as lease:
            visual = lease.service("visual")
            if (
                visual.plugin_id != "web"
                or self.state.host.default_id != self.identifier
                or state.storage_plugin not in ("sqlite", "json")
                or state.ledger_service.budget_id != (self.identifier if demo else identifier)
            ):
                raise RuntimeTransitionError("invalid_runtime")
            target = self.route(
                scope, visual.generation, routing=routing, identifier=identifier,
                key=self.key if startup else key,
            )
            if target is None:
                await JSONResponse({"error": "Unavailable"}, status_code=403)(scope, receive, send)
                return True
            if startup:
                app = self.app
            else:
                if identifier not in self.private:
                    self.private[identifier] = _surface(state, self.policy, shared=False, demo=demo)
                app = self.private[identifier]
            await app(target, receive, send)
            return True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return

        async def private_send(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": list(message.get("headers", ()))}
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
            await send(message)

        response = JSONResponse({"error": "Unavailable"}, status_code=403)
        if permitted(scope, self.policy.authority):
            path = scope["path"]
            key, _, tail = path.removeprefix("/budgets/").partition("/")
            user = None
            if any(k.lower() == b"cookie" for k, _ in scope["headers"]):
                user = await run_in_threadpool(resolve, self.accounts, scope)
            scope = {**scope, "whab.identity": user}
            if path.startswith("/api/access/"):
                await self.access({**scope, "whab.workspace": "personal"}, receive, private_send)
                return
            if scope["method"] == "GET" and path in self.entry:
                response = self.entry[path]
            elif path == "/" and scope["method"] == "GET" and not scope.get("query_string"):
                if user and user.permission(user.budget_id):
                    key = self.key if user.budget_id == self.identifier else budget_key(user.budget_id)
                    response = RedirectResponse(page_url(key), status_code=303)
                else:
                    response = self.entry["/access"]
            elif path.startswith("/budgets/") and valid_route_key(key):
                try:
                    if await self._budget(scope, receive, private_send, key, user):
                        return
                except RuntimeTransitionError:
                    await response(scope, receive, private_send)
                    return
                if _bookmark(scope, tail):
                    response = self.entry["/access"]
        await response(scope, receive, private_send)
