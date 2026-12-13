"""Persistent transaction tag catalog, audit and bulk edits."""

import argparse

HELP = """Examples
  whab Practice tags list
  whab Practice tags create Business --color '#386ec7'
  whab Practice tags rename Business Work --color '#6055b7'
  whab Practice tags assign tx1 tx2 --tag Work --tag Subscription --cadence monthly --agent Codex --dry-run
  whab Practice tags remove tx1 --tag Work --agent Codex
  whab Practice tags history tx1
  whab Practice tags delete Work --dry-run
  whab Practice trnx list --tag Work --exclude-tag Subscription
  whab Practice insights overview --untagged
  whab api describe --offline --plugin cli --operation tags.assign

Use an exact name or ID. Changes write immediately unless you pass --dry-run.
You can pass the returned revision to --expected-revision on the real write.
Deleting a definition removes every assignment of that tag. History retains
original names and the self-declared actor. Tag changes never set category
attribution or review flags. Subscription uses the enabled Subscriptions
plugin without AI. It requires posted expenses. A new label without cadence
counts toward actuals with unknown frequency. Use the plan editor to update
matching recurring payments. Run tags history or trnx list to verify the result."""


def filter_options(command):
    command.add_argument("--tag", action="append", help="Include any matching tag name or ID. Repeatable.")
    command.add_argument("--exclude-tag", action="append", help="Omit rows with any of these tags. Repeatable.")
    command.add_argument("--untagged", action="store_const", const="1", help="Include rows without tags, alone or alongside --tag.")


def add_tags(commands):
    root = commands.add_parser("tags", help="Manage persistent transaction tags and inspect their history",
                               epilog=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = root.add_subparsers(dest="tag_action", required=True)
    for action, label in (
        ("list", "Show tag IDs, names, colors and Subscription availability"),
        ("create", "Create a custom tag"), ("rename", "Rename or recolor a custom tag, retaining its ID"),
        ("delete", "Delete a custom tag and remove it from every transaction"),
        ("assign", "Add one or more tags to one or more payments"),
        ("remove", "Remove only the specified tags"),
        ("history", "Show tag changes, optionally by transaction ID"),
    ):
        command = actions.add_parser(action, help=label, description=label, epilog=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
        if action in {"rename", "delete"}:
            command.add_argument("tags", nargs=1, metavar="TAG", help="Current tag ID or exact name")
        if action in {"create", "rename"}:
            command.add_argument("name", help="New unique name, up to 100 printable characters")
            command.add_argument("--color", help="Quoted #RRGGBB. Defaults to blue or the current color.")
        if action in {"assign", "remove", "history"}:
            command.add_argument("transactionIds", nargs="*" if action == "history" else "+", metavar="TX_ID",
                                 help="Transaction IDs from trnx list. Omit for all history." if action == "history"
                                 else "One or more transaction IDs from trnx list.")
        if action in {"assign", "remove"}:
            command.add_argument("--tag", dest="tags", action="append", required=True, help="Name or ID. Repeat for multiple tags.")
        if action == "assign":
            command.add_argument("--cadence", choices=("weekly", "monthly", "quarterly", "annual", "unknown"),
                                 help="Subscription billing frequency. Omit to retain the current interval.")
        if action not in {"list", "history"}:
            command.add_argument("--dry-run", dest="dryRun", action="store_true", help="Preview changes without saving.")
            command.add_argument("--expected-revision", dest="expectedRevision", help="Reject a stale preview.")
            command.add_argument("--agent", help="Record this agent in tag history. Defaults to User.")


def execute_tags(connection, identifier, prefix, args, exchange, error):
    fields = ("transactionIds", "tags", "name", "color", "agent", "dryRun", "expectedRevision", "cadence")
    body = {key: value for key in fields if (value := getattr(args, key, None)) is not None}
    body.update(workspace="personal", action=args.tag_action)
    result = exchange(connection, "POST", prefix.removesuffix("/local/v1") + "/transaction-tags",
                      headers={"Authorization": ""}, ledger_errors=True, json=body)
    if (result.get("budgetId") != identifier or not result.get("revision")
            or result.get("action") != args.tag_action or type(result.get("data")) is not list):
        raise error("Invalid tag response. Check the selected budget and inspect tags history before retrying.")
    return result
