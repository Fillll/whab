"""Browser setup requests and the separate authenticated loopback approval route."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from whab.household_setup import SETUP_SECONDS, Approval
from whab.web.schemas import Body

SETUP_COOKIE = "__Host-whab-setup"
Role = Literal["view", "edit", "owner"]


class Reference(Body):
    reference: str = Field(pattern=r"^[A-HJ-NP-Z2-9]{4}(-[A-HJ-NP-Z2-9]{4}){2}$")


class Authorization(Reference):
    name: str = Field(min_length=1, max_length=64)
    role: Role
    target: Literal["startup", "demo", "named"]
    budgetName: str | None = Field(default=None, min_length=1, max_length=200)


def _resolve(body, rows, startup, display_name):
    if not body.name.isprintable() or body.name.strip() != body.name:
        raise ValueError
    if body.target == "named":
        name = body.budgetName
        if not name or not name.isprintable() or name.strip() != name:
            raise ValueError
        matches = {row["id"] for row in rows if row["name"] == name}
        if name == display_name:
            matches.add(startup)
        identifier, = matches
    elif "budgetName" in body.model_fields_set:
        raise ValueError
    elif body.target == "demo":
        if body.role != "view":
            raise ValueError
        return Approval(body.name, "demo", "Fictional Demo", "view")
    else:
        identifier = startup
    row, = [row for row in rows if row["id"] == identifier and identifier != "demo"]
    label = display_name if identifier == startup and display_name else row["name"]
    return Approval(body.name, identifier, label, body.role)


def operator_router(host):
    """Mounted under LocalAccess only. No operator method on the household listener."""
    router = APIRouter(prefix="/household-setup")

    def operator(request):
        accounts = getattr(host, "household_accounts", None)
        headers = request.headers
        if (
            not accounts or not request.client or request.client.host != "127.0.0.1"
            or len(headers.getlist("authorization")) != 1 or len(headers.getlist("host")) != 1
            or headers.getlist("origin") != ["https://" + headers["host"]]
            or any(k == "forwarded" or k.startswith("x-forwarded-") for k in headers)
            or request.query_params or request.scope.get("whab.budget_key") is not None
        ):
            raise HTTPException(403, "Local operator required.")
        return accounts

    @router.get("")
    async def check(request: Request):
        operator(request)
        return {"status": "ready"}

    @router.post("")
    async def approve(request: Request, body: Authorization):
        accounts = operator(request)
        try:
            rows = (await host.local_catalog())["budgets"]
            grant = _resolve(body, rows, host.default_id, accounts.startup_name)
            accounts.setups.approve(body.reference, grant)
        except (ValueError, KeyError):
            raise HTTPException(409, "Cannot approve this request.") from None
        return {"status": "approved"}

    return router


class Confirmation(Reference):
    name: str = Field(min_length=1, max_length=64)
    budget: str = Field(min_length=1, max_length=200)
    role: Role
    remember: bool = False


def browser_router(accounts, cookie, challenge, challenge_seconds):
    router = APIRouter(prefix="/api/access/setup")

    def binding(request):
        if (request.scope.get("whab.identity") or request.query_params
                or len(request.headers.getlist("cookie")) > 1):
            raise HTTPException(403, "Return to sign-in to start a new request.")
        return request.cookies.get(SETUP_COOKIE)

    def unavailable():
        return HTTPException(409, "Setup request unavailable or expired. Start a new request.")

    @router.post("/request")
    def start(request: Request, body: Body):
        try:
            ref, secret = accounts.setups.request(binding(request))
        except ValueError:
            raise HTTPException(429, "Please wait before requesting another code.") from None
        response = JSONResponse({"reference": ref, "seconds": SETUP_SECONDS})
        response.set_cookie(SETUP_COOKIE, secret, max_age=SETUP_SECONDS, **cookie)
        return response

    @router.post("/review")
    def review(request: Request, body: Reference):
        try:
            return {"approval": accounts.setups.review(body.reference, binding(request))}
        except (KeyError, ValueError):
            raise unavailable() from None

    @router.post("/cancel")
    def cancel(request: Request, body: Reference):
        try:
            accounts.setups.cancel(body.reference, binding(request))
        except (KeyError, ValueError):
            raise unavailable() from None
        response = JSONResponse({"canceled": True})
        response.delete_cookie(SETUP_COOKIE, **cookie)
        return response

    @router.post("/confirm")
    def confirm(request: Request, body: Confirmation):
        expected = body.model_dump(include={"name", "budget", "role"})
        try:
            result, nonce = accounts.confirm_setup(
                body.reference, binding(request), expected, body.remember
            )
        except (KeyError, ValueError):
            raise unavailable() from None
        response = JSONResponse(result)
        response.set_cookie(challenge, nonce, max_age=challenge_seconds, **cookie)
        return response

    return router
