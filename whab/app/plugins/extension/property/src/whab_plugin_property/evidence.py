"""Private PDFs stored under generated document IDs. No file contents in the journal."""

from contextvars import ContextVar
from hashlib import sha256
from uuid import UUID, uuid4

from whab.plugins import MAX_RECEIPT_BYTES, StoreError, receipt_media_type

from .activity import lookup

_upload = ContextVar("property_upload", default=None)


def path(document):
    return "evidence/" + str(UUID(document["documentId"])) + ".pdf"


def validate(raw):
    if (not raw or len(raw) > MAX_RECEIPT_BYTES or not raw.startswith(b"%PDF-")
            or receipt_media_type(raw) != "application/pdf"):
        raise StoreError("Choose a valid PDF no larger than 5 MiB.")
    return sha256(raw).hexdigest()


def prepare(home, action, params):
    documents = home.setdefault("documents", [])
    if action == "document_unlink":
        row = lookup(home, "document", params["documentId"])
        documents.remove(row)
        return row
    target = params["target"]
    if target == "property":
        if params["targetId"] != home["propertyId"]:
            raise StoreError("Choose this property's own ID for a home document.")
    else:
        lookup(home, target, params["targetId"])
    raw = _upload.get()
    if not raw or sha256(raw).hexdigest() != params["digest"]:
        raise StoreError("Attach PDF bytes using the budget's private file operation.")
    if any(d["digest"] == params["digest"] and d["targetId"] == params["targetId"] for d in documents):
        raise StoreError("This PDF is already linked to the record.")
    row = {k: params[k] for k in ("target", "targetId", "kind", "filename", "digest")}
    row.update(documentId=str(uuid4()), size=len(raw))
    documents.append(row)
    return row


def committed(budget, change):
    row = change["document"]
    raw = budget.read_file(path(row))
    if raw is not None and sha256(raw).hexdigest() != row["digest"]:
        raise StoreError("Cannot verify the saved PDF. Restore a checked budget copy.")
    return (raw is not None) == (change["operation"] == "document_attach")


def apply(budget, change):
    name = path(change["document"])
    if change["operation"] == "document_attach":
        budget.write_file(name, _upload.get())
    else:
        budget.delete_file(name)


class Evidence:
    """Local binary adapter. The ledger command owns validation, revision and retry."""

    def __init__(self, portfolio):
        self.portfolio = portfolio

    def upload(self, raw, params, revision, preview):
        params = {**params, "digest": validate(raw)}
        service = self.portfolio.service
        payload = {"pluginId": "property", "action": "document_attach", "parameters": params}
        with _upload.set(raw):
            if preview:
                return service.query("feature", "personal", parameters={
                    "pluginId": "property", "action": "preview",
                    "parameters": {"action": "document_attach", "parameters": params}})
            return service.command("feature", "personal", payload, request_id=params.get("requestId"),
                                   expected_revision=revision)

    def download(self, property_id, account_id, document_id):
        service = self.portfolio.service
        with service.operation_lock:
            result = service.query("feature", "personal", parameters={
                "pluginId": "property", "action": "documents",
                "parameters": {"propertyId": property_id, "accountId": account_id}})
            row = lookup(result["data"], "document", document_id)
            raw = self.portfolio.budget.read_file(path(row))
            if validate(raw) != row["digest"]:
                raise StoreError("The PDF no longer matches its record. Restore a verified backup.")
            return raw, row, result["revision"]
