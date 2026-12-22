"""Budget-local transaction tags. Membership is independent of category provenance."""

import json
import re
from datetime import UTC, datetime
from uuid import uuid4

from whab.domain.errors import StoreError

SUBSCRIPTION = {"id": "subscription", "name": "Subscription", "color": "#7953bd", "builtIn": True}
FILTERS = ("tag", "exclude_tag", "untagged")


def text(value):
    if type(value) is not str or not value.strip() or not value.isprintable() or len(value) > 100:
        raise StoreError("Use a nonempty, printable tag or actor name up to 100 characters.")
    return value.strip()


def color(value):
    if type(value) is not str or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise StoreError("Use a color like #3971c3.")
    return value.lower()


class Selection:
    """A sparse allow or deny set. None at the caller means unrestricted."""

    def __init__(self, ids, exclude=False):
        self.ids, self.exclude = ids, exclude

    def matches(self, row):
        return (row["id"] in self.ids) != self.exclude

    def wire(self):
        return {"ids": sorted(self.ids), "exclude": self.exclude}


class TagIndex:
    def __init__(self, document, subscriptions, enabled):
        self.definitions = {tag["id"]: tag for tag in [SUBSCRIPTION, *document["tags"]]}
        self.enabled = enabled
        self.members = document["members"]
        self.subscriptions = set(subscriptions)

    def resolve(self, value):
        name = text(value)
        if name in self.definitions:
            return name
        for key, tag in self.definitions.items():
            if name.casefold() == tag["name"].casefold():
                return key
        raise StoreError("Unknown tag. List tags and use an exact name or ID.")

    def ids(self, identifier):
        return (["subscription"] if identifier in self.subscriptions else []) + self.members.get(identifier, [])

    def annotate(self, rows):
        for row in rows:
            row["tags"] = [self.definitions[key] for key in self.ids(row["id"])]

    def sort_ranks(self, selection=None):
        """Send sparse ordinal keys, keeping tag definitions and history in the host."""
        names = {key: tag["name"].casefold() for key, tag in self.definitions.items()}
        # An explicit allowlist already accounts for exclusions. Nothing else
        # can reach this sort, even when other filters subsequently narrow it.
        identifiers = (selection.ids if selection is not None and not selection.exclude
                       else self.members.keys() | self.subscriptions)
        keys = {
            identifier: tuple(sorted(names[tag] for tag in self.ids(identifier)))
            for identifier in identifiers
        }
        ranks = {key: rank for rank, key in enumerate(sorted(set(keys.values())))}
        return {identifier: ranks[key] for identifier, key in keys.items() if key}

    def select(self, query):
        if not any(key in query for key in FILTERS):
            return None
        values = getattr(query, "getlist", lambda key: query.get(key, []))
        include, exclude = ({self.resolve(item) for item in values(key)} for key in FILTERS[:2])
        if ("untagged" in query and values("untagged") != ["1"]) or include & exclude:
            raise StoreError("Choose each tag once, as included or excluded.")
        untagged = "untagged" in query
        tagged = self.members.keys() | self.subscriptions
        # Untagged can be combined with included tags. Exclusions always win.
        reject = untagged or not include
        result = set()
        for identifier in tagged:
            keys = self.ids(identifier)
            match = (bool(include.intersection(keys)) if include else not untagged) and not exclude.intersection(keys)
            if match != reject:
                result.add(identifier)
        return Selection(result, reject)


class TransactionTags:
    """One portable versioned document per workspace, never written by reads."""

    def __init__(self, service, context, *, writable=True):
        self.service = service
        self.context = context
        self.writable = writable
        self._cache = {}

    def _load(self, workspace, *, readonly=False):
        self.service._workspace(workspace)
        context = self.context()
        name = f"transaction-tags-{workspace}.json"
        raw = context.read_file(name) if context else None
        if readonly and workspace in self._cache and self._cache[workspace][0] == raw:
            return name, raw, self._cache[workspace][1]
        if raw is None:
            return name, raw, {"version": 1, "tags": [], "members": {}, "history": []}
        try:
            doc = json.loads(raw)
            if (set(doc) - {"posted"} != {"version", "tags", "members", "history"} or doc["version"] != 1
                    or type(doc.get("posted", {})) is not dict
                    or any(not isinstance(k, str) or not isinstance(v, str) for k, v in doc.get("posted", {}).items())
                    or type(doc["history"]) is not list or type(doc["tags"]) is not list):
                raise ValueError
            known = set()
            names = {"subscription"}
            for item in doc["tags"]:
                key, label = item["id"], text(item["name"]).casefold()
                color(item["color"])
                if (not re.fullmatch(r"tag-[a-f0-9]{32}", key) or key in known or label in names
                        or item["builtIn"] is not False):
                    raise ValueError
                known.add(key)
                names.add(label)
            for values in doc["members"].values():
                if type(values) is not list or len(set(values)) != len(values) or not set(values) <= known:
                    raise ValueError
            if readonly:
                self._cache[workspace] = raw, doc
            return name, raw, doc
        except (KeyError, ValueError, AttributeError, TypeError, StoreError):
            raise StoreError("Invalid transaction tags. Restore a valid copy before editing.") from None

    def follow_posted_ids(self, changes):
        """Only an accepted provider replacement can transfer pending membership."""
        pairs = [(row["pendingTransactionId"], row["id"])
                 for section in ("added", "modified") for row in changes.get(section, ())
                 if row.get("pendingTransactionId") and row["pendingTransactionId"] != row["id"]]
        if not pairs or not self.writable:
            return
        name, _, doc = self._load("personal")
        members = doc["members"]
        targets = [new for old, new in pairs if old in members]
        if not targets:
            return
        posted = {row["id"] for row in self.service.tag_rows("personal", targets) if not row["pending"]}
        changed = False
        for old, new in pairs:
            if new in posted and old in members:
                members[new] = list(dict.fromkeys(members.get(new, []) + members.pop(old)))
                # Follow a provider replacement for membership without changing a past event.
                doc.setdefault("posted", {})[old] = new
                changed = True
        if changed:
            self.context(writable=True).write_file(name, json.dumps(doc, separators=(",", ":")).encode())

    def _provider(self):
        try:
            adapter = self.service.feature_adapter("subscriptions")
        except StoreError:
            return None
        return getattr(adapter, "transaction_tags", None)

    def tagged_subscriptions(self, workspace, query, ids):
        # The caller has already classified these charges. Do not call back
        # into the subscription adapter or re-run recurring payment detection.
        with self.service.operation_lock:
            _, _, doc = self._load(workspace, readonly=True)
            selection = TagIndex(doc, ids, True).select(query)
            return [key for key in ids if selection.matches({"id": key})]

    def audit_records(self, workspace):
        _, _, doc = self._load(workspace, readonly=True)
        provider = self._provider()
        return [*doc["history"], *(provider(workspace, history=True) if provider else ())]

    def index(self, workspace):
        with self.service.operation_lock:
            _, _, doc = self._load(workspace, readonly=True)
            provider = self._provider()
            return TagIndex(doc, provider(workspace) if provider else (), bool(provider))

    def execute(self, workspace, request):
        service = self.service
        with service.operation_lock:
            name, raw, doc = self._load(workspace)
            provider = self._provider()
            index = TagIndex(doc, (), bool(provider))
            action = request.action
            ids = list(dict.fromkeys(request.transactionIds))
            from whab.domain.attribution import annotation, attribution, declared
            with attribution.set(declared(getattr(request, "history", None), request.agent)):
                details = annotation()
            actor = details["actor"]
            result = {"budgetId": service.budget_id, "revision": service.revision, "action": action,
                      "dryRun": request.dryRun, "subscriptionAvailable": bool(provider)}
            if action == "list":
                return {**result, "data": list(index.definitions.values())}
            if action == "history":
                posted = doc.get("posted", {})
                events = [dict(row, originalTransactionId=row.get("originalTransactionId", row["transactionId"]),
                               transactionId=posted[row["transactionId"]]) if row["transactionId"] in posted else row
                          for row in doc["history"]]
                events.extend(provider(workspace, history=True) if provider else [])
                return {**result, "data": sorted((row for row in events if not ids or row["transactionId"] in ids),
                                                 key=lambda row: row["at"], reverse=True)}
            if not self.writable:
                raise StoreError("Edit transaction tags on the budget authority.")
            if request.expectedRevision is not None and request.expectedRevision != service.revision:
                raise StoreError("Transactions changed. Refresh and preview again.")
            changes = []
            now = datetime.now(UTC).isoformat()

            def record(tx, tag, operation):
                event = {"transactionId": tx, "tagId": tag["id"], "tag": tag["name"],
                         "action": operation, **details, "at": now}
                changes.append(event)
                doc["history"].append(event)

            subscription = None
            if action in {"create", "rename", "delete"}:
                if ids or (action != "create" and len(request.tags) != 1) or (action == "create" and request.tags):
                    raise StoreError("Select exactly one custom tag to rename or delete.")
                if action == "create":
                    tag = {"id": "tag-" + uuid4().hex, "builtIn": False, "color": "#3971c3"}
                    doc["tags"].append(tag)
                else:
                    tag = index.definitions[index.resolve(request.tags[0])]
                    if tag["builtIn"]:
                        raise StoreError("Built-in tags cannot be renamed or deleted.")
                if action == "delete":
                    doc["tags"].remove(tag)
                    for tx, current in list(doc["members"].items()):
                        if tag["id"] in current:
                            current.remove(tag["id"])
                            record(tx, tag, "remove")
                            if not current:
                                del doc["members"][tx]
                else:
                    label = text(request.name)
                    if any(label.casefold() in (item["name"].casefold(), item["id"])
                           for item in index.definitions.values() if item is not tag):
                        raise StoreError("This tag name is already in use.")
                    tag.update(name=label, color=color(request.color or tag["color"]))
                result["tag"] = tag
            else:
                if not ids or not request.tags or any(not key.strip() for key in ids):
                    raise StoreError("Choose transactions and tags.")
                if {row["id"] for row in service.tag_rows(workspace, ids)} != set(ids):
                    raise StoreError("A transaction is missing or deleted. Refresh and try again.")
                keys = list(dict.fromkeys(index.resolve(item) for item in request.tags))
                adding = action == "assign"
                if "subscription" in keys:
                    if not provider:
                        raise StoreError("Enable or update Subscriptions on this budget. AI is optional.")
                    keys.remove("subscription")
                    subscription = dict(ids=ids, adding=adding, actor=actor, cadence=request.cadence, audit=details)
                    changes.extend(provider(workspace, **subscription))
                elif request.cadence:
                    raise StoreError("Billing frequency requires Subscription.")
                for tx in ids:
                    current = doc["members"].get(tx, [])
                    for key in keys:
                        if (key in current) == adding:
                            continue
                        if adding:
                            current.append(key)
                        else:
                            current.remove(key)
                        record(tx, index.definitions[key], action)
                    if current:
                        doc["members"][tx] = current
                    else:
                        doc["members"].pop(tx, None)

            def save():
                # Only the adapter can update its labels. Roll back the custom
                # document if that second write fails while holding the lock.
                encoded = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
                context = self.context(writable=True)
                if encoded != raw:
                    context.write_file(name, encoded)
                try:
                    if subscription:
                        provider(workspace, **subscription, save=True)
                except Exception:
                    if raw is None:
                        context.delete_file(name)
                    else:
                        context.write_file(name, raw)
                    raise

            if not request.dryRun:
                service.external_mutation(save)
                result["revision"] = service.revision
            return {**result, "data": changes}


def filtered_insights(service, view, selection):
    """Scope this request's transaction projections without modifying the authority."""
    from functools import partial
    from types import SimpleNamespace

    reader = SimpleNamespace(
        insight_spending=partial(service.insight_spending, tag_selection=selection),
        insight_daily_spending=partial(service.insight_daily_spending, tag_selection=selection),
    )
    return {**view, "transactions": [row for row in view["transactions"] if selection.matches(row)]}, reader
