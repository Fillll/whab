"""Monthly planning over the addressed host's currency projection and guarded writes."""

import argparse

lazy from whab.plugins import format_money

from .category_commands import resolve_category
from .record_edits import edit_options, intent, saved_edit
from .transaction_commands import checked
from .transaction_reads import terminal_text

PLAN_HELP = """Examples with a fictional budget:
  whab "My budget" category group create Projects
  whab "My budget" category create Supplies --parent Projects --target 25000
  whab "My budget" plan show --month 2026-12 --format table
  whab "My budget" plan assign "Projects / Supplies" --amount 25000 --month 2026-12 --agent Codex
  whab "My budget" plan show --month 2026-12 --status overspent
  whab "My budget" plan fund-next --amount 10000 --month 2026-12
  whab "My budget" plan rollover balance --month 2026-12
  whab "My budget" plan show --month 2027-01

Amounts are integer currency minor units. For USD, 25000 means $250.00.
Assignments and next-month funding set absolute amounts. Zero releases the allocation.
Rollover applies from the specified month into the following month for one currency.
Category carries each envelope balance forward. Balance pools the signed balances.
Use --revision from plan show to save a decision against the plan you inspected."""


def add_plan_parser(commands):
    plan = commands.add_parser("plan", help="Inspect monthly envelopes, assign money and choose rollover",
                               epilog=PLAN_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = plan.add_subparsers(dest="plan_action", required=True)
    show = actions.add_parser("show", help="Read monthly funding and category spending",
                              description="Available = carryover + assigned − net spending. "
                              "A positive balance is underspent, a negative balance is overspent, and zero is balanced. "
                              "Filters select envelopes. The summary always covers the whole month and currency.")
    select = show.add_mutually_exclusive_group()
    select.add_argument("--category", help='Expense category ID, unique exact name or "Group / Category"')
    select.add_argument("--group", help="Category group ID or unique exact name")
    show.add_argument("--status", choices=("underspent", "balanced", "overspent"), help="Filter by envelope balance")
    show.add_argument("--format", choices=("json", "table"), default="json",
                      help="Choose exact JSON minor units (default) or a formatted currency table")
    assign = actions.add_parser("assign", help="Set the total assigned to an expense category for a month")
    assign.add_argument("category", help='Expense category ID, unique exact name or "Group / Category"')
    fund = actions.add_parser("fund-next", help="Set the amount reserved from this month for the next month")
    for writer in (assign, fund):
        writer.add_argument("--amount", required=True, type=int, help="Absolute nonnegative amount in minor units")
    rollover = actions.add_parser("rollover", help="Set how this month's balances carry into the next month")
    rollover.add_argument("mode", choices=("category", "balance"), help="Carry each envelope or pool their net balance")
    for command in (show, assign, fund, rollover):
        command.add_argument("--month", required=command is not show,
                             help="YYYY-MM, the source month for rollover and next-month funding. Reads default to this month.")
        command.add_argument("--currency", default="USD", help="Supported uppercase ISO currency code (default USD)")
    for writer in (assign, fund, rollover):
        edit_options(writer)


def envelope_status(available):
    if available < 0:
        return "overspent"
    return "underspent" if available > 0 else "balanced"


def execute_plan(connection, identifier, prefix, args, exchange, error):
    params = {"currency": args.currency, "includeEnvelopes": "true"}
    if args.month:
        params["month"] = args.month

    def read():
        result = checked(exchange(connection, "GET", prefix + "/summary", params=params, ledger_errors=True),
                         identifier, error)
        data = result["data"]
        if "envelopes" not in data:
            raise error("Monthly plans require WHAB 2.94 or later. Update the running host.")
        if data["currency"] != args.currency or (args.month and data["month"] != args.month):
            raise error("The host returned a different month or currency. Inspect the addressed plan.")
        return result

    observed = read()
    data = observed["data"]
    envelopes = data["envelopes"]
    action = args.plan_action
    if action == "show":
        if args.category:
            envelopes = [resolve_category(envelopes, args.category, error)]
        elif args.group:
            group = resolve_category(data["groups"], args.group, error, parent=True)
            envelopes = [row for row in envelopes if row["parentId"] == group["id"]]
        if args.status:
            envelopes = [row for row in envelopes if envelope_status(row["available"]) == args.status]
        return {**observed, "budget": args.target, "data": with_envelopes(data, envelopes)}

    payload = {"month": args.month}
    if action == "assign":
        selected = resolve_category(envelopes, args.category, error)
        payload.update(categoryId=selected["id"], assigned=args.amount)
        operation = "assign"
    elif action == "fund-next":
        payload.update(currency=args.currency, assigned=args.amount)
        operation = "assign_next_month"
    else:
        payload.update(currency=args.currency, mode=args.mode)
        operation = "set_rollover_mode"

    def verify(result):
        saved = result["data"]
        if action == "assign":
            rows = [row for row in saved["envelopes"] if row["id"] == selected["id"]]
            matches = len(rows) == 1 and rows[0]["assigned"] == args.amount
        else:
            rows = []
            matches = (saved["summary"]["assignedNextMonth"] == args.amount if action == "fund-next"
                       else saved["rolloverMode"] == args.mode)
        if not matches:
            raise error("The saved plan differs from the requested change.")
        return with_envelopes(saved, rows)

    original = intent(args, observed, operation, payload)
    return saved_edit(connection, identifier, prefix, args, exchange, error, original, observed, read, verify,
                      inspect="plan show")


def with_envelopes(data, rows):
    return {**data, "envelopes": [
        {**row, "status": envelope_status(row["available"]), "assignedMinusSpent": row["assigned"] - row["spent"]}
        for row in rows
    ]}


def plan_table(result):
    data = result["data"]
    summary = data["summary"]
    currency = data["currency"]
    incoming = data["incomingRolloverMode"] or "none"
    lines = [
        f"{terminal_text(result['budget'], 100)}  {data['month']}  {currency}",
        f"Ready to assign {format_money(summary['readyToAssign'], currency)}  ·  "
        f"Funding capacity {format_money(summary['fundingCapacity'], currency)}  ·  "
        f"Reserved for next month {format_money(summary['assignedNextMonth'], currency)}",
        f"Rollover in: {incoming}  ·  Rollover out: {data['rolloverMode']}  ·  Budget starts {data['budgetStartMonth']}",
    ]
    cells = [["Category", "Target", "Carryover", "Assigned", "Spent", "Available", "Status"]]
    for row in data["envelopes"]:
        path = terminal_text(f"{row['group']} / {row['name']}", 56)
        cells.append([path, *(format_money(row[key], currency) for key in
                              ("target", "carryover", "assigned", "spent", "available")), row["status"]])
    if len(cells) > 1:
        widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
        lines.extend("  ".join([row[0].ljust(widths[0]), *(value.rjust(width)
                        for value, width in zip(row[1:-1], widths[1:-1], strict=True)), row[-1]]) for row in cells)
    elif "savedRevision" not in result:
        lines.append("No matching envelopes.")
    return "\n".join(lines)
