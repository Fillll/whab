"""The name-addressed console adapter for the public property feature."""

import argparse
import json
import re

from . import property_activity, property_reports
from .transaction_commands import checked

GUIDE = """Setup and discovery (fictional example)
  whab budget list
  whab Practice plugin enable property
  whab Practice plugin status
If property is enabled but inactive and restart_required is true, pause.
Let the temporary CLI authority exit after several idle seconds without polling.
For a persistent app, ask its operator to restart it. Reopen and check once.
  whab Practice plugin status
Continue only when property shows active: true. Read a fresh revision.
  whab Practice property list --include-archived
  whab Practice property get HOME_ID
Use a saved budget name or permanent ID. Installation and activation require
local owner access.
List returns the current revision, properties with propertyId and accountId,
eligible availableAccounts and separate totals by currency. Get returns
periods with periodId, valuations with transactionId and full change history.
Copy IDs exactly. Reads require budget read permission. Demo is unavailable.
Find posted IDs with property candidates. Read property activity for linked
payments, projects, disbursements, mortgage options and equity. Run property
document --help for private evidence. Use property payment set --dry-run first.
Use property report, portfolio, worksheet, sale and export for annual reports.
Use whab plugin list for offline machine-readable operation schemas."""

WRITE = """Writes require edit permission. Use the revision from the reviewed read,
a fresh request ID per change and integer account minor units (USD 125 = $1.25).
Dates are YYYY-MM-DD through today. Use --dry-run to validate without saving.
The preview does not reserve IDs. Inspect its ledgerPayload before submitting.
A write returns JSON with the saved property and a new revision. On conflict,
read again. For uncertain saves, inspect get/list and budget history, preserve
all original arguments and retry the exact ID and revision only. After restart
read again before refreshing the revision. Reused IDs reject changed data."""

FACTS = {
    "address": "Address or location, up to 300 characters",
    "state": "Two-letter US state or DC",
    "county": "County name",
    "parcelId": "County parcel identifier",
    "purchaseDate": "Purchase date, YYYY-MM-DD",
    "purchasePrice": "Purchase price in minor units, independent of account balance",
    "purchaseSource": "Purchase evidence or citation",
}
FIELDS = {*FACTS, "name", "currency", "accountId", "newAccount", "openingBalance", "propertyId",
          "requestId", "date", "value", "author", "rationale", "link", "source", "periodId", "start",
          "end", "status", "current", "includeArchived", "search"}


def option(key):
    return "--" + re.sub("[A-Z]", lambda m: "-" + m[0].lower(), key)


class PropertyParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, json.dumps({"error": message, "help": self.prog + " --help"}) + "\n")


def add_property(commands):
    root = commands.add_parser("property", help="Manage homes, payments, PDFs, annual reports and sale scenarios",
        description="Track homes, payments, projects, escrow and private PDFs with one manual off-budget Home account per property.",
        epilog=GUIDE, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = root.add_subparsers(dest="property_action", required=True, parser_class=PropertyParser)
    target = "HOME_ID --account-id ACCOUNT_ID --currency USD"
    for verb, summary, example in (
        ("list", "List active homes, separate currency totals and unused eligible accounts", "--include-archived"),
        ("search", "Find homes by facts, property ID or account ID", "Maple"),
        ("get", "Read one property's facts, balance, prior edits, periods and valuations", "HOME_ID"),
    ):
        parser = actions.add_parser(verb, help=summary, description=summary,
            epilog=f"Example\n  whab Practice property {verb} {example}\nRead-only JSON. Correct invalid IDs and repeat safely.\n\n" + GUIDE,
            formatter_class=argparse.RawDescriptionHelpFormatter)
        if verb == "get":
            parser.add_argument("propertyId", metavar="HOME_ID", help="Exact propertyId from property list")
        else:
            if verb == "search":
                parser.add_argument("search", help="Case-insensitive substring of a property fact or ID")
            parser.add_argument("--include-archived", dest="includeArchived", action="store_true", help="Include archived homes outside active totals")

    def write(group, verb, summary, example, note):
        parser = group.add_parser(verb, help=summary, description=summary + ". " + note,
            epilog=f"Example after substituting the IDs and revision from your read\n  whab Practice property {example} --revision REV --request-id maple-{example.split()[0]}-{verb}-1\n\n" + WRITE + "\n\n" + GUIDE,
            formatter_class=argparse.RawDescriptionHelpFormatter)
        if verb != "create":
            parser.add_argument("propertyId", metavar="HOME_ID", help="Exact propertyId from property list")
            parser.add_argument("--account-id", dest="accountId", required=True, help="Bound accountId from the same property")
        parser.add_argument("--currency", required=True, help="Account ISO currency, for example USD. No conversion")
        parser.add_argument("--revision", required=True, help="Exact revision from property list/get")
        parser.add_argument("--request-id", dest="requestId", required=True, help="Unique ID, retained for an identical retry")
        parser.add_argument("--dry-run", action="store_true", help="Validate and show the ledger effect without writing")
        return parser

    property_activity.add_activity(actions, write, GUIDE)
    property_reports.add_reports(actions, write, option, GUIDE)
    create = write(actions, "create", "Register a home and return its permanent ID",
        'create --name Maple --new-account "Maple Home" --currency USD --opening-balance 25000000',
        "Bind one unused open manual off-budget Home with known balance or open one at an explicit balance. No starting entry is added.")
    bind = create.add_mutually_exclusive_group(required=True)
    bind.add_argument("--account-id", dest="accountId", help="Unused account ID from availableAccounts. Its balance stays unchanged")
    bind.add_argument("--new-account", dest="newAccount", help="Unique name for a new Home account. Requires --opening-balance")
    create.add_argument("--opening-balance", type=int, dest="openingBalance", help="Starting balance in minor units for --new-account only")
    edit = write(actions, "edit", "Correct facts while preserving the account binding and earlier details",
        f"edit {target} --county Example", "Omitted fields stay unchanged. Purchase details never move money.")
    for parser in (create, edit):
        parser.add_argument("--name", required=parser is create, help="Property display name")
        for key, description in FACTS.items():
            group = parser if parser is create else parser.add_mutually_exclusive_group()
            group.add_argument(option(key), dest=key, type=int if key == "purchasePrice" else str, help=description, default=argparse.SUPPRESS)
            if parser is edit:
                group.add_argument("--clear-" + option(key)[2:], dest=key, action="store_const", const=None,
                                   default=argparse.SUPPRESS, help="Mark this fact unknown")
    write(actions, "archive", "Archive a home as read-only history", f"archive {target}",
          "Removes it from portfolio totals. Keeps the account, binding and every ledger entry.")
    value = write(actions, "value", "Record a sourced manual market value",
        f'value {target} --date 2024-03-12 --value 26000000 --source Appraisal --author Sam --rationale "Recent sales"',
        "Posts only the difference from the current balance. Equal values create no entry. Corrections append at the latest date or later.")
    for key, description in (("value", "Total value in minor units, not the difference"), ("date", "As-of date YYYY-MM-DD"),
                             ("source", "Source or citation"), ("author", "Person or agent supplying the estimate"),
                             ("rationale", "Reason for this value"), ("link", "Optional HTTPS source URL, never fetched")):
        value.add_argument(option(key), required=key != "link", type=int if key == "value" else str, help=description)
    periods = actions.add_parser("period", help="Record or correct inclusive occupancy periods", epilog=GUIDE,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    changes = periods.add_subparsers(dest="period_action", required=True)
    period = write(changes, "set", "Add or replace a complete occupancy period",
        f"period set {target} --status rented --start 2024-01-01 --current",
        "Dates are inclusive. Omitted dates are unknown. No overlap or ledger changes. Prior changes remain in history.")
    period.add_argument("--period-id", dest="periodId", help="Replace a period from property get. Omit to add")
    period.add_argument("--status", required=True, choices=("owner-occupied", "moved-out", "available", "rented"), help="Use available for ready to rent")
    period.add_argument("--start", help="First day YYYY-MM-DD, omit if unknown")
    ending = period.add_mutually_exclusive_group()
    ending.add_argument("--end", help="Last day YYYY-MM-DD, omit if unknown")
    ending.add_argument("--current", action="store_true", help="Still in effect, no end date")
    remove = write(changes, "remove", "Remove a mistaken period from the active timeline",
        f"period remove {target} --period-id PERIOD_ID", "Retains history. No money changes.")
    remove.add_argument("--period-id", dest="periodId", required=True, help="Exact periodId from property get")


def execute_property(connection, identifier, prefix, args, exchange, error):
    action = property_reports.action_name(args, error)
    if action == "period":
        action += "_" + args.period_action
    if action == "search":
        action = "list"
    if getattr(args, "activity_action", None):
        action += "_" + args.activity_action
    if action == "document_list":
        action = "documents"
    params = {k: v for k, v in vars(args).items() if k in FIELDS | property_activity.FIELDS | property_reports.INPUTS
              and (v is not None or action == "edit" and k in FACTS)}
    if action == "document_download":
        return property_activity.download(connection, identifier, prefix, args, params, exchange, error)
    if action == "mortgage_set" and args.clear:
        params["mortgageId"] = None
    read = action in ("list", "get", "activity", "candidates", "documents", "report", "portfolio", "sale", "export")
    if not read:
        params["budgetId"] = identifier
        if action == "document_attach":
            return checked(property_activity.upload(connection, prefix, args, params, exchange, error), identifier, error)
        if action == "payment_set" and not args.dry_run and not args.confirm:
            raise error("Run payment set with --dry-run, then supply --confirm from data.review.confirm.")
        if action == "create" and (("newAccount" in params) != ("openingBalance" in params)):
            raise error("Supply --opening-balance only and always with --new-account.")
        if args.dry_run:
            action, params = "preview", {"action": action, "parameters": params}
            read = True
    feature = {"pluginId": "property", "action": action, "parameters": params}
    body = ({"parameters": feature} if read else
            {"payload": feature, "request_id": args.requestId, "expected_revision": args.revision})
    result = checked(exchange(connection, "POST", prefix + ("/queries" if read else "/commands"),
        ledger_errors=True, json={"operation": "feature", "workspace": "personal", **body}), identifier, error)
    if action == "preview" and result["revision"] != args.revision:
        raise error("Stale property preview. Read the property again before editing.")
    return result
