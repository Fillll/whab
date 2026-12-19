"""Validate one detached property record before any file or ledger operation."""

from datetime import date
from urllib.parse import urlsplit
from uuid import uuid4

from whab.plugins import StoreError, currency_code, minor_units, normalize_manual_account

FACTS = ("name", "address", "state", "county", "parcelId", "purchaseDate", "purchasePrice", "purchaseSource")
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())


def eligible(row):
    return (row["source"] == "manual" and row["type"] == "property" and row.get("subtype") == "home"
            and row.get("onBudget") is False and not row.get("closed") and not row.get("balanceUnknown"))


def amount(value, currency):
    if minor_units(value, currency) < 0:
        raise StoreError("Use a nonnegative amount in account minor units.")
    return value


def day(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value and date(1900, 1, 1) <= parsed <= date.today():
            return value
    except ValueError:
        pass
    raise StoreError("Use a real date from 1900 through today in YYYY-MM-DD format.")


def facts(home, params):
    changed = {key: params[key] for key in FACTS if key in params}
    if not changed:
        raise StoreError("Provide at least one property detail to edit.")
    home.update(changed)
    if home.get("state") is not None and home["state"] not in STATES:
        raise StoreError("Use a two-letter US state or DC.")
    if home.get("purchasePrice") is not None:
        amount(home["purchasePrice"], home["currency"])
    if home.get("purchaseDate"):
        day(home["purchaseDate"])
    validate_timeline(home)


def validate_timeline(home):
    purchase = home.get("purchaseDate")
    occupied = []
    ongoing = False
    for period in home["periods"]:
        start, end = period["start"], period["end"]
        if period["current"]:
            if end or ongoing:
                raise StoreError("Only one current period is allowed and it must have no end date.")
            ongoing = True
        if start and end and start > end:
            raise StoreError("A period must end on or after its start.")
        if purchase and (start or end) and (start or end) < purchase:
            raise StoreError("Occupancy cannot precede purchase.")
        # Even with one missing endpoint the known endpoint is an occupied day.
        if start or end or period["current"]:
            today = date.today().isoformat()
            occupied.append((start or end or today, today if period["current"] else end or start))
    occupied.sort()
    if any(a[1] >= b[0] for a, b in zip(occupied, occupied[1:])):
        raise StoreError("Occupancy periods overlap. Dates include both endpoints.")
    if purchase and any(row["date"] < purchase for row in home["valuations"]):
        raise StoreError("Valuation cannot precede purchase.")


def period_change(home, action, params):
    periods = home["periods"]
    identifier = params.get("periodId")
    if identifier:
        existing = next((row for row in periods if row["periodId"] == identifier), None)
        if not existing:
            raise StoreError("Period not found on this property.")
        periods.remove(existing)
    if action == "period_set":
        periods.append({"periodId": identifier or str(uuid4()), "status": params["status"],
                        "start": params.get("start") and day(params["start"]),
                        "end": params.get("end") and day(params["end"]),
                        "current": params.get("current", False)})
        periods.sort(key=lambda row: row["start"] or row["end"] or "9999")
        validate_timeline(home)


def new_home(accounts, homes, params):
    currency = currency_code(params["currency"])
    home = {"propertyId": str(uuid4()), "currency": currency, "archived": False,
            "periods": [], "valuations": [], "history": [], "accountId": params.get("accountId")}
    facts(home, params)
    if home["accountId"]:
        if any(existing["accountId"] == home["accountId"] for existing in homes.values()):
            raise StoreError("That account is already bound to a property, possibly archived.")
        return home, None
    payload = {"name": params["newAccount"], "currency": currency, "balance": amount(params["openingBalance"], currency),
               "type": "property", "subtype": "home", "onBudget": False, "uniqueName": True}
    normalize_manual_account(payload, accounts.values())
    return home, ("add_account", payload)


def valuation(home, account, params):
    if params.get("link"):
        try:
            link = urlsplit(params["link"])
            if link.scheme != "https" or not link.hostname or link.username is not None:
                raise ValueError()
            link.port  # validate an explicit port too
        except ValueError:
            raise StoreError("Use an HTTPS source link without credentials.") from None
    when = day(params["date"])
    previous = home["valuations"]
    if previous and when < previous[-1]["date"]:
        raise StoreError("Use the latest valuation date or later. A correction retains the prior estimate.")
    value = amount(params["value"], home["currency"])
    delta = minor_units(value - account["balance"], home["currency"])
    row = {"valuationId": str(uuid4()), "date": when, "value": value, "previousBalance": account["balance"],
           "delta": delta, "source": params["source"], "link": params.get("link"),
           "author": params["author"], "rationale": params["rationale"], "transactionId": None}
    previous.append(row)
    validate_timeline(home)
    if delta:
        # WHAB's asset register debits a positive transaction amount.
        return "add_transaction", {"accountId": home["accountId"], "amount": -delta, "date": when,
                                   "merchant": "Home valuation", "categoryId": None,
                                   "note": "Manual valuation " + row["valuationId"]}
    return None
