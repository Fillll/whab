"""Console adapter for the optional annual property worksheet and report queries."""

import argparse

MONEY = {
    "land": "Acquisition price allocated to land, excluding closing costs",
    "closingCosts": "Eligible acquisition costs only, separately documented",
    "conversionValue": "Whole property fair market value on conversion",
    "conversionLand": "Land portion of conversion fair market value",
    "conversionBuildingBasis": "Adjusted building basis at conversion, excluding land",
    "rentalIncome": "Reviewed rent after refunds for the year",
    "rentalExpenses": "Reviewed rental deductions before depreciation, excluding principal and reserves",
    "buildingDepreciation": "This year's deductible building and improvement depreciation",
    "applianceDepreciation": "This year's separate appliance depreciation",
    "carryover": "Prior suspended loss for review only, never automatically deducted",
    "depreciationAllowed": "Cumulative real estate depreciation allowed through year end or the modeled sale",
    "depreciationAllowable": "Cumulative real estate depreciation allowable through the same date",
    "taxableIncome": "Taxable income before this sale, for rate review only",
}
RATES = {
    "gainRate": "Assumed effective long-term federal gain rate",
    "depreciationRate": "Assumed unrecaptured section 1250 rate, maximum 2500",
    "stateRate": "Assumed state rate on the same taxable gain",
}
INPUTS = {"year", "portfolio", "source", "conversionDate", "improvements", "filingStatus",
          "saleDate", "price", "sellingCosts", "payoff", "relief", "nonqualifiedGain", *MONEY, *RATES}
HELP = """Read property list --include-archived for HOME_ID and its bound accountId.
Use property activity HOME_ID --account-id ACCOUNT_ID for payment, project
and evidence IDs. Read report for the saved worksheet and review items.
All amounts are integer account minor units. Years are calendar years.
Missing facts remain unknown. Rates are basis points (1500 means 15%).
Tax calculations use US planning assumptions. Read the version and limits
in the response. No filing, provider calls, transfers or register writes."""


def add_reports(actions, write, option, guide):
    scope = "HOME_ID --account-id ACCOUNT_ID --year 2025"
    for verb, summary, example in (
        ("report", "Read one annual report, saved worksheet, evidence IDs and missing inputs", scope),
        ("portfolio", "Compare annual reports for all owned homes including archives, grouped by currency", "--year 2025"),
        ("export", "Return the private accountant packet as JSON, without PDF contents", "--portfolio --year 2025"),
        ("sale", "Model a sale without saving it, using the year's reviewed worksheet",
         scope + " --sale-date 2025-10-01 --price 37000000 --selling-costs 2000000 --payoff 10000000 --relief none"),
    ):
        parser = actions.add_parser(verb, help=summary, description=summary, allow_abbrev=False,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=f"Example after substituting saved IDs\n  whab Practice property {verb} {example}\n"
                   "Budget read permission. Returns private JSON. Keep the output private.\n"
                   "Correct errors and repeat safely. Reads do not reserve a revision.\n\n" + HELP + "\n\n" + guide)
        parser.add_argument("--year", type=int, required=True, help="Four-digit report year, 1900 to 2100")
        if verb == "portfolio":
            continue
        if verb == "export":
            choose = parser.add_mutually_exclusive_group(required=True)
            choose.add_argument("--portfolio", action="store_true", default=None, help="Include all owned homes, including archived")
            choose.add_argument("propertyId", metavar="HOME_ID", nargs="?", help="One exact home, requires --account-id")
        else:
            parser.add_argument("propertyId", metavar="HOME_ID", help="Exact ID from property list")
        parser.add_argument("--account-id", dest="accountId", required=verb != "export", help="Exact Home account from property list")
        if verb == "sale":
            parser.add_argument("--sale-date", dest="saleDate", required=True, help="Hypothetical closing date YYYY-MM-DD within --year")
            for key, note in (("price", "Real estate sale price excluding personal items"),
                              ("sellingCosts", "Selling expenses, excluding debt"),
                              ("payoff", "Loan payoff, enter 0 if debt free"),
                              ("nonqualifiedGain", "Reviewed gain allocated to nonqualified use, required for full relief")):
                parser.add_argument(option(key), dest=key, type=int, required=key == "price", help=note + " in minor units")
            parser.add_argument("--relief", choices=("none", "full"),
                help="Explicitly assume no exclusion or attest all full section 121 tests including spouse and prior sales. Omit if unsure")
    group = actions.add_parser("worksheet", help="Save or remove one year's reviewed assumptions",
        description=HELP, epilog=guide, formatter_class=argparse.RawDescriptionHelpFormatter)
    edits = group.add_subparsers(dest="worksheet_action", required=True)
    for verb, summary in (("set", "Replace the entire worksheet for one year"), ("remove", "Remove one year's worksheet and retain change history")):
        extra = ' --source "Practice review" --land 6500000 --closing-costs 0 --no-improvements' if verb == "set" else ""
        parser = write(edits, verb, summary, f"worksheet {verb} {scope} --currency USD{extra}",
                       "Omitted fields become unknown. Re-read report first. " + HELP)
        parser.add_argument("--year", type=int, required=True, help="Calendar year, 1900 to 2100")
        if verb == "remove":
            continue
        parser.add_argument("--source", required=True, help="Evidence citation and assumptions, up to 500 characters")
        parser.add_argument("--conversion-date", dest="conversionDate", help="Actual date ready for rent, YYYY-MM-DD through the report year")
        parser.add_argument("--filing-status", dest="filingStatus", choices=("single","joint","separate","head","surviving"),
                            help="Filing status. Special surviving-spouse relief requires separate review")
        selection = parser.add_mutually_exclusive_group()
        selection.add_argument("--improvement", dest="improvements", action="append",
            help="Repeat a confirmed, documented project ID still in service. Enter the full list each time")
        selection.add_argument("--no-improvements", dest="improvements", action="store_const", const=[],
                               help="Confirm no eligible capital improvements. Omit both options when unknown")
        for key, note in MONEY.items():
            parser.add_argument(option(key), dest=key, type=int, help=note + " in minor units")
        for key, note in RATES.items():
            parser.add_argument(option(key), dest=key, type=int, help=note + " in basis points")


def action_name(args, error):
    if args.property_action == "export":
        if args.portfolio:
            if args.accountId is not None:
                raise error("Use --portfolio without --account-id.")
        elif not args.propertyId.strip() or not (args.accountId or "").strip():
            raise error("Supply a nonblank HOME_ID and --account-id or choose --portfolio.")
    if args.property_action == "worksheet":
        return "worksheet_" + args.worksheet_action
    return args.property_action
