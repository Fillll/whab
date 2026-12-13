"""Small allowlist of attribution fields. No request headers or authentication data."""

from contextvars import ContextVar
from uuid import uuid4

from .errors import StoreError

INTERFACES = {"web", "cli", "api", "bank", "import", "plugin", "background"}
ACTORS = {"user", "agent", "provider", "importer", "plugin", "system"}
LIMITS = {"sessionId": 200, "sessionName": 160, "parentSessionId": 200, "instanceId": 100, "reason": 500}
# Context follows the request into worker threads. Only this small projection may cross storage RPC.
interface = ContextVar("audit_interface", default="api")
attribution = ContextVar("audit_attribution", default=None)


def validate_origin(origin, kind):
    from .history import label

    if (type(origin) is not dict or origin.keys() - LIMITS.keys() - {"interface"}
            or type(origin.get("interface")) is not str or origin["interface"] not in INTERFACES):
        raise StoreError("Invalid history origin.")
    for key, limit in LIMITS.items():
        if key in origin:
            label(origin[key], limit=limit)
    if origin.keys() - {"interface", "reason"} and kind != "agent":
        raise StoreError("Session metadata requires an agent.")
    if ("sessionName" in origin or "parentSessionId" in origin) and "sessionId" not in origin:
        raise StoreError("Supply a stable session ID with the session name or parent.")
    return dict(origin)


def declared(fields, agent=None):
    """Clients can label an agent, never claim provider or authenticated identity."""
    from .history import context

    fields = {} if fields is None else fields
    if type(fields) is not dict or fields.keys() - LIMITS.keys() - {"actor", "actorKind", "batchId"}:
        raise StoreError("Invalid history context fields.")
    kind = fields.get("actorKind", "agent" if agent else "user")
    actor = fields.get("actor", agent or "User")
    if (kind not in ("agent", "user") or (kind == "user" and actor != "User")
            or agent and (kind != "agent" or actor != agent)):
        raise StoreError("Use a consistent self-declared agent or the generic User.")
    origin = {"interface": interface.get(), **{key: fields[key] for key in LIMITS if key in fields}}
    return context({"actor": actor, "actorKind": kind, "batchId": fields.get("batchId"), "origin": origin})


def annotation(actor=None):
    """Capture only a logical change ID and validated context in the owning annotation record."""
    info = attribution.get() or {}
    return {"eventId": str(uuid4()), "origin": info.get("origin", {"interface": interface.get()}),
            "batchId": info.get("batchId"), "actor": actor or {
                "kind": info.get("actorKind", "user"), "name": info.get("actor", "User")}}


def source_context(operation, payload):
    """Project imports, attachment references and accepted pending ID relationships only."""
    if operation == "import_workspace":
        return {"operation": operation, "actorKind": "importer", "actor": payload["pluginId"],
                "origin": {"interface": "import"}}
    if operation == "apply_sync":
        rows = [r for group in ("added", "modified") for r in payload["changes"].get(group, ())]
        sources = {r["source"] for r in rows}
        links = [[r["pendingTransactionId"], r["id"]] for r in rows
                 if r.get("pendingTransactionId") and r["pendingTransactionId"] != r["id"] and not r["pending"]]
        return {"operation": operation, "actorKind": "provider", "actor": next(iter(sources)) if len(sources) == 1 else "Bank",
                "origin": {"interface": "bank"}, **({"postedPairs": links} if links else {})}
    if operation in ("save_receipt", "delete_receipt"):
        return {"operation": operation, "actorKind": "user", "actor": "User",
                "origin": {"interface": interface.get()}, "receiptTransaction": payload["transactionId"]}
    return {}
