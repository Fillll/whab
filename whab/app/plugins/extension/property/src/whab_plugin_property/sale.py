"""An unposted planning calculation for a single, long-held US residence."""

from datetime import date

from whab.plugins import StoreError

from .annual import GUIDANCE, occupancy


def tax(amount, basis_points):
    return (amount * basis_points + 5000) // 10000


def years_before(when, count):
    try:
        return when.replace(year=when.year - count).isoformat()
    except ValueError:  # Leap day
        return when.replace(year=when.year - count, day=28).isoformat()


def scenario(home, report, params):
    when = params["saleDate"]
    try:
        sale = date.fromisoformat(when)
    except ValueError:
        raise StoreError("Enter a valid sale date in YYYY-MM-DD format.") from None
    purchase = home.get("purchaseDate")
    if sale.year != params["year"] or when != sale.isoformat() or purchase and when < purchase:
        raise StoreError("Choose a sale date within this report year, on or after purchase.")
    price, costs, payoff = params["price"], params.get("sellingCosts"), params.get("payoff")
    realized = None if costs is None else price - costs
    sheet, basis = report["worksheet"], report["basis"]
    adjusted = basis["adjusted"]
    issues = []
    if costs is None or payoff is None:
        issues.append("Enter selling expenses and loan payoff separately, including zero when applicable.")
    if any(p["projectId"] in sheet.get("improvements", []) and p.get("inService", "9999") > when
           for p in report["projects"]) or sheet.get("conversionDate", "") > when:
        adjusted = None
        issues.append("Remove later conversions or improvements from the sale assumptions.")
    if adjusted is None:
        issues.append("Complete the gain basis worksheet for this date.")
    gain = None if adjusted is None or realized is None else realized - adjusted
    start = date.fromisoformat(years_before(sale, 5)).toordinal() + 1
    occupied = occupancy(home, date.fromordinal(start).isoformat(), when)["ownerDays"]
    output = {"propertyId": home["propertyId"], "accountId": home["accountId"], "currency": home["currency"],
              "year": sale.year, "guidance": GUIDANCE, "assumptions": params, "worksheet": sheet,
              "state": home.get("state"), "county": home.get("county"), "ownerDays": occupied,
              "amountRealized": realized, "proceeds": None if realized is None or payoff is None else realized - payoff,
              "adjustedBasis": adjusted, "gain": gain, "depreciationGain": None, "excluded": None,
              "taxableGain": None, "otherGain": None, "federalTax": None, "stateTax": None,
              "estimatedTax": None, "afterTax": None, "missing": issues,
              "limits": ["Planning only. Assumes one US home, straightforward long-term gain and straight-line real estate depreciation.",
                         "Supply cumulative depreciation through the proposed closing. Separate appliances and other personal property.",
                         "No loss deduction, automatic brackets, passive loss release, surtax, special exclusions or state adjustments.",
                         "Rates are supplied effective rates. State assumes the same taxable gain. Check the law for the sale year."]}
    if gain is None:
        return output
    if gain < 0:
        issues.append("Negative gain comparison only. Personal losses and converted-property loss basis require review.")
        return output
    if (home["currency"] != "USD" or not purchase or purchase <= "1997-05-06"
            or purchase >= years_before(sale, 1)):
        issues.append("Tax modeling requires USD and a purchase after May 6, 1997 held longer than one year.")
        return output
    depreciation = min(basis["depreciation"], gain)
    output["depreciationGain"] = depreciation
    eligible = gain - depreciation
    relief = params.get("relief")
    if relief is None:
        issues.append("Choose an explicit exclusion assumption or leave taxable gain unknown.")
        return output
    excluded = 0
    if relief == "full":
        status = sheet.get("filingStatus")
        nonqualified = params.get("nonqualifiedGain")
        if not status or status == "surviving" or occupied is None or occupied < 730 or purchase > years_before(sale, 2):
            issues.append("Full relief needs qualifying ownership, 730 documented residence days and supported filing status.")
            return output
        if nonqualified is None or nonqualified > eligible:
            issues.append("Confirm nonqualified gain after depreciation, from zero through the remaining gain.")
            return output
        excluded = min(eligible - nonqualified, 50000000 if status == "joint" else 25000000)
    elif "nonqualifiedGain" in params:
        raise StoreError("Only provide nonqualified gain when modeling full residence relief.")
    output.update(excluded=excluded, taxableGain=gain - excluded, otherGain=eligible - excluded)
    if not sheet.get("filingStatus") or sheet.get("taxableIncome") is None:
        issues.append("Provide a filing status and taxable income for review before estimating tax.")
        return output
    if "gainRate" in sheet and "depreciationRate" in sheet:
        output["federalTax"] = tax(eligible - excluded, sheet["gainRate"]) + tax(depreciation, sheet["depreciationRate"])
    if home.get("state") and "stateRate" in sheet:
        output["stateTax"] = tax(gain - excluded, sheet["stateRate"])
    if output["federalTax"] is None or output["stateTax"] is None:
        issues.append("Review state and all three effective rates, including any explicit zero.")
    else:
        output["estimatedTax"] = output["federalTax"] + output["stateTax"]
        if output["proceeds"] is not None:
            output["afterTax"] = output["proceeds"] - output["estimatedTax"]
    return output
