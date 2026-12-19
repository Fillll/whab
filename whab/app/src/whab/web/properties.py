"""Fixed, personal-workspace feature projection for Accounts, including household access."""

from base64 import b64decode, b64encode
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from whab.domain.errors import StoreError
from whab.services.ledger import RequestConflict, RevisionConflict
from whab.web.schemas import Body, Id


class Edit(Body):
    workspace: Literal["personal"]
    revision: Id
    action: Literal["create", "edit", "archive", "period_set", "period_remove", "value",
                    "mortgage_set", "payment_set", "payment_remove", "project_set", "project_remove",
                    "disbursement_set", "disbursement_remove", "document_unlink"]
    parameters: dict
    preview: bool = False


def properties(service, selection, workspace, section=None):
    if workspace != "personal":
        return {}
    try:
        adapter = service.feature_adapter("property")
    except StoreError:
        return {}
    if not selection:
        return {"property_enabled": True}
    if selection in ("list", "new"):
        action, params = "list", {"includeArchived": True}
    else:
        action, params = "get", {"propertyId": selection}
    def read(what, fields):
        return service.query("feature", workspace, parameters={
            "pluginId": "property", "action": what, "parameters": fields,
        })
    with service.operation_lock:
        result = read(action, params)
        context = {"property_view": selection, "property_result": result}
        if action == "get" and adapter:
            context["property_activity_enabled"] = True
            if section == "activity" or section and section.startswith(
                    ("mortgage_", "project_", "payment_", "document_", "disbursement_")):
                identity = {**params, "accountId": result["data"]["accountId"]}
                context["property_activity"] = read("activity", identity)["data"]
        return context


def property_router(service):
    router = APIRouter()

    router.include_router(evidence_router(lambda: service), prefix="/api")

    @router.post("/api/property/candidates")
    def search(request: Request, body: dict):
        if (request.scope.get("whab.workspace") != "personal" or request.scope.get("whab.read_only")
                or body.get("budgetId") != service.budget_id):
            raise HTTPException(403, "Open this property's editable budget.")
        service.feature_adapter("property")
        result = service.query("feature", "personal", parameters={
            "pluginId": "property", "action": "candidates", "parameters": body.get("parameters")})
        return {"budgetId": service.budget_id, **result}

    @router.post("/api/property")
    def edit(request: Request, body: Edit):
        if (request.scope.get("whab.workspace") != "personal" or request.scope.get("whab.read_only")
                or body.parameters.get("budgetId") != service.budget_id):
            raise HTTPException(403, "Open this property's editable budget.")
        service.feature_adapter("property")  # A local, enabled feature is required.
        payload = {"pluginId": "property", "action": body.action, "parameters": body.parameters}
        try:
            if body.preview:
                result = service.query("feature", "personal", parameters={
                    "pluginId": "property", "action": "preview",
                    "parameters": {"action": body.action, "parameters": body.parameters},
                })
                if result["revision"] != body.revision:
                    raise RevisionConflict("Budget changed. Refresh before editing this property.")
            else:
                result = service.command("feature", "personal", payload,
                    request_id=body.parameters.get("requestId"), expected_revision=body.revision)
        except (RevisionConflict, RequestConflict) as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        return {"budgetId": service.budget_id, **result}

    return router


class Upload(Body):
    revision: Id
    parameters: dict
    preview: bool = False


def evidence_router(resolve, *, local=False):
    """The CLI uses authenticated local routes even if no UI is installed."""
    router = APIRouter()

    def selected(request):
        if request.scope.get("whab.workspace") != "personal":
            raise HTTPException(403, "Open a personal budget.")
        service = resolve()
        adapter = service.feature_adapter("property")
        if not adapter:
            raise HTTPException(404, "Update Properties to use documents.")
        return service, adapter

    @router.put("/property/evidence")
    async def upload(request: Request):
        service, adapter = selected(request)
        if request.scope.get("whab.read_only"):
            raise HTTPException(403, "Editing permission required.")
        header = request.headers.get("X-WHAB-Property", "")
        try:
            if len(header) > 8192:
                raise ValueError()
            info = Upload.model_validate_json(b64decode(header, validate=True))
        except ValueError:
            raise HTTPException(400, "Choose a record and a PDF to attach.") from None
        if info.parameters.get("budgetId") != service.budget_id:
            raise HTTPException(403, "Open this property's budget.")
        try:
            result = await run_in_threadpool(adapter["upload"], await request.body(), info.parameters,
                                             info.revision, info.preview)
            if info.preview and info.revision != result["revision"]:
                raise RevisionConflict("Budget changed. Refresh before attaching the PDF.")
        except (RevisionConflict, RequestConflict) as error:
            return JSONResponse({"error": str(error)}, status_code=409)
        return {"budgetId": service.budget_id, **result}

    @router.get("/property/evidence")
    def download(request: Request, propertyId: Id, accountId: Id, documentId: Id):
        service, adapter = selected(request)
        raw, metadata, revision = adapter["download"](propertyId, accountId, documentId)
        if local:
            return {"budgetId": service.budget_id, "revision": revision,
                    "data": {"document": metadata, "pdf": b64encode(raw).decode("ascii")}}
        return Response(raw, media_type="application/pdf", headers={
            "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; sandbox",
            "Content-Disposition": 'attachment; filename="property-' + metadata["documentId"] + '.pdf"',
            "X-Content-Type-Options": "nosniff",
        })

    return router
