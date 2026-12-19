"""Budget-local, recoverable edits through the public ledger and portable namespace."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from whab.plugins import StoreError

from . import activity, annual, evidence, sale
from .homes import FACTS, eligible, facts, new_home, period_change, valuation

FILE = "portfolio.json"
MAX_BYTES = 8 * 1024 * 1024


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def complete(state, change, result):
    home = change["home"]
    if change["operation"] == "add_account":
        home["accountId"] = result
    if change["operation"] == "add_transaction":
        home["valuations"][-1]["transactionId"] = result
    state["homes"][home["propertyId"]] = home
    state["receipts"][change["requestId"]] = {
        "fingerprint": change["fingerprint"], "propertyId": home["propertyId"]}
    return home


def recovery_result(service, change):
    """Find the exact creation in permanent history. Never guess by name or balance.

    Only interrupted writes need this read. If the ledger never committed, the
    original portfolio remains authoritative. A read never runs a saved command.
    """
    before = None
    while True:
        page = service.query("history", "personal", parameters={"limit": 100, "before": before})["data"]
        for entry in page["entries"]:
            if entry["requestId"] == change["ledgerRequestId"]:
                detail = service.query("history", "personal", parameters={"target": entry["id"]})["data"]
                section = "accounts" if change["operation"] == "add_account" else "transactions"
                created = [row["after"] for row in detail["entries"][0]["changes"]
                           if row["path"][0] == section and row["before"] is None]
                if (entry["operation"] != change["operation"] or len(created) != 1
                        or any(created[0].get(k) != v for k, v in change["payload"].items() if k != "uniqueName")):
                    raise StoreError("Cannot verify the interrupted property change against budget history.")
                return created[0]["id"]
        before = page["next"]
        if not before:
            return None


def projection(home, accounts, *, detail=False):
    account = accounts.get(home["accountId"])
    active = account and eligible(account) and account["currency"] == home["currency"]
    row = dict(home) if detail else {k: v for k, v in home.items() if k not in ("history", "periods", "valuations", "worksheets", *activity.RECORDS.values())}
    return {**row, "accountName": account and account["name"], "balance": account["balance"] if active else None,
            "currentStatus": next((p["status"] for p in home["periods"] if p["current"]), None),
            "latestValuation": home["valuations"][-1] if home["valuations"] else None}


def portfolio(homes, accounts, params):
    used = {home["accountId"] for home in homes.values()}
    term = params.get("search", "").casefold()
    rows = []
    totals = {}
    for home in homes.values():
        if term and not any(term in str(home.get(k) or "").casefold() for k in (*FACTS, "propertyId", "accountId")):
            continue
        if home["archived"] and not params.get("includeArchived"):
            continue
        row = projection(home, accounts)
        rows.append(row)
        if not home["archived"]:
            total = totals.setdefault(home["currency"], {"balance": 0, "unavailable": 0})
            if row["balance"] is None:
                total["unavailable"] += 1
            else:
                total["balance"] += row["balance"]
    return {"properties": rows, "totals": totals,
            "availableAccounts": [{k: a[k] for k in ("id", "name", "balance", "currency")}
                                  for a in accounts.values() if a["id"] not in used and eligible(a)]}


def find(homes, params):
    if params["propertyId"] not in homes:
        raise StoreError("Property not found in this budget. Read the portfolio again.")
    return homes[params["propertyId"]]


class Portfolio:
    # Feature callbacks run under the budget authority's reentrant operation lock.
    def __init__(self, context):
        self.service = context.service
        self.budget = context.budget

    def load(self, workspace):
        if workspace != "personal" or self.budget is None or self.budget.budget_id != self.service.budget_id:
            raise StoreError("Open an enabled local personal budget for Properties.")
        raw = self.budget.read_file(FILE)
        state = {"version": 1, "homes": {}, "receipts": {}}
        if raw is not None:
            try:
                state = json.loads(raw)
                if (state["version"] != 1 or type(state["receipts"]) is not dict
                        or any(k != h["propertyId"] for k, h in state["homes"].items())
                        or len({h["accountId"] for h in state["homes"].values()}) != len(state["homes"])):
                    raise ValueError()
                if pending := state.pop("pending", None):
                    result = (evidence.committed(self.budget, pending) if "document" in pending
                              else recovery_result(self.service, pending))
                    if result:
                        complete(state, pending, result)
            except StoreError:
                raise
            except (AttributeError, KeyError, TypeError, ValueError):
                raise StoreError("Cannot read this property portfolio. Restore a verified copy before editing.") from None
        accounts = self.service.query("accounts", workspace)["data"]
        return state, {account["id"]: account for account in accounts}

    def save(self, state):
        raw = encode(state)
        if len(raw) > MAX_BYTES:
            raise StoreError("Property history exceeds the portable limit. No new change was staged.")
        self.budget.write_file(FILE, raw)

    def reports(self, homes, accounts, action, params):
        year = params["year"]
        if action == "portfolio" or params.get("portfolio"):
            selected = [h for h in homes.values() if (h.get("purchaseDate") or "") <= f"{year}-12-31"]
        else:
            home = find(homes, params)
            if home["accountId"] != params["accountId"]:
                raise StoreError("Open this property with its own Home account ID.")
            selected = [home]
        rows, registers = [], {}
        for home in selected:
            code = home["currency"]
            if home.get("payments") and code not in registers:
                registers[code] = activity.register(self.service, home, accounts)
            balance = projection(home, accounts)["balance"]
            data = activity.activity(self.service, home, homes, accounts, balance, ledger=registers.get(code, {}))
            report = annual.annual(home, data, year)
            if action == "sale":
                return sale.scenario(home, report, params)
            if action == "report":
                return report
            rows.append(report)
        return annual.packet(rows, year, detail=action == "export")

    def query(self, workspace, action, params):
        state, accounts = self.load(workspace)
        if action in ("report", "portfolio", "sale", "export"):
            return self.reports(state["homes"], accounts, action, params)
        if action == "list":
            return portfolio(state["homes"], accounts, params)
        if action == "get":
            return projection(find(state["homes"], params), accounts, detail=True)
        if action in ("activity", "candidates", "documents"):
            home = find(state["homes"], params)
            if home["accountId"] != params["accountId"]:
                raise StoreError("Open this property with its own Home account ID.")
            if action == "documents":
                return {"documents": home.get("documents", [])}
            if action == "candidates":
                return activity.candidates(self.service, home, state["homes"], accounts, params)
            return activity.activity(self.service, home, state["homes"], accounts, projection(home, accounts)["balance"])
        change = self.prepare(state, accounts, params["action"], params["parameters"], preview=True)
        return {"proposed": change["home"], "ledgerOperation": change["operation"] if "document" not in change else None,
                "ledgerPayload": change["payload"], "review": change.get("review")}

    def prepare(self, state, accounts, action, params, *, preview=False):
        if params["budgetId"] != self.service.budget_id:
            raise StoreError("Wrong budget. Refresh this property before editing.")
        homes = state["homes"]
        fingerprint = sha256(encode([action, params])).hexdigest()
        receipt = state["receipts"].get(params["requestId"])
        if receipt:
            if receipt["fingerprint"] != fingerprint:
                raise StoreError("This request ID already belongs to a different property change.")
            return {"home": homes[receipt["propertyId"]], "operation": None, "payload": None, "replayed": True}
        ledger = review = document = None
        if action == "create":
            home, ledger = new_home(accounts, homes, params)
        else:
            home = deepcopy(find(homes, params))
            if home["archived"]:
                raise StoreError("Archived properties retain read-only history.")
            if (home["accountId"], home["currency"]) != (params["accountId"], params["currency"]):
                raise StoreError("Account or currency mismatch. Refresh the selected property.")
        if home["accountId"] and action != "archive":
            account = accounts.get(home["accountId"])
            if not account or not eligible(account) or account["currency"] != home["currency"]:
                raise StoreError("Choose an open, manual off-budget Home account with a known balance in this currency.")
        if action in ("document_attach", "document_unlink"):
            document = evidence.prepare(home, action, params)
        elif action in ("worksheet_set", "worksheet_remove"):
            annual.change(home, action, params)
            if preview and action == "worksheet_set":
                sample = activity.activity(self.service, home, homes, accounts, account["balance"])
                review = annual.annual(home, sample, params["year"])
        elif action in activity.ACTIONS:
            review = activity.change(home, homes, accounts, self.service, action, params, preview=preview)
        elif action == "edit":
            acquisition = home.get("purchaseDate"), home.get("purchasePrice")
            facts(home, params)
            if acquisition != (home.get("purchaseDate"), home.get("purchasePrice")):
                annual.check_purchase_edit(home)
        elif action == "archive":
            home["archived"] = True
        elif action.startswith("period_"):
            period_change(home, action, params)
        elif action == "value":
            ledger = valuation(home, account, params)
        fields = {k: v for k, v in params.items() if k not in {"budgetId", "propertyId", "requestId", "confirm"}}
        if action in ("project_set", "payment_set", "disbursement_set", "document_attach"):
            kind = action.split("_")[0]
            identifier = kind + "Id"
            fields[identifier] = home[activity.RECORDS[kind]][-1][identifier]
        home["history"].append({"action": action, "at": datetime.now(UTC).isoformat(), "fields": fields,
                                "requestId": params["requestId"]})
        operation, payload = ledger or (None, None)
        return {"requestId": params["requestId"], "fingerprint": fingerprint, "home": home,
                "operation": action if document else operation, "payload": payload, "review": review,
                **({"document": document} if document else {})}

    def command(self, workspace, action, params):
        state, accounts = self.load(workspace)
        change = self.prepare(state, accounts, action, params)
        if change.get("replayed"):
            return {"property": change["home"], "replayed": True}
        result = None
        if "document" in change:
            self.save({**state, "pending": change})
            evidence.apply(self.budget, change)
        elif change["operation"]:
            # Save the complete proposed record before the only ledger write.
            # A lost reply or failed final checkpoint is resolved by request ID.
            change["ledgerRequestId"] = "property-" + str(uuid4())
            self.save({**state, "pending": change})
            result = self.service.command(change["operation"], workspace, change["payload"],
                expected_revision=self.service.revision, request_id=change["ledgerRequestId"])["data"]
        home = complete(state, change, result)
        self.save(state)
        return {"property": home, "replayed": False}
