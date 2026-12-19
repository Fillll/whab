"""Read-only register joins and property-owned allocations. Never post a payment."""

from collections import Counter
from hashlib import sha256
from json import dumps
from uuid import uuid4

from whab.plugins import StoreError, minor_units

from .homes import day

RECORDS = {"project": "projects", "payment": "payments", "disbursement": "disbursements",
           "document": "documents"}
ACTIONS = ("mortgage_set", "payment_set", "payment_remove", "project_set", "project_remove",
           "disbursement_set", "disbursement_remove", "document_attach", "document_unlink")
BILLS = {"county-tax", "insurance"}
MORTGAGE = {"principal", "extra-principal", "interest", "escrow"}


def lookup(home, kind, identifier):
    key = kind + "Id"
    for row in home.get(RECORDS[kind], []):
        if row[key] == identifier:
            return row
    raise StoreError(f"Choose a {kind} ID from this home's activity.")


def eligible_loan(account, home):
    return (account and account["type"] == "loan" and account.get("subtype") == "mortgage"
            and account["currency"] == home["currency"] and not account.get("closed"))


def loans(home, homes, accounts):
    used = {h.get("mortgageId") for h in homes.values() if h["propertyId"] != home["propertyId"]}
    return [{"id": a["id"], "name": a["name"], "balance": None if a.get("balanceUnknown") else a["balance"]}
            for a in accounts.values() if a["id"] not in used and eligible_loan(a, home)]


def register(service, home, accounts, *, tags=False):
    categories = {row["id"]: row for row in service.query("categories", "personal")["data"]}
    rows = service.query("transactions", "personal")["data"]
    labels = service.transaction_labels("personal", [row["id"] for row in rows]) if tags else {}
    result = {}
    for row in rows:
        account = accounts[row["accountId"]]
        category = categories.get(row["categoryId"], {})
        if (row["pending"] or not row["amount"] or row["isTransfer"] or row.get("transferPeerId")
                or account["currency"] != home["currency"] or account["type"] in {"property", "loan"}
                or category.get("kind") in {"opening_balance", "transfer"}):
            continue
        result[row["id"]] = {
            "transactionId": row["id"], "date": row["date"], "amount": row["amount"],
            "merchant": row["merchant"], "memo": row["note"] or "", "accountId": row["accountId"],
            "account": account["name"], "categoryId": row["categoryId"], "category": category.get("name"),
            "tags": [{"id": t["id"], "name": t["name"]} for t in labels.get(row["id"], [])],
        }
    return result


def allocations(homes, transaction_id, exclude=None):
    return [p for h in homes.values() for p in h.get("payments", [])
            if p["transactionId"] == transaction_id and p["paymentId"] != exclude]


def candidates(service, home, homes, accounts, params):
    address = home.get("address") if params.get("address") else None
    if params.get("address") and not address:
        raise StoreError("Record the address first, or search by memo.")
    rows = register(service, home, accounts, tags=True)
    matches = []
    for key, row in rows.items():
        category = params.get("category", "").casefold()
        tag = params.get("tag", "").casefold()
        if (params.get("transactionId", key) != key
                or category and category not in (str(row["categoryId"]).casefold(), (row["category"] or "").casefold())
                or tag and not any(tag in (t["id"].casefold(), t["name"].casefold()) for t in row["tags"])
                or params.get("memo", "").casefold() not in row["memo"].casefold()
                or address and address.casefold() not in (row["memo"] + " " + row["merchant"]).casefold()):
            continue
        used = sum(p["amount"] for p in allocations(homes, key))
        matches.append({**row, "allocated": used, "remaining": abs(row["amount"]) - used})
    offset = params.get("offset", 0)
    return {"matches": matches[offset:offset + 50], "total": len(matches), "offset": offset,
            "currency": home["currency"]}


def snapshot(row):
    return {k: row[k] for k in ("date", "merchant", "accountId", "amount")}


def breakdown(payment):
    amounts = Counter()
    for line in payment["lines"]:
        amounts[line["kind"]] += line["amount"]
    return amounts


def check_refunds(home, original):
    payments = home["payments"]
    refunded = Counter()
    for p in payments:
        if p.get("refundOf") == original["paymentId"]:
            if original.get("refundOf"):
                raise StoreError("This payment already has refunds. Remove those links before making it a refund.")
            if p.get("projectId") != original.get("projectId"):
                raise StoreError("A refund must stay with the original project.")
            refunded.update(breakdown(p))
    if not refunded <= breakdown(original):
        raise StoreError("Refunds exceed the original payment breakdown.")


def check_bill(home, record):
    if not all(record.get(k) for k in ("period", "payee", "source", "reference")):
        raise StoreError("Provide the payee, covered period, source and unique bill or installment reference.")
    for item in home.get("disbursements", []) + home.get("payments", []):
        if item is not record and item.get("reference", "").casefold() == record["reference"].casefold():
            raise StoreError("This bill reference is already recorded. Correct the existing record.")


def payment(home, homes, accounts, service, record, params, preview):
    key = record["transactionId"]
    row = register(service, home, accounts).get(key)
    if not row:
        raise StoreError("Choose a posted, non-transfer transaction from this home's currency.")
    others = allocations(homes, key, record["paymentId"])
    if any(p.get("projectId") == record.get("projectId") and p in home["payments"] for p in others):
        raise StoreError("This transaction is already linked here. Correct the payment by ID.")
    if sum(p["amount"] for p in others) + record["amount"] > abs(row["amount"]):
        raise StoreError("Combined allocations exceed the posted transaction.")
    lines = breakdown(record)
    if sum(lines.values()) != record["amount"]:
        raise StoreError("Payment lines must add up to the allocated amount.")
    if record.get("projectId"):
        lookup(home, "project", record["projectId"])
    if "rent" in lines and record.get("projectId"):
        raise StoreError("Keep rent and rent refunds separate from projects.")
    if "rent" in lines and len(lines) != 1:
        raise StoreError("Keep rent separate from expenses.")
    if (row["amount"] < 0) != (("rent" in lines) != bool(record.get("refundOf"))):
        raise StoreError("Choose an inflow for rent or a refunded expense and an outflow for costs.")
    if lines.keys() & BILLS and not record.get("refundOf"):
        check_bill(home, record)
    if lines.keys() & MORTGAGE:
        record["mortgageId"] = home.get("mortgageId")
    record["posted"] = snapshot(row)
    original = record
    if record.get("refundOf"):
        original = lookup(home, "payment", record["refundOf"])
        if original.get("refundOf") or original["transactionId"] == key:
            raise StoreError("Select a different original payment, not a refund.")
    check_refunds(home, original)
    check_refunds(home, record)
    reviewed = {k: v for k, v in params.items() if k != "confirm"}
    digest = sha256(dumps([reviewed, row], sort_keys=True).encode()).hexdigest()
    if not preview and params.get("confirm") != digest:
        raise StoreError("Preview the exact allocation first and confirm its review code.")
    return {"transaction": row, "allocation": record["amount"], "confirm": digest}


def change(home, homes, accounts, service, action, params, *, preview):
    kind, verb = action.split("_")
    if kind == "mortgage":
        identifier = params["mortgageId"]
        if identifier and not any(a["id"] == identifier for a in loans(home, homes, accounts)):
            raise StoreError("Choose an available mortgage in this currency from property activity.")
        home["mortgageId"] = identifier
        return
    identity = kind + "Id"
    rows = home.setdefault(RECORDS[kind], [])
    if params.get(identity):
        before = lookup(home, kind, params[identity])
        rows.remove(before)
        if verb == "remove":
            if kind == "project" and any(params[identity] in sheet.get("improvements", []) for sheet in home.get("worksheets", {}).values()):
                raise StoreError("Remove this improvement from the annual worksheets first.")
            if (any(d["targetId"] == params[identity] for d in home.get("documents", []))
                    or any(params[identity] in (p.get("projectId"), p.get("refundOf")) for p in home.get("payments", []))):
                raise StoreError("Remove linked evidence, refunds or allocations first.")
            return
    record = {k: v for k, v in params.items() if k not in {
        "accountId", "propertyId", "budgetId", "requestId", "currency", "confirm"}}
    record.setdefault(identity, str(uuid4()))
    for item in (record, *record.get("lines", [])):
        for key in ("amount", "cost"):
            if key in item:
                minor_units(item[key], home["currency"])
    rows.append(record)
    if kind == "payment":
        return payment(home, homes, accounts, service, record, params, preview)
    day(record["date"])
    if kind == "disbursement":
        check_bill(home, record)
    elif record.get("inService") and day(record["inService"]) < record["date"]:
        raise StoreError("An in-service date cannot precede the project start.")


def activity(service, home, homes, accounts, value, *, ledger=None):
    options = loans(home, homes, accounts)
    loan = next((a for a in options if a["id"] == home.get("mortgageId")), None)
    owed = loan and loan["balance"]
    equity = value - owed if value is not None and owed is not None else None
    if ledger is None:
        ledger = register(service, home, accounts) if home.get("payments") else {}
    valid = {p["paymentId"] for p in home.get("payments", [])
             if p["transactionId"] in ledger and snapshot(ledger[p["transactionId"]]) == p["posted"]}
    totals, projects, escrow = Counter(), Counter(), Counter()
    cash = []
    for row in home.get("payments", []):
        ok = row["paymentId"] in valid and row.get("refundOf", row["paymentId"]) in valid
        cash.append({**row, "verified": ok})
        if ok:
            for line in row["lines"]:
                cost = -line["amount"] if row.get("refundOf") else line["amount"]
                totals[line["kind"]] += cost
                if line["kind"] != "rent":
                    projects[row.get("projectId")] += cost
    for row in home.get("disbursements", []):
        escrow[row["kind"]] += row["amount"]
    return {"payments": cash, "projects": [{**p, "netPaid": projects[p["projectId"]]} for p in home.get("projects", [])],
            "disbursements": home.get("disbursements", []), "documents": home.get("documents", []),
            "mortgages": options, "mortgage": loan, "marketBalance": value, "debt": owed, "equity": equity,
            "currency": home["currency"], "breakdown": dict(totals), "cashFlow": totals["rent"] - sum(n for kind, n in totals.items() if kind != "rent"),
            "principalReduction": totals["principal"] + totals["extra-principal"],
            "escrowDeposits": totals["escrow"], "escrowPaid": dict(escrow),
            "actualTaxes": totals["county-tax"] + escrow["county-tax"],
            "actualInsurance": totals["insurance"] + escrow["insurance"],
            "unverified": sum(not row["verified"] for row in cash)}
