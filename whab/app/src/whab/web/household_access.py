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
from whab.web.middleware import install_middleware
from whab.web.navigation import budget_key, page_url
from whab.web.schemas import Body, Id

_SESSION = "__Host-whab-session"
_CHALLENGE = "__Host-whab-challenge"
_COOKIE = {"httponly": True, "secure": True, "samesite": "strict", "path": "/"}


class Invite(Body):
    name: str = Field(min_length=1, max_length=64)
    owner: bool = False
    grants: dict[Id, Literal["view", "edit"]] = Field(default_factory=dict, max_length=1000)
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

    @router.get("")
    async def people(request: Request):
        accounts = management(request)
        catalog = await host.local_catalog()
        return _private(
            {
                "people": await run_in_threadpool(accounts.people),
                "budgets": [row for row in catalog["budgets"] if row["id"] != host.default_id],
            }
        )

    @router.post("/invite")
    async def invite(request: Request, body: Invite):
        accounts = management(request)
        name = body.name.strip()
        if not name or not name.isprintable() or (body.owner and body.grants):
            raise HTTPException(400, "Check the name and budget permissions.")
        allowed = {row["id"] for row in (await host.local_catalog())["budgets"]} - {host.default_id}
        if not body.grants.keys() <= allowed:
            raise HTTPException(400, "Choose available budgets only.")
        try:
            code = await run_in_threadpool(
                accounts.invite, name, body.owner, body.grants, replace_id=body.replaceId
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
        # Access-store downtime must never grant private rights or block the shared budget.
        return None


def browser_app(host, accounts, policy, shared_key):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    install_middleware(app, None, household_authority=policy.authority)
    install_error_handlers(app)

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
            result, value = accounts.finish(request.cookies.get(_CHALLENGE, ""), body.credential)
        except Exception:
            # Untrusted authenticator data and backend failures have one public diagnostic.
            raise HTTPException(403, "Passkey verification failed. Start again.") from None
        response = _private(result)
        if result.get("signedIn"):
            response.delete_cookie(_CHALLENGE, **_COOKIE)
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
        shared = policy.budget_id
        if user.owner:
            rows = (await host.local_catalog())["budgets"]
            rows.append({"id": "demo", "name": "Demo budget"})
        else:
            rows = [{"id": shared, "name": "Shared budget"}]
            for key in user.grants:
                if key == "default" or key in host.recent:
                    rows.append(
                        {
                            "id": key,
                            "name": "My budget" if key == "default" else host.recent[key]["name"],
                        }
                    )
        budgets = [
            {
                "id": row["id"],
                "name": (policy.display_name or "Shared budget")
                if row["id"] == shared
                else row["name"],
                "mode": "shared" if row["id"] == shared else user.permission(row["id"]),
            }
            for row in rows
        ]
        return _private(
            {
                "signedIn": True,
                "name": user.name,
                "owner": user.owner,
                "budgets": budgets,
                "sessions": await run_in_threadpool(accounts.sessions, user),
            }
        )

    @app.post("/api/access/sign-out")
    def sign_out(request: Request, body: Target):
        user = _account(request)
        accounts.sign_out(user, body.id)
        response = _private({"current": user.session_id == body.id})
        if user.session_id == body.id:
            response.delete_cookie(_SESSION, **_COOKIE)
        return response

    @app.post("/api/access/open")
    async def open_budget(request: Request, body: Target):
        person = _account(request)
        if body.id == policy.budget_id:
            return _private({"url": page_url(shared_key)})
        if not person.permission(body.id):
            raise HTTPException(403)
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
        except ValueError, OSError, HTTPException, PluginError:
            raise HTTPException(
                409, "Cannot open this budget. Check its password and local availability."
            ) from None
        return _private({"url": page_url(budget_key(body.id))})

    return app


def private_plugins(manager):
    """Expose the installed selection only. No settings hooks, installs, live jobs or providers."""
    router = APIRouter(prefix="/api/access/plugins")

    def selection(request):
        if not _account(request).owner or request.scope["whab.workspace"] != "personal":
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
