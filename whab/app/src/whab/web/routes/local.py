"""Authenticated local CLI control, independent of optional remote interfaces."""

import asyncio
from hmac import compare_digest
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from whab.hosting import current_owner
from whab.plugins import InterfaceContext, PluginError
from whab.plugins.interface_adapter import RemoteLedgerInterface
from whab.web.interface_adapter import BoundRemoteInterface, RemoteCommand, RemoteQuery
from whab.web.ui_preferences import CurrencyBody

PREFIX = "/api/local/v1"


def authenticated(scope):
    owner = current_owner()
    headers = dict(scope.get("headers", ()))
    return (owner is not None and scope.get("scheme") == "https"
            and compare_digest(headers.get(b"authorization", b""), ("Bearer " + owner.token).encode()))


class LocalAccess:
    """Authenticate before budget dispatch can open a saved runtime."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"].startswith(PREFIX + "/")
                or PREFIX + "/" in scope["path"]):
            if not authenticated(scope):
                await JSONResponse({"error": "Local host authentication required."}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class LeaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    pid: int = Field(gt=0)


class SelectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["enable", "disable"]
    plugin: str = Field(min_length=1, max_length=100)


class SyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plugin: str = Field(min_length=1, max_length=100)
    due: bool = False


class CreateBudgetBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=100)
    path: str | None = Field(default=None, min_length=1, max_length=4096)


def create_router(app, preferences):
    from whab.web.household_setup import operator_router

    from whab.web.properties import evidence_router

    router = APIRouter(prefix=PREFIX)
    router.include_router(evidence_router(lambda: app.state.ledger_service, local=True))
    router.include_router(operator_router(app.state.host))

    def binding():
        owner = current_owner()
        if owner is None:
            raise HTTPException(503, "Local host is unavailable.")
        service = app.state.ledger_service
        return BoundRemoteInterface(RemoteLedgerInterface(), InterfaceContext(service=service,
            config={"SERVER_TOKEN": owner.token}, environment=owner.settings.plaid_env, budget_id=service.budget_id))

    def personal(request):
        if request.scope.get("whab.workspace") == "demo":
            raise HTTPException(403, "Local management requires your own budget.")

    def plugin_projection():
        owner = current_owner()
        return {**app.state.plugin_manager.projection(),
                "host_url": f"https://localhost:{owner.settings.port}"}

    @router.get("/budgets")
    async def budgets(request: Request):
        personal(request)
        return await app.state.host.local_catalog()

    @router.post("/budgets")
    async def create_budget(request: Request, body: CreateBudgetBody):
        personal(request)
        return await app.state.host.create_empty(body.name, body.path)

    @router.get("/settings/currency")
    def get_currency(request: Request):
        personal(request)
        return {"budgetId": app.state.ledger_service.budget_id, "defaultCurrency": preferences.currency("personal")}

    @router.put("/settings/currency")
    def set_currency(request: Request, body: CurrencyBody):
        personal(request)
        currency = preferences.set_currency("personal", body.defaultCurrency)
        return {"budgetId": app.state.ledger_service.budget_id, "defaultCurrency": currency}

    @router.get("/summary")
    async def summary(request: Request, month: str | None = None, currency: str | None = None,
                      includeEnvelopes: bool = False):
        from whab.domain.budget import select_currency

        personal(request)
        async with app.state.budget_runtime.request():
            selected = binding()
            result = await run_in_threadpool(selected.query, selected.context.budget_id, "workspace", "personal", month)
            view = select_currency(result["data"], preferences.currency("personal") if currency is None else currency)
            data = {key: view[key] for key in ("month", "currency", "currencyMinorUnits", "summary")}
            if includeEnvelopes:
                categories = {row["id"]: row for row in view["categories"]}
                data.update({key: view[key] for key in ("budgetStartMonth", "incomingRolloverMode", "rolloverMode")})
                data["groups"] = [{"id": group["id"], "name": group["name"]} for group in view["categoryGroups"]]
                data["envelopes"] = [
                    {**{key: categories[row["categoryId"]][key] for key in ("id", "name", "group", "parentId")},
                     **{key: row[key] for key in ("target", "carryover", "assigned", "spent", "available")}}
                    for row in view["budget"]
                ]
            return {"budgetId": result["budgetId"], "revision": result["revision"], "data": data}

    @router.get("/insights/{report}")
    async def insights(report: str, request: Request):
        from whab.web.local_insights import read_insights

        personal(request)
        async with app.state.budget_runtime.request():
            result = await run_in_threadpool(read_insights, app.state.ledger_service, app.state.plugins,
                                             preferences, report, request.query_params)
            return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @router.post("/leases")
    def acquire(body: LeaseBody):
        try:
            return {"lease": current_owner().acquire(body.pid)}
        except ValueError as error:
            raise HTTPException(409, str(error)) from None

    @router.delete("/leases/{identifier}")
    def release(identifier: str):
        current_owner().release(identifier)
        return {"ok": True}

    @router.get("/transaction-search")
    async def transaction_search(request: Request, workspace: Literal["personal", "demo"] = "personal"):
        from whab.domain.errors import StoreError
        from whab.domain.validation import validate_date, validate_month
        values = request.query_params
        filters = {name: values.get(name) for name in ("since", "until", "month")}
        filters["merchant"] = values.getlist("merchant")
        filters["maxBytes"] = 16 * 1024 * 1024
        try:
            for name in ("since", "until"):
                if filters[name] is not None:
                    validate_date(filters[name])
            if filters["month"] is not None:
                validate_month(filters["month"])
            if filters["since"] and filters["until"] and filters["since"] > filters["until"]:
                raise ValueError("Invalid date range.")
            if any(not text.strip() for text in filters["merchant"]):
                raise ValueError("Invalid merchant selection.")
            for name in ("uncategorized", "posted", "excludeTransfers"):
                if values.get(name, "false") not in {"true", "false"}:
                    raise ValueError("Invalid transaction filter.")
                filters[name] = values.get(name) == "true"
            filters["limit"] = int(values["limit"]) if "limit" in values else None
            if filters["limit"] is not None:
                if filters["limit"] < 1 or not filters["uncategorized"]:
                    raise ValueError("Invalid transaction limit.")
                filters["limit"] = min(filters["limit"], 2**53 - 1)
        except (ValueError, StoreError) as error:
            raise HTTPException(400, str(error)) from None
        async with app.state.budget_runtime.request():
            selected = binding()
            def search():
                service = selected.context.service
                with service.operation_lock:
                    index = service.tags.index(workspace)
                    selection = index.select(values)
                    if selection:
                        filters["tagSelection"] = selection.wire()
                    result = selected.search_transactions(selected.context.budget_id, workspace, filters)
                    index.annotate(result["data"])
                    if selection:
                        result["tagFilters"] = {key: values.getlist(key) for key in ("tag", "exclude_tag", "untagged") if key in values}
                    return result
            return await run_in_threadpool(search)

    @router.get("/queries/{operation}")
    async def query(request: Request, operation: str, workspace: Literal["personal", "demo"] = "personal", month: str | None = None):
        async with app.state.budget_runtime.request():
            selected = binding()
            def read():
                service = selected.context.service
                with service.operation_lock:
                    result = selected.query(selected.context.budget_id, operation, workspace, month)
                    if operation in {"transactions", "workspace"}:
                        index = service.tags.index(workspace)
                        if operation == "transactions":
                            if selection := index.select(request.query_params):
                                result["data"] = [row for row in result["data"] if selection.matches(row)]
                                result["tagFilters"] = {key: request.query_params.getlist(key)
                                                        for key in ("tag", "exclude_tag", "untagged") if key in request.query_params}
                            index.annotate(result["data"])
                        else:
                            index.annotate(result["data"]["transactions"])
                    return result
            return await run_in_threadpool(read)

    @router.post("/queries")
    async def feature_query(body: RemoteQuery):
        async with app.state.budget_runtime.request():
            selected = binding()
            def read():
                service = selected.context.service
                with service.operation_lock:
                    result = selected.query(selected.context.budget_id, body.operation,
                                            body.workspace, body.month, body.parameters)
                    if body.operation in {"transactions", "workspace"}:
                        rows = result["data"] if body.operation == "transactions" else result["data"]["transactions"]
                        service.tags.index(body.workspace).annotate(rows)
                    return result
            return await run_in_threadpool(read)

    @router.post("/commands")
    async def command(body: RemoteCommand):
        async with app.state.budget_runtime.request():
            selected = binding()
            return await run_in_threadpool(selected.command, selected.context.budget_id, body)

    @router.get("/plugins")
    async def plugins():
        return await run_in_threadpool(plugin_projection)

    @router.post("/plugins")
    async def selection(request: Request, body: SelectionBody):
        personal(request)
        manager = app.state.plugin_manager
        # Visual choices use the existing durable UI decision/browser drain.
        rows = (await run_in_threadpool(manager.projection))["plugins"]
        row = next((row for row in rows if row["id"] == body.plugin), None)
        if row is None or not row["installed"]:
            raise HTTPException(400, "Choose an installed plugin.")
        if not row["manageable"]:
            code = "management_tool" if row["selection_control"] == "management" else "required_plugin" if row["required"] else "invalid_configuration"
            return JSONResponse({"error": row["reason"] or "This plugin cannot be changed here.",
                                 "code": code, "plugin_id": body.plugin}, status_code=409)
        if row["enabled"] == (body.action == "enable"):
            return await run_in_threadpool(plugin_projection)
        from whab.plugins.management import installed_entrypoints
        from whab.plugins.runtime import load_descriptors
        descriptor, = await run_in_threadpool(load_descriptors, (body.plugin,), installed_entrypoints())
        visual = descriptor.ui is not None
        if descriptor._process is not None:
            await run_in_threadpool(descriptor._process.close)
        if visual:
            controller = app.state.visual_controller
            plan = await controller.preview(body.plugin if body.action == "enable" else None, use_installed=True)
            identifier = controller.schedule(plan["preview_id"])
            await asyncio.gather(*tuple(controller.tasks), return_exceptions=True)
            result = controller.operations[identifier]
            if result["state"] != "complete":
                raise HTTPException(409, "The visual change failed. Inspect interface status before retrying.")
        else:
            selected = set(manager.projection()["configured"])
            selected.add(body.plugin) if body.action == "enable" else selected.discard(body.plugin)
            selection = tuple(sorted(selected))
            try:
                await run_in_threadpool(manager.preflight_live, selection)
            except PluginError as error:
                if error.code != "restart_required":
                    raise
                # Persist only a validated startup selection. Never fall back
                # after activation, where a transition may have committed.
                await run_in_threadpool(manager.save, selection)
            else:
                await manager.live.activate(selection)
        result = await run_in_threadpool(plugin_projection)
        changed = next(row for row in result["plugins"] if row["id"] == body.plugin)
        if changed["enabled"] != (body.action == "enable"):
            raise PluginError("The requested plugin selection was not applied. Inspect plugin status before retrying.",
                              code="selection_not_applied", plugin_id=body.plugin)
        return result

    @router.post("/sync")
    async def sync(request: Request, body: SyncBody):
        personal(request)
        return await app.state.bank_jobs.run(body.plugin, due=body.due)

    @router.get("/jobs")
    def jobs():
        return app.state.bank_jobs.status()

    @router.post("/jobs/run")
    async def run_jobs(request: Request):
        personal(request)
        result = await app.state.bank_jobs.run_due()
        return JSONResponse({"jobs": result}, status_code=200 if all(row["ok"] for row in result.values()) else 503)

    @router.get("/job-targets")
    def targets():
        host = app.state.host
        return {"budgets": sorted(set(host.recent) | set(host.applications))}

    return router
