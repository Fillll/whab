"""Read-only, disposable transaction/session projection over WHAB's immutable journal.

No replay, second financial ledger or persisted indexes. The storage adapter
owns the generation of this index and the host supplies annotation events.
"""

from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from operator import itemgetter

from .attribution import ACTORS, validate_origin
from .errors import StoreError
from .history import digest, label

_FIELDS = {"categoryId": "category", "merchant": "payee", "note": "memo", "accountId": "account",
           "transferPeerId": "transfer", "reviewed": "review", "original": "providerValues"}
_ALIASES = {**_FIELDS, "tag": "tags", "reviewStatus": "review", "subcategory": "category"}
_FILTERS = {"transaction", "account", "payee", "category", "field", "actor", "actorType", "interface",
            "agent", "sessionId", "batchId", "operation", "since", "until", "search", "eventId"}


def _time(value, end=False):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        if end and len(value) == 10:
            stamp += timedelta(days=1) - timedelta(microseconds=1)
        return stamp.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        raise StoreError("Use a calendar date or ISO 8601 timestamp for history.") from None


def _filters(params):
    if type(params) is not dict or params.keys() - _FILTERS - {"view", "limit", "before", "summary", "original"}:
        raise StoreError("Unknown audit query fields.")
    for key in params.keys() - {"limit", "summary", "original"}:
        label(params[key], limit=500)
    if (type(params.get("limit", 50)) is not int or not 1 <= params.get("limit", 50) <= 100
            or any(type(params.get(key, False)) is not bool for key in ("summary", "original"))):
        raise StoreError("Use limit 1–100 and boolean summary or original.")
    view = params.get("view", "events")
    if view not in {"events", "sessions", "session", "transaction", "show"}:
        raise StoreError("Unknown audit view.")
    required = {"session": "sessionId", "transaction": "transaction", "show": "eventId"}.get(view)
    if required and not params.get(required):
        raise StoreError("Supply the history identifier for this view.")
    values = {key: params[key] for key in params.keys() & _FILTERS}
    for key in ("since", "until"):
        if key in values:
            values[key] = _time(values[key], key == "until")
    if "since" in values and "until" in values and values["since"] > values["until"]:
        raise StoreError("History start must be before the end.")
    if "field" in values:
        values["field"] = _ALIASES.get(values["field"], values["field"])
    return values


def _actor(entry):
    kind = entry["actorKind"]
    return {"name": entry["actor"], "type": kind, "interface": entry.get("origin", {}).get("interface"),
            "identitySource": "declared" if kind == "agent" else "generic" if kind == "user" else "system"}


def _session(entry):
    meta = entry.get("origin", {})
    if not meta.get("sessionId"):
        return None
    return {"id": meta["sessionId"], "name": meta.get("sessionName"), "parentId": meta.get("parentSessionId"),
            "instanceId": meta.get("instanceId")}


def _event(entry, key, tx, changes, *, record=None, subject=None, currency=None):
    return {"eventId": key, "entryId": entry["id"], "transactionId": tx,
            "timestamp": entry["time"], "operation": entry["operation"], "action": entry["action"],
            "actor": _actor(entry), "session": _session(entry), "batchId": entry.get("batchId"),
            "reason": entry.get("origin", {}).get("reason"), "target": entry.get("target"),
            "instanceId": entry.get("origin", {}).get("instanceId"),
            "record": record, "transaction": subject, "currency": currency, "changes": changes}


def _matches(row, filters):
    actor = row["actor"]
    matches = {"actor": actor["name"], "actorType": actor["type"], "interface": actor["interface"],
               "agent": actor["name"] if actor["type"] == "agent" else None,
               "sessionId": (row["session"] or {}).get("id"), "batchId": row["batchId"]}
    if any(key in filters and filters[key] != value for key, value in matches.items()):
        return False
    if "operation" in filters and filters["operation"] not in (row["operation"], row["action"]):
        return False
    if "eventId" in filters and filters["eventId"] not in (row["eventId"], row["entryId"], row["batchId"]):
        return False
    if "field" in filters and not any(part["field"] == filters["field"] for part in row["changes"]):
        return False
    if "since" in filters and _time(row["timestamp"]) < filters["since"]:
        return False
    if "until" in filters and _time(row["timestamp"]) > filters["until"]:
        return False
    for key in ("account", "payee", "category"):
        if key in filters:
            values = [(row["transaction"] or {}).get(key)]
            for part in row["changes"]:
                if part["field"] == key:
                    values.extend([part["before"], part["after"]])
            if not any(filters[key].casefold() in str(text).casefold() for value in values
                       for text in (value.values() if isinstance(value, dict) else (value,)) if text is not None):
                return False
    return "search" not in filters or filters["search"].casefold() in str(row).casefold()


def _summary(events):
    parts = [part for event in events for part in event["changes"]]
    pairs = {tuple(sorted((event["transactionId"], part["after"]))) for event in events for part in event["changes"]
             if part["field"] == "transfer" and part["after"] and event["transactionId"]}
    return {"events": len(events), "changes": len(parts),
            "transactions": len({e["transactionId"] for e in events if e["transactionId"]}),
            "categoryChanges": sum(c["field"] == "category" for c in parts),
            "memoChanges": sum(c["field"] == "memo" for c in parts),
            "tagsAssigned": sum(c["field"] == "tags" and c["after"] is not None for c in parts),
            "reviewed": sum(c["field"] == "review" and c["after"] is True for c in parts),
            "transfersMatched": len(pairs)}


def _page(rows, params, key):
    cursor = params.get("before")
    start = 0
    if cursor:
        start = next((i + 1 for i, row in enumerate(rows) if row[key] == cursor), None)
        if start is None:
            raise StoreError("History cursor not found in these results.")
    end = start + params.get("limit", 50)
    return rows[start:end], rows[end-1][key] if end < len(rows) else None


def _annotation_entries(records):
    """Legacy rows have no operation ID. Use stable content and occurrence, never invent a session."""
    groups, counts = {}, defaultdict(int)
    try:
        for item in records:
            actor = item["actor"]
            kind = "plugin" if actor["kind"] == "automation" else actor["kind"]
            if kind not in ACTORS or item["action"] not in {"assign", "remove", "classify"}:
                raise ValueError
            tx = label(item["transactionId"], limit=200)
            stamp = item["at"]
            _time(stamp)
            key = item.get("eventId")
            if key is None:
                fingerprint = digest([stamp, item.get("originalTransactionId", tx), actor, item["action"], item["tagId"]])
                counts[fingerprint] += 1
                key = "legacy-" + fingerprint + "-" + str(counts[fingerprint])
            key = label(key, limit=200)
            entry = {"id": key, "time": stamp, "actorKind": kind, "actor": label(actor["name"]),
                     "batchId": label(item.get("batchId"), nullable=True, limit=200), "action": "change",
                     "operation": "tag_" + item["action"] if item["action"] != "classify" else "subscription_classification"}
            if "origin" in item:
                entry["origin"] = validate_origin(item["origin"], kind)
            _, parts = groups.setdefault((key, tx), (entry, []))
            if item["action"] != "classify":
                tag = {"id": label(item["tagId"]), "name": label(item["tag"])}
                parts.append({"field": "tags", "before": tag if item["action"] == "remove" else None,
                              "after": tag if item["action"] == "assign" else None})
            if "afterDecision" in item:
                def decision(data):
                    return None if data is None else {k: data[k] for k in ("isSubscription", "cadence", "score")}
                parts.append({"field": "subscription", "before": decision(item["beforeDecision"]),
                              "after": decision(item["afterDecision"])})
    except (KeyError, ValueError, TypeError, AttributeError):
        raise StoreError("Invalid annotation history.") from None
    return groups


class AuditIndex:
    """Reference immutable records and resolve category/account names as of each change."""

    def __init__(self, journal, baseline=None):
        self.baseline = journal["baseline"] if journal else baseline or {}
        self.entries = journal["entries"] if journal else []
        self.rows = {row["id"]: row for row in self.baseline.get("transactions", ())}
        self.references = defaultdict(list)
        self.by_tx, self.by_session = defaultdict(list), defaultdict(list)
        self.links = defaultdict(set)
        self.agent_ids = defaultdict(set)
        for section in ("accounts", "categories"):
            for row in self.baseline.get(section, ()):
                self.references[section, row["id"]].append((-1, row))
        for pos, entry in enumerate(self.entries):
            session = _session(entry)
            if session:
                self.agent_ids[session["id"]].add(entry["actor"])
                self.by_session[entry["actor"], session["id"]].append(pos)
            for old, new in entry.get("postedPairs", []):
                previous = self.rows.get(old)
                if previous is None:
                    previous = next((part["before"] for part in entry["changes"]
                                     if part["path"] == ["transactions", old]), None)
                if previous and previous.get("pending"):
                    self.links[old].add(new)
                    self.links[new].add(old)
            for n, change in enumerate(entry["changes"]):
                section, *ids = change["path"]
                if section in {"accounts", "categories"}:
                    self.references[section, ids[0]].append((pos, change["after"]))
                if section == "transactions":
                    self.by_tx[ids[0]].append((pos, n))
                    self.rows[ids[0]] = change["after"] or {}
            if "receiptTransaction" in entry:
                self.by_tx[entry["receiptTransaction"]].append((pos, None))

    def _ref(self, section, key, pos):
        if key is None:
            return None
        versions = self.references.get((section, key), ())
        at = bisect_right(versions, pos, key=itemgetter(0))
        row = versions[at-1][1] if at else None
        return {k: row[k] for k in ("id", "name", "group", "currency") if k in row} if row else {"id": key}

    def _subject(self, row, pos):
        if not row:
            return None
        account = self._ref("accounts", row["accountId"], pos)
        return {"payee": row["merchant"], "date": row["date"], "account": account,
                "category": self._ref("categories", row.get("categoryId"), pos),
                "currency": account.get("currency"), "amount": row["amount"]}

    def _financial(self, pos, n):
        entry = self.entries[pos]
        if n is None:
            tx = entry.get("receiptTransaction")
            parts = []
            if tx:
                saved = entry["operation"] == "save_receipt"
                parts.append({"field": "receipt", "before": None if saved else "Attached",
                              "after": "Attached" if saved else None})
            return _event(entry, entry["id"], tx, parts, subject=self._subject(self.rows.get(tx), pos))
        item = entry["changes"][n]
        before, after = item["before"], item["after"]
        section, *ids = item["path"]
        tx = ids[0] if section == "transactions" else None
        subject = self._subject(after or before, pos if after else pos-1) if tx else None
        parts = []
        if section == "budgetStartMonth":
            parts.append({"field": section, "before": before, "after": after})
        else:
            a, b = before or {}, after or {}
            for field in sorted(a.keys() | b.keys()):
                if field == "id" or a.get(field) == b.get(field):
                    continue
                old, new = a.get(field), b.get(field)
                if tx and field in ("accountId", "categoryId"):
                    collection = "accounts" if field == "accountId" else "categories"
                    old, new = self._ref(collection, old, pos-1), self._ref(collection, new, pos)
                parts.append({"field": _ALIASES.get(field, field) if tx else field, "before": old, "after": new})
            if tx and before and after and before["accountId"] != after["accountId"]:
                old = self._subject(before, pos-1)["currency"]
                if old != subject["currency"]:
                    parts.append({"field": "currency", "before": old, "after": subject["currency"]})
        event_id = f"{entry['id']}~{n}"
        event = _event(entry, event_id, tx, parts, record=item["path"], subject=subject,
                       currency=subject and subject["currency"])
        if tx:
            event["created"] = before is None
            event["removed"] = after is None
        return event

    def _positions(self, filters, txs):
        if txs:
            yield from sorted(pair for tx in txs for pair in self.by_tx.get(tx, ()))
            return
        positions = (self.by_session.get((filters["agent"], filters["sessionId"]), ())
                     if "agent" in filters and "sessionId" in filters else range(len(self.entries)))
        for pos in positions:
            entry = self.entries[pos]
            if "sessionId" in filters and entry.get("origin", {}).get("sessionId") != filters["sessionId"]:
                continue
            if "agent" in filters and entry["actor"] != filters["agent"]:
                continue
            if "eventId" in filters and filters["eventId"] not in (entry["id"], entry["batchId"]) and not filters["eventId"].startswith(entry["id"] + "~"):
                continue
            # Preserve journal-only barriers for guarded reversals, not as edits to a transaction.
            if not entry["changes"] and ("receiptTransaction" in entry or entry["action"] == "snapshot"):
                yield pos, None
            for n in range(len(entry["changes"])):
                yield pos, n

    def _details(self, tx, txs, rows):
        current = self.rows.get(tx)
        if not current and not rows and tx not in self.by_tx:
            raise StoreError("Transaction not found in this workspace or its history.")
        first = min(((pos, n) for key in txs for pos, n in self.by_tx.get(key, ()) if n is not None), default=None)
        original = None
        if first:
            entry = self.entries[first[0]]
            change = entry["changes"][first[1]]
            if change["before"] is None and entry["action"] == "change":
                original = change["after"]
        earliest = (self.entries[first[0]]["changes"][first[1]]["before"] if first else current)
        latest = {}
        for row in rows:
            for part in row["changes"]:
                latest.setdefault(part["field"], {k: row[k] for k in ("eventId", "timestamp", "actor", "session")})
        return {"id": tx, "current": current or None, "currentDisplay": self._subject(current, len(self.entries)),
                "original": original, "originalDisplay": self._subject(original, first[0]) if original else None,
                "originalAvailable": original is not None, "earliestKnown": original or earliest or None,
                "providerValues": (current or earliest or {}).get("original"),
                "latest": latest, "relatedIds": sorted(txs - {tx})}

    def query(self, params, annotations=(), *, lookup=None):
        filters = _filters(params)
        view = params.get("view", "events")
        tx = filters.get("transaction")
        txs = {tx, *self.links.get(tx, ())} if tx else set()
        groups = _annotation_entries(annotations)
        if lookup:
            needed = txs or {key for _, key in groups}
            missing = needed - self.rows.keys()
            if missing:
                self.rows.update((row["id"], row) for row in lookup(list(missing)))
        if "sessionId" in filters and "agent" not in filters:
            sid = filters["sessionId"]
            agents = self.agent_ids.get(sid, set()) | {e["actor"] for e, _ in groups.values()
                                                      if e.get("origin", {}).get("sessionId") == sid}
            if len(agents) > 1:
                raise StoreError("Session ID belongs to multiple agents. Select an agent.")
            if agents:
                filters["agent"] = next(iter(agents))
        rows = [self._financial(pos, n) for pos, n in self._positions(filters, txs)]
        for (key, identifier), (entry, parts) in groups.items():
            if txs and identifier not in txs:
                continue
            subject = self._subject(self.rows.get(identifier), len(self.entries))
            rows.append(_event(entry, key + "~" + digest(identifier)[:24], identifier, parts,
                               subject=subject, currency=subject and subject["currency"]))
        rows.reverse()  # later commits win ties at the same clock tick
        rows.sort(key=lambda row: _time(row["timestamp"]), reverse=True)
        details = self._details(tx, txs, rows) if view == "transaction" else None
        matched = [r for r in rows if _matches(r, filters) and (view != "sessions" or r["session"])]
        if view == "show" and not matched:
            raise StoreError("History event or batch not found.")
        summary = _summary(matched)
        sessions = {}
        if view == "sessions":
            by_key = defaultdict(list)
            for row in matched:
                by_key[row["actor"]["name"], row["session"]["id"]].append(row)
            for key, events in by_key.items():
                sessions[key] = {"agent": key[0], **events[0]["session"], "last": events[0]["timestamp"],
                                 "sessionKey": digest(key), "summary": _summary(events)}
        values, cursor = _page(list(sessions.values()) if view == "sessions" else matched, params,
                               "sessionKey" if view == "sessions" else "eventId")
        result = {"total": len(sessions) if view == "sessions" else len(matched),
                  "next": cursor, "summary": summary}
        if details:
            result["transaction"] = details
        if params.get("summary") or params.get("original"):
            result["next"] = None
        else:
            result["sessions" if view == "sessions" else "events"] = values
        return deepcopy(result)
