"""Calendar-year views over linked records, separate from reviewed tax assumptions."""

from collections import Counter
from datetime import date

from whab.plugins import StoreError

from . import activity
from .homes import day

GUIDANCE = "US residential planning · IRS 2025 worksheets · v1"
LIMITS = [
    "Only linked records appear. Current balances are not historical year-end values.",
    "Tax inputs require review. No automatic expense allocation, depreciation schedule or passive loss allowance.",
    "US 2025 guidance is a planning assumption for other years. No filing or currency conversion.",
]
DEDUCTIONS = ("interest", "county-tax", "insurance", "hoa", "repair", "maintenance")


def eligible_project(home, project, end):
    return (project["kind"] == "improvement" and project["review"] == "confirmed"
            and project.get("cost", 0) > 0
            and (home.get("purchaseDate") or "1900-01-01") <= project.get("inService", "9999") <= end
            and (project.get("source") or any(d["targetId"] == project["projectId"] for d in home.get("documents", []))))


def change(home, action, params):
    year = str(params["year"])
    sheets = home.setdefault("worksheets", {})
    if action == "worksheet_remove":
        if not sheets.pop(year, None):
            raise StoreError("This property has no worksheet for that year.")
        return
    sheet = {k: v for k, v in params.items() if k not in ("propertyId", "accountId", "requestId", "budgetId", "currency")}
    validate_acquisition(home, sheet)
    for key in sheet.get("improvements", []):
        if not eligible_project(home, activity.lookup(home, "project", key), year + "-12-31"):
            raise StoreError("Choose a confirmed capital improvement with cost, source or PDF and an in-service date from purchase through year end.")
    sheets[year] = sheet


def validate_acquisition(home, sheet):
    end = f"{sheet['year']}-12-31"
    purchase = home.get("purchaseDate") or "1900-01-01"
    if purchase > end:
        raise StoreError("Choose a year on or after purchase.")
    if "conversionDate" in sheet and not purchase <= day(sheet["conversionDate"]) <= end:
        raise StoreError("Conversion must fall between purchase and the end of this year.")
    for part, total in ((sheet.get("land"), home.get("purchasePrice")),
                        (sheet.get("conversionLand"), sheet.get("conversionValue"))):
        if part is not None and total is not None and part > total:
            raise StoreError("Land cannot exceed the value of the entire property.")


def check_purchase_edit(home):
    purchase = home.get("purchaseDate") or ""
    earlier = {p["projectId"] for p in home.get("projects", []) if p.get("inService") and p["inService"] < purchase}
    for year, sheet in home.get("worksheets", {}).items():
        try:
            validate_acquisition(home, sheet)
            if earlier.intersection(sheet.get("improvements", [])):
                raise StoreError("A selected improvement was in service before purchase.")
        except StoreError as error:
            raise StoreError(f"{error} Correct or remove the {year} worksheet before changing the purchase.") from error


def basis(home, sheet, projects, end, missing):
    price = home.get("purchasePrice")
    land = sheet.get("land")
    closing = sheet.get("closingCosts")
    if price is None or land is None or land > price:
        missing.append("Review purchase price and land allocation.")
    if closing is None:
        missing.append("Identify eligible acquisition costs, including explicit zero if none.")
    selected = sheet.get("improvements")
    by_id = {p["projectId"]: p for p in projects if eligible_project(home, p, end)}
    improvements = None
    if selected is None or not by_id.keys() >= set(selected):
        missing.append("Confirm which documented improvements remain in service.")
    else:
        improvements = sum(by_id[k]["cost"] for k in selected)
    allowed, allowable = sheet.get("depreciationAllowed"), sheet.get("depreciationAllowable")
    reduction = None
    if allowed is None or allowable is None:
        missing.append("Supply cumulative real estate depreciation allowed and allowable.")
    else:
        reduction = max(allowed, allowable)
    adjusted = None
    if None not in (price, closing, improvements, reduction, land) and land <= price:
        adjusted = price + closing + improvements - reduction
        if adjusted < land:
            adjusted = None
            missing.append("Depreciation exceeds the documented building basis. Review the allocation.")
    value, portion = sheet.get("conversionValue"), sheet.get("conversionLand")
    converted = sheet.get("conversionBuildingBasis")
    depreciable = None
    rental_by_year_end = any(p["status"] in ("rented", "available") and (not p["start"] or p["start"] <= end)
                             for p in home["periods"])
    if sheet.get("conversionDate") and None not in (value, portion, converted):
        depreciable = min(converted, value - portion)
    elif rental_by_year_end or any(k.startswith("conversion") for k in sheet):
        missing.append("Review conversion date, fair value, conversion land and adjusted building basis.")
    return {"purchasePrice": price, "land": land, "building": price - land if None not in (price, land) and land <= price else None,
            "closingCosts": closing, "improvements": improvements, "depreciation": reduction, "adjusted": adjusted,
            "conversionDepreciable": depreciable}


def occupancy(home, start, end):
    days = Counter()
    incomplete = not home["periods"]
    for period in home["periods"]:
        first = period["start"]
        last = date.today().isoformat() if period["current"] else period["end"]
        if (first and first > end) or (last and last < start):
            continue
        if not first or not last:
            incomplete = True
        else:
            days[period["status"]] += (date.fromisoformat(min(last, end)) - date.fromisoformat(max(first, start))).days + 1
    return {"rentedDays": None if incomplete else days["rented"],
            "availableDays": None if incomplete else days["available"],
            "ownerDays": None if incomplete else days["owner-occupied"], "periods": home["periods"]}


def annual(home, data, year):
    start, end = f"{year}-01-01", f"{year}-12-31"
    sheet = home.get("worksheets", {}).get(str(year), {})
    missing = []
    occupancy_detail = occupancy(home, start, end)
    if occupancy_detail["rentedDays"] is None:
        missing.append("Complete the occupancy timeline. Only recorded days are counted.")
    if not home.get("state") or not home.get("county"):
        missing.append("Confirm state and county.")
    if not home.get("purchaseDate") or not home.get("purchaseSource"):
        missing.append("Confirm acquisition date and source.")
    payments = [row for row in data["payments"] if start <= row["posted"]["date"] <= end]
    bills = [row for row in data["disbursements"] if start <= row["date"] <= end]
    amounts, paid, escrow = Counter(), Counter(), Counter()
    for row in payments:
        if not row["verified"]:
            continue
        for line in row["lines"]:
            value = -line["amount"] if row.get("refundOf") else line["amount"]
            amounts[line["kind"]] += value
            if row.get("projectId") and line["kind"] != "rent":
                paid[row["projectId"]] += value
    for bill in bills:
        escrow[bill["kind"]] += bill["amount"]
    unverified = sum(not p["verified"] for p in payments)
    if unverified:
        missing.append("Changed or missing postings are excluded. Reconcile these links.")
    if any(p["review"] != "confirmed" for p in payments):
        missing.append("Review unconfirmed payments before allocating deductions.")
    projects = [{**p, "netPaid": paid[p["projectId"]], "eligible": bool(eligible_project(home, p, end))}
                for p in data["projects"] if p["date"] <= end or p["projectId"] in paid]
    targets = {home["propertyId"], *(p["paymentId"] for p in payments),
               *(p["projectId"] for p in projects), *(b["disbursementId"] for b in bills)}
    documents = [d for d in data["documents"] if d["targetId"] in targets]
    cash = {"cashFlow": amounts["rent"] - sum(v for k, v in amounts.items() if k != "rent"),
            "rent": amounts["rent"], "principalReduction": amounts["principal"] + amounts["extra-principal"],
            "escrowDeposits": amounts["escrow"], "actualTaxes": amounts["county-tax"] + escrow["county-tax"],
            "actualInsurance": amounts["insurance"] + escrow["insurance"], "unverified": unverified,
            "reviewExpenses": sum(amounts[k] for k in DEDUCTIONS) + sum(escrow.values()), "breakdown": dict(amounts)}
    tax = {k: sheet.get(k) for k in ("rentalIncome", "rentalExpenses", "buildingDepreciation", "applianceDepreciation")}
    result = None
    if None not in tax.values():
        result = tax["rentalIncome"] - tax["rentalExpenses"] - tax["buildingDepreciation"] - tax["applianceDepreciation"]
    else:
        missing.append("Review rental income, expenses and both depreciation amounts before calculating a rental result.")
    if "carryover" not in sheet:
        missing.append("Check for suspended losses with an accountant.")
    tax.update(result=result, carryover=sheet.get("carryover"))
    facts = {k: home.get(k) for k in ("name", "propertyId", "accountId", "currency", "archived", "state", "county",
                                      "address", "parcelId", "purchaseDate", "purchaseSource")}
    return {**facts, "year": year, "guidance": GUIDANCE, "limits": LIMITS, "worksheet": sheet,
            "cash": cash, "current": {k: data[k] for k in ("marketBalance", "debt", "equity")},
            "rental": tax, "basis": basis(home, sheet, projects, end, missing), "occupancy": occupancy_detail,
            "payments": payments, "projects": projects, "disbursements": bills, "documents": documents,
            "missing": missing}


def packet(reports, year, *, detail):
    rows, totals = [], {}
    for report in reports:
        summary = {k: report[k] for k in ("name", "propertyId", "accountId", "currency", "archived")}
        values = {k: report["cash"][k] for k in ("cashFlow", "principalReduction", "actualTaxes", "actualInsurance")}
        values.update(equity=report["current"]["equity"], debt=report["current"]["debt"],
                      rentalResult=report["rental"]["result"], adjustedBasis=report["basis"]["adjusted"])
        total = totals.setdefault(report["currency"], {})
        for key, value in values.items():
            before = total.get(key, 0)
            total[key] = None if value is None or before is None else before + value
        rows.append(report if detail else {**summary, **values, "missing": len(report["missing"])})
    return {"format": "whab-property-annual-v1", "year": year, "guidance": GUIDANCE, "limits": LIMITS,
            "properties": rows, "totals": totals}
