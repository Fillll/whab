"""Fixed, personal-workspace feature projection for Accounts, including household access."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from whab.domain.errors import StoreError
from whab.services.ledger import RequestConflict, RevisionConflict
from whab.web.schemas import Body, Id


class Edit(Body):
    workspace: Literal["personal"]
    revision: Id
    action: Literal["create", "edit", "archive", "period_set", "period_remove", "value"]
    parameters: dict
    preview: bool = False


def properties(service, selection, workspace):
    if workspace != "personal":
        return {}
    try:
        service.feature_adapter("property")
    except StoreError:
        return {}
    if not selection:
        return {"property_enabled": True}
    if selection in ("list", "new"):
        action, params = "list", {"includeArchived": True}
    else:
        action, params = "get", {"propertyId": selection}
    result = service.query("feature", workspace, parameters={
        "pluginId": "property", "action": action, "parameters": params,
    })
    return {"property_view": selection, "property_result": result}


def property_router(service):
    router = APIRouter()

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
