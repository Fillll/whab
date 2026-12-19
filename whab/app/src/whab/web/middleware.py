"""Local-only request guards applied to every feature router."""

import re
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse

from whab.domain.receipts import MAX_RECEIPT_BYTES, RECEIPT_TYPES

_IMPORT_PATH = re.compile(r"/api/plugins/[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*/import/(?:new/)?(?:preview|commit)\Z")


def _webhook(path, explicit):
    return explicit(path) if callable(explicit) else path in explicit


def _file_import(path, explicit):
    parts = path.split("/")
    return path in explicit or bool(len(parts) >= 4 and len(parts[3]) <= 64 and _IMPORT_PATH.fullmatch(path))


def _property_pdf(path, method):
    return method == "PUT" and path in ("/api/property/evidence", "/api/local/v1/property/evidence")


def _receipt_upload(path, method):
    return method == "PUT" and path.startswith("/api/transactions/") and path.endswith("/receipt")


def _ledger_protocol(path):
    # Bounded bulk memos can exceed the ordinary 32 KiB form limit, including
    # escaped Unicode. Expand only the public ledger protocol envelopes.
    return bool(re.fullmatch(r'(?:/budgets/[^/]+)?/api/local/v1/(?:commands|queries)|/remote/v1/budgets/[^/]+/(?:commands|queries)', path))


class RequestBodyLimit:
    """Bound chunked request bodies before Starlette/Pydantic buffer or parse them."""

    def __init__(self, app, webhook_paths, file_import_paths=()):
        self.app = app
        self.webhook_paths = webhook_paths if callable(webhook_paths) else frozenset(webhook_paths)
        self.file_import_paths = frozenset(file_import_paths)

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not scope["path"].startswith(("/api/", "/remote/"))
            or scope["method"] in {"GET", "HEAD", "OPTIONS"}
        ):
            await self.app(scope, receive, send)
            return
        limit = MAX_RECEIPT_BYTES if (_receipt_upload(scope["path"], scope["method"])
                                     or _property_pdf(scope["path"], scope["method"])) else (
            (50 * 1024 * 1024 if scope["path"] == "/api/budget/open" else 10 * 1024 * 1024) if _file_import(scope["path"], self.file_import_paths)
            else 128 * 1024 if _webhook(scope["path"], self.webhook_paths) else 2 * 1024 * 1024 if _ledger_protocol(scope["path"]) else 32 * 1024
        )
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body = message.get("body", b"")
            size += len(body)
            if size > limit:
                response = JSONResponse({"error": "Request too large"}, status_code=413)
                await response(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class RequireHTTPS:
    """Reject cleartext before a runtime admission gate can delay the guard."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("scheme") != "https":
            await JSONResponse({"error": "HTTPS is required"}, status_code=400,
                               headers={"Cache-Control": "no-store"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def install_middleware(app, port, webhook_paths=(), file_import_paths=(), remote=False, *, household_authority=None):
    webhook_paths = webhook_paths if callable(webhook_paths) else frozenset(webhook_paths)
    file_import_paths = frozenset(file_import_paths)
    new_budget_import_paths = frozenset(
        path for path in file_import_paths
        if path.endswith(("/import/new/preview", "/import/new/commit"))
    )
    origins = {f"https://{host}:{port}" for host in ("localhost", "127.0.0.1")}

    @app.middleware("http")
    async def local_access(request, call_next):
        if request.url.scheme != "https":
            return JSONResponse({"error": "HTTPS is required"}, status_code=400, headers={"Cache-Control": "no-store"})
        webhook = _webhook(request.url.path, webhook_paths)
        remote_request = (request.url.path == "/remote/v1" or request.url.path.startswith("/remote/v1/")) and (remote() if callable(remote) else remote)
        if household_authority is not None:
            from whab.web.household import permitted
            demo = request.scope.get("whab.workspace") == "demo" and request.scope.get("whab.read_only")
            if not permitted(request.scope, household_authority) or not (demo or request.scope.get("whab.workspace") == "personal"):
                return JSONResponse({"error": "Unavailable"}, status_code=403)
        elif not webhook and not remote_request:
            try:
                host = urlsplit("http://" + request.headers.get("host", "")).hostname
            except ValueError:
                host = None
            if host not in {"localhost", "127.0.0.1"}:
                return JSONResponse({"error": "Local access only"}, status_code=403)
            origin = request.headers.get("origin")
            if (origin and origin not in origins) or request.headers.get(
                "sec-fetch-site"
            ) == "cross-site":
                return JSONResponse({"error": "Cross-origin access is blocked"}, status_code=403)
        if request.url.path.startswith(("/api/", "/remote/")) and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            file_import = _file_import(request.url.path, file_import_paths)
            receipt_upload = _receipt_upload(request.url.path, request.method)
            property_pdf = _property_pdf(request.url.path, request.method)
            content_type = "application/pdf" if property_pdf else "application/zip" if file_import else "application/json"
            actual_type = request.headers.get("content-type", "").split(";")[0]
            if (
                request.method != "DELETE"
                and (actual_type not in RECEIPT_TYPES if receipt_upload else actual_type != content_type)
            ):
                return JSONResponse({"error": "Use a JPEG, PNG or PDF file" if receipt_upload else f"Use {content_type}"}, status_code=415)
            limit = MAX_RECEIPT_BYTES if receipt_upload or property_pdf else (50 * 1024 * 1024 if request.url.path == "/api/budget/open" else 10 * 1024 * 1024) if file_import else 128 * 1024 if webhook else 2 * 1024 * 1024 if _ledger_protocol(request.url.path) else 32 * 1024
            try:
                if int(request.headers.get("content-length", "0")) > limit:
                    return JSONResponse({"error": "Request too large"}, status_code=413)
            except ValueError:
                return JSONResponse({"error": "Invalid request"}, status_code=400)
        workspace = request.scope.get("whab.workspace")
        if workspace and request.url.path.startswith("/api/"):
            if any(value != workspace for value in request.query_params.getlist("workspace")):
                return JSONResponse({"error": "Workspace does not match this budget address"}, status_code=400)
            if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("content-type", "").split(";")[0] == "application/json":
                try:
                    body = await request.json()
                except ValueError:
                    return JSONResponse({"error": "Use valid JSON"}, status_code=400)
                if isinstance(body, dict) and "workspace" in body and body["workspace"] != workspace:
                    return JSONResponse({"error": "Workspace does not match this budget address"}, status_code=400)
            if workspace == "demo":
                path = request.url.path
                personal_only = (
                    path.startswith(("/api/banks/", "/api/plaid/", "/api/budget/plugins/"))
                    or ("/import/" in path and path not in new_budget_import_paths and not (_file_import(path, ()) and path.endswith(("/import/new/preview", "/import/new/commit"))))
                    or path in {"/api/budget/save", "/api/budget/copies"}
                    or (request.method not in {"GET", "HEAD", "OPTIONS"} and (
                        path == "/api/plugins/management" or "/settings/actions/" in path
                    ))
                )
                if personal_only:
                    return JSONResponse({"error": "This operation requires your own budget"}, status_code=403)
        from whab.domain.attribution import interface
        path = request.url.path
        channel = ("api" if remote_request else "cli" if request.headers.get("x-whab-interface") == "cli"
                   else "api" if "/local/v1/" in path else "web")
        with interface.set(channel):
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith(("/api/", "/remote/")) or request.url.path == "/" or request.url.path.startswith("/budgets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(
        RequestBodyLimit, webhook_paths=webhook_paths, file_import_paths=file_import_paths
    )
