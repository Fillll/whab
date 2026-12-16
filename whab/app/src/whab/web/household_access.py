"""Small, separate APIs for the local custodian, a signed-in browser and budget plugins."""

import re
from typing import Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from whab.budgets.host import request_password
from whab.domain.errors import StoreError
from whab.household_accounts import CHALLENGE_SECONDS, TRUST_SECONDS, digest
from whab.plugins import PluginError
from whab.web.errors import install_error_handlers
from whab.web.household_setup import SETUP_COOKIE, browser_router
from whab.web.middleware import install_middleware
from whab.web.navigation import budget_key, page_url
from whab.web.schemas import Body, Id

_SESSION = "__Host-whab-session"
_CHALLENGE = "__Host-whab-challenge"
_COOKIE = {"httponly": True, "secure": True, "samesite": "strict", "path": "/"}


class Invite(Body):
    name: str = Field(min_length=1, max_length=64)
    budgetId: Id
    role: Literal["view", "edit", "owner"]
    replaceId: Id | None = None


class Begin(Body):
    code: str | None = Field(default=None, min_length=1, max_length=128)
    remember: bool = False


class Finish(Body):
    credential: dict


class Target(Body):
    id: Id


class PluginDraft(Body):
    plugins: list[Id]
    revision: Id


def _private(data):
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def _account(request):
    person = request.scope.get("whab.identity")
    if person is None:
        raise HTTPException(403, "Sign in with your passkey.")
    return person


def local_router(host):
    """Only the existing local listener can invite, recover or remove an account."""
    router = APIRouter(prefix="/api/household-access")

    def management(request):
        if (
            not getattr(host, "household_accounts", None)
            or request.scope.get("whab.workspace") != "personal"
            or request.scope.get("whab.budget_id") != host.default_id
        ):
            raise HTTPException(404)
        if request.method != "GET" and request.headers.getlist("origin") != [
            "https://" + request.headers["host"]
        ]:
            raise HTTPException(403)
        return host.household_accounts

    async def choices():
        rows = (await host.local_catalog())["budgets"]
        name = host.household_accounts.startup_name
        return [
            {**row, "name": name} if name and row["id"] == host.default_id else row for row in rows
        ] + [{"id": "demo", "name": "Fictional Demo", "active": False}]

    @router.get("")
    async def people(request: Request):
        accounts = management(request)
        return _private(
            {
                "people": await run_in_threadpool(accounts.people),
                "budgets": await choices(),
                "policy": "single-budget",
            }
        )

    @router.post("/invite")
    async def invite(request: Request, body: Invite):
        accounts = management(request)
        name = body.name.strip()
        if not name or not name.isprintable() or (body.budgetId == "demo" and body.role != "view"):
            raise HTTPException(400, "Check the name and budget permission.")
        selected = next((row for row in await choices() if row["id"] == body.budgetId), None)
        if selected is None:
            raise HTTPException(400, "Choose an available budget.")
        try:
            code = await run_in_threadpool(
                accounts.invite, name, body.budgetId, body.role, selected["name"], replace_id=body.replaceId
            )
        except ValueError:
            raise HTTPException(
                409, "Could not issue an invitation. Refresh and try again."
            ) from None
        return _private({"code": code})

    @router.post("/revoke")
    def revoke(request: Request, body: Target):
        management(request).revoke(body.id)
        return _private({"ok": True})

    @router.post("/remove")
    def remove(request: Request, body: Target):
        management(request).revoke(body.id, remove=True)
        return _private({"ok": True})

    return router


def resolve(accounts, scope):
    """Never pass a raw browser cookie to a budget, report or visual plugin."""
    cookies = [value for key, value in scope["headers"] if key.lower() == b"cookie"]
    if len(cookies) != 1 or _SESSION.encode() not in cookies[0]:
        return None
    try:
        return accounts.resolve(Request(scope).cookies.get(_SESSION))
    except Exception:
        # An unavailable access store has exactly the same rights as a signed-out browser.
        return None


def browser_app(host, accounts, policy, shared_key):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    install_middleware(app, None, household_authority=policy.authority)
    install_error_handlers(app)

    app.include_router(browser_router(accounts, _COOKIE, _CHALLENGE, CHALLENGE_SECONDS))

    @app.post("/api/access/begin")
    def begin(body: Begin):
        try:
            options, nonce = accounts.begin(body.code, body.remember)
        except KeyError, ValueError:
            raise HTTPException(400, "Start again or request a new invitation.") from None
        response = _private(options)
        response.set_cookie(_CHALLENGE, nonce, max_age=CHALLENGE_SECONDS, **_COOKIE)
        return response

    @app.post("/api/access/finish")
    def finish(request: Request, body: Finish):
        try:
            result, value = accounts.finish(
                request.cookies.get(_CHALLENGE, ""), body.credential,
                previous=request.scope.get("whab.identity"),
                setup_secret=request.cookies.get(SETUP_COOKIE),
            )
        except Exception:
            # Untrusted authenticator data and backend failures have one public diagnostic.
            raise HTTPException(403, "Passkey verification failed. Start again.") from None
        response = _private(result)
        if result.get("signedIn"):
            response.delete_cookie(_CHALLENGE, **_COOKIE)
            if SETUP_COOKIE in request.cookies:
                response.delete_cookie(SETUP_COOKIE, **_COOKIE)
            response.set_cookie(
                _SESSION, value, max_age=TRUST_SECONDS if result["remember"] else None, **_COOKIE
            )
        else:
            response.set_cookie(_CHALLENGE, value, max_age=CHALLENGE_SECONDS, **_COOKIE)
        return response

    @app.get("/api/access/session")
    async def session(request: Request):
        user = request.scope.get("whab.identity")
        if user is None:
            return _private({"signedIn": False})
        identifier = user.budget_id
        if identifier == "demo":
            name = "Fictional Demo"
        elif identifier == policy.budget_id and policy.display_name:
            name = policy.display_name
        elif identifier == "default":
            name = "My budget"
        else:
            name = host.recent.get(identifier, {}).get("name", "Selected budget")
        return _private(
            {
                "signedIn": True,
                "name": user.name,
                "owner": user.owner,
                "budget": {
                    "id": identifier,
                    "key": shared_key if identifier == policy.budget_id else budget_key(identifier),
                    "name": name,
                    "mode": user.permission(identifier),
                },
                "sessions": await run_in_threadpool(accounts.sessions, user),
            }
        )

    @app.get("/api/access/status")
    def status(request: Request):
        user = request.scope.get("whab.identity")
        return _private({"session": user.session_id if user else None})

    @app.post("/api/access/sign-out")
    def sign_out(request: Request, body: Target):
        user = _account(request)
        accounts.sign_out(user, body.id)
        response = _private({"current": user.session_id == body.id})
        if user.session_id == body.id:
            response.delete_cookie(_SESSION, **_COOKIE)
            response.delete_cookie(_CHALLENGE, **_COOKIE)
            response.headers["Clear-Site-Data"] = '"cache"'
        return response

    @app.post("/api/access/open")
    async def open_budget(request: Request, body: Target):
        person = _account(request)
        if not person.permission(body.id):
            raise HTTPException(403)
        if body.id == policy.budget_id:
            return _private({"url": page_url(shared_key)})
        if body.id == "demo":
            return _private({"url": page_url("demo")})
        try:
            if body.id == "default":
                await host.activate_original()
            elif body.id in host.recent:
                await host.activate(body.id, password=request_password(request))
            else:
                raise ValueError
            state = host.applications[body.id][0].state
            if state.storage_plugin not in ("sqlite", "json") or state.ui_plugin != "web":
                raise ValueError
        except ValueError, OSError, HTTPException, PluginError, StoreError:
            raise HTTPException(
                409, "Cannot open this budget. Check its password and local availability."
            ) from None
        return _private({"url": page_url(budget_key(body.id))})

    return app


def private_plugins(manager):
    """Expose the installed selection only. No settings hooks, installs, live jobs or providers."""
    router = APIRouter(prefix="/api/access/plugins")

    def selection(request):
        user = _account(request)
        if (not user.owner or request.scope["whab.workspace"] != "personal"
                or user.budget_id != request.scope["whab.budget_id"]):
            raise HTTPException(403)
        state = manager.projection()
        rows = []
        for row in state["plugins"]:
            if (
                not row["installed"]
                or row["category"] == "example"
                or not re.fullmatch(r"[a-z][a-z0-9-]*", row["id"])
            ):
                continue
            editable = (
                row["selection_control"] == "optional"
                and row["manageable"]
                and row["category"] != "storage"
                and row["id"] != "server"
            )
            rows.append(
                {
                    **{
                        key: row[key]
                        for key in (
                            "id",
                            "summary",
                            "display_name",
                            "enabled",
                            "active",
                            "required",
                        )
                    },
                    "editable": editable,
                    "requires": [dep["id"] for dep in row["dependencies"]],
                }
            )
        configured = set(state["configured"])
        return {
            "plugins": rows,
            "revision": digest("\n".join(sorted(configured))),
            "restart": state["restart_required"],
        }, configured

    @router.get("")
    def choices(request: Request):
        return _private(selection(request)[0])

    @router.put("")
    def save(request: Request, body: PluginDraft):
        data, configured = selection(request)
        editable = {row["id"] for row in data["plugins"] if row["editable"]}
        wanted = set(body.plugins)
        if not wanted <= editable or body.revision != data["revision"]:
            raise HTTPException(409, "Plugin choices changed. Reopen Settings and try again.")
        try:
            manager.save(tuple(sorted((configured - editable) | wanted)))
        except StoreError, PluginError, OSError:
            raise HTTPException(
                409, "Could not save. Check dependencies and local plugin availability."
            ) from None
        return _private(selection(request)[0])

    return router
