"""Name-addressed local console; the host owns storage and financial rules."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
lazy from urllib.parse import quote

lazy import httpx

from whab.plugins.documentation import installed_catalog
lazy from whab.plugins.local import local_connection

from . import audit_commands
from .bulk_help import BULK_HELP
from .config import ConfigError, connection_defaults
from .errors import selection_error
from .help import (
    AGENT_WORKFLOW,
    CommandParser,
    account_classification,
    bank_help,
    describe,
    import_help,
    overview,
)
from .identifiers import check_identifiers, host_id, plugin_identifiers
from .runtime_commands import RUNTIME_HELP, add_runtime_parser
from .transaction_change_help import CHANGE_HELP
from .transaction_void_help import VOID_HELP
from .transfer_help import TRANSFER_HELP
lazy from . import client
lazy from .account_commands import account_table, add_account_parser, execute_account
lazy from .account_creation import execute_create
lazy from .account_help import CREATE_HELP
lazy from .bank_commands import add_bank_parser, bank_error, bank_request
lazy from .bulk_commands import add_edit_many, bulk_table, execute_accounts, execute_transactions
lazy from .category_commands import add_category_parser, category_table, execute_categories
lazy from .history_commands import add_history_parser, execute_history
lazy from .insight_commands import add_insights, read_report
lazy from .plan_commands import add_plan_parser, execute_plan, plan_table
lazy from .plugin_commands import (
    add_marketplace,
    add_plugin_controls,
    execute_marketplace,
    settings_operation,
    storage_operation,
)
lazy from .property_commands import add_property, execute_property
lazy from .record_edits import add_note_parser, execute_note, note_table
lazy from .review_commands import review_audit_table
lazy from .runtime_commands import execute_runtime, runtime_table
lazy from .settings_commands import add_settings_parser, execute_settings
lazy from .tag_commands import add_tags, execute_tags
lazy from .transaction_changes import add_change_parsers, execute_changes
lazy from .transaction_commands import add_category_parsers, execute_category
lazy from .transaction_reads import (
    add_uncategorized_parser,
    optimized_read,
    transaction_table,
    uncategorized_report,
)
lazy from .transaction_search import (
    add_search_parser,
    execute_search,
    search_table,
    validate_search,
)
lazy from .transaction_voids import add_void_parsers, execute_void, void_table
lazy from .transfer_commands import (
    add_transfer_parsers,
    execute_transfer,
    transfer_table,
)

PREFIX = "/api/local/v1"
ROOT_COMMANDS = {"budget", "plugin", "runtime", "api", "BUDGET"}
_ROOT_HELP = {
    "budget": "Create and list saved budgets",
    "plugin": "Discover, review and install marketplace plugins; manage activation and settings under a budget name",
    "runtime": "Household access and offline journal recovery",
    "BUDGET": "Address a saved budget by its name or permanent ID",
    "api": "Advanced local operations; use whab api --help",
}
_TRANSACTION_ACTIONS = {
    "history", "non-reviewed", "unreviewed", "uncategorized", "uncategorised", "list",
    "categories", "categorize", "categorise", "note", "edit", "create",
    "review", "review-audit", "edit-many", "transfers", "match-transfer", "unmatch-transfer",
    "match-transfers", "transfer-audit", "repair-transfers", "void", "unvoid",
}


class CommandError(ValueError):
    """A controlled diagnostic safe to show without transport/private values."""


def parser(options, argv=()):
    if argv and argv[0] == "runtime":
        root = CommandParser(prog="whab", parents=[options])
        add_runtime_parser(root.add_subparsers(dest="scope", required=True))
        return root
    root_help = len(argv) == 1 and argv[0] in {"-h", "--help"}
    requested = argv[2] if len(argv) > 2 and argv[0] == "BUDGET" else None
    if requested not in {"account", "category", "plan", "settings", "property", "plugin", "bank", "history", "import", "insights", "tags", "transactions", "trnx"}:
        requested = None
    discovery = requested in {"bank", "import", "plugin"} or bool(argv) and argv[0] == "plugin"
    action = argv[3] if requested in {"transactions", "trnx"} and len(argv) > 3 else None
    if action not in _TRANSACTION_ACTIONS:
        action = None
    needs_cli = not root_help and (requested in {None, "category"}
                                   or requested in {"transactions", "trnx"} and action in {None, "list"})
    selected = None if discovery else {"cli"} if needs_cli else set()
    core_operations = ({("query", "accounts"), ("command", "update_account")}
                       if root_help or requested is not None and not discovery else None)
    catalog = installed_catalog(document_plugins=selected, include_versions=False,
                                core_operations=core_operations)
    check_identifiers(catalog)
    root = CommandParser(prog="whab", parents=[options],
        description="Budget from the command line. Production is the default; choose --environment sandbox for tests.",
        epilog='Transaction corrections: trnx edit TX_ID; manual entry: trnx create; atomic edit-plus-create split: trnx edit-many --file split.json --preserve-balances. Reversible exclusion: trnx void IDS / trnx unvoid IDS. See each command --help for complete examples and recovery.\n\nCategory types: expense, income, transfer, opening_balance. Opening Balance records existing cash/debt separately from income; it never auto-reviews. Use category create/classify --type TYPE. Explicit review: trnx review IDS --reviewed; inspect legacy flags with trnx review-audit. See trnx review --help for classification requirements and atomic recovery.\n\n' + VOID_HELP + "\n\n" + TRANSFER_HELP + "\n\n" + BULK_HELP + "\n\n" + AGENT_WORKFLOW + "\n\nEvery command supports --help. Quote names containing spaces.\n\n" + account_classification(catalog),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    root.epilog += "\n\n" + CREATE_HELP + "\n\n" + RUNTIME_HELP
    groups = root.add_subparsers(dest="scope", required=True, metavar="{budget,plugin,runtime,BUDGET,api}")
    if root_help:
        for name, description in _ROOT_HELP.items():
            groups.add_parser(name, help=description)
        return root
    budget = groups.add_parser("budget", help=_ROOT_HELP["budget"])
    actions = budget.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="List budgets available in this environment")
    create = actions.add_parser("create", help="Create an empty SQLite budget with no optional plugins",
        epilog="Examples:\n  whab budget create empty-budget\n  whab budget create empty-budget --path '~/budgets'\n  whab budget create empty-budget --path ~/budgets/empty-budget.whab\n\nExisting files and duplicate names are refused. Default category templates are included.\nIf a result is uncertain, inspect whab budget list before trying again.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    create.add_argument("name", help="Unique budget name (1–100 characters)")
    create.add_argument("--path", help="Directory or .whab file; expands ~ even when quoted. Default: runtime-managed location")
    add_marketplace(groups, overview(catalog), _ROOT_HELP["plugin"])
    add_runtime_parser(groups)
    scoped = groups.add_parser("BUDGET", help=_ROOT_HELP["BUDGET"],
        epilog=VOID_HELP + "\n\n" + TRANSFER_HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
        usage="whab BUDGET {account,category,plan,settings,property,plugin,bank,history,import,insights,tags,transactions,trnx} ...")
    scoped.add_argument("target", help=argparse.SUPPRESS)
    commands = scoped.add_subparsers(dest="command", required=True)
    if requested in (None, "plugin"):
        add_plugin_controls(commands)
    if requested in (None, "property"):
        add_property(commands)
    if requested in (None, "bank"):
        add_bank_parser(commands, documentation=bank_help(argv, catalog))
    if requested in (None, "history"):
        add_history_parser(commands)
    if requested in (None, "account"):
        add_account_parser(commands, catalog)
    if requested in (None, "category"):
        add_category_parser(commands, catalog)
    if requested in (None, "settings"):
        add_settings_parser(commands)
    if requested in (None, "plan"):
        add_plan_parser(commands)
    if requested in (None, "import"):
        workflow = import_help(argv, catalog)
        imports = commands.add_parser("import", help="Preview or commit a ZIP import into this empty budget",
            epilog="Enable an importer first: whab BUDGET plugin enable ynab-zip-importer\nThen: whab BUDGET import ynab-zip-importer preview --help\n\n" + workflow,
            formatter_class=argparse.RawDescriptionHelpFormatter)
        imports.add_argument("plugin", help="Enabled file importer, for example ynab-zip-importer (ynab is also accepted)")
        stages = imports.add_subparsers(dest="stage", required=True)
        for stage in ("preview", "commit"):
            operation = stages.add_parser(stage, help="Read counts and warnings without changing financial data" if stage == "preview" else "Import the reviewed archive atomically into an empty budget",
                epilog="Example:\n  whab empty-budget import ynab-zip-importer preview '~/Downloads/export.zip' --currency USD\n  whab empty-budget import ynab-zip-importer commit '~/Downloads/export.zip' --currency USD --fingerprint SHA256_FROM_PREVIEW\n\nCommit verifies the reviewed fingerprint, previews again and echoes that parser's identity in the same host lease. Nonempty budgets and changed files/parsers are refused. No automatic retries; after an uncertain commit, preview the same file to inspect alreadyImported before retrying that fingerprint. Imported accounts require classification; exported balances remain unverified estimates.\n\n" + workflow,
                formatter_class=argparse.RawDescriptionHelpFormatter)
            operation.add_argument("file", help="Local ZIP export, at most 10 MiB; quoted ~ expands")
            operation.add_argument("--currency", required=True, help="Confirm the export currency explicitly (USD for YNAB)")
            if stage == "commit":
                operation.add_argument("--fingerprint", required=True, help="Exact SHA-256 fingerprint returned by the reviewed preview")
    if requested in (None, "tags"):
        add_tags(commands)
    if requested in (None, "insights"):
        add_insights(commands)
    if requested in (None, "transactions", "trnx"):
        transactions = commands.add_parser("transactions", aliases=["trnx"], help="Read/edit/create/void transactions; atomic splits and annotations; review transfers", epilog=VOID_HELP + "\n\n" + TRANSFER_HELP + "\n\n" + BULK_HELP + "\n\n" + CHANGE_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
        reads = transactions.add_subparsers(dest="filter", required=True)
        if action in (None, "non-reviewed", "unreviewed"):
            unreviewed = reads.add_parser("non-reviewed", aliases=["unreviewed"], help="List unreviewed, non-deleted transactions",
                epilog="Example: whab empty-budget trnx non-reviewed --month 2026-11\nWithout --month, reads all available history. Never marks transactions reviewed.")
            unreviewed.add_argument("--month", help="Limit to YYYY-MM; default: all history")
        if action in (None, "uncategorized", "uncategorised"):
            add_uncategorized_parser(reads)
        if action in (None, "history"):
            audit_commands.add_read(reads.add_parser("history", help="Original values, last editors and permanent timeline"), "transaction")
        if action in (None, "list"):
            add_search_parser(reads, catalog)
        if action in (None, "categories", "categorize", "categorise"):
            add_category_parsers(reads)
        if action in (None, "note"):
            add_note_parser(reads)
        if action in (None, "edit", "create"):
            add_change_parsers(reads)
        if action in (None, "void", "unvoid"):
            add_void_parsers(reads)
        if action in (None, "review", "review-audit"):
            from .review_commands import add_review_parsers
            add_review_parsers(reads)
        if action in (None, "edit-many"):
            add_edit_many(reads)
        if action in (None, "transfers", "match-transfer", "unmatch-transfer", "match-transfers", "transfer-audit", "repair-transfers"):
            add_transfer_parsers(reads)
    groups.add_parser("api", help=_ROOT_HELP["api"])

    return root


def options_parser():
    options = CommandParser(add_help=False)
    options.add_argument("--home", help="Runtime home; defaults to WHAB_HOME, profile home, then ~/.whab")
    options.add_argument("--environment", choices=("production", "sandbox"), help="Runtime environment (default: explicit profile environment, otherwise production)")
    options.add_argument("--profile", help="Local JSON {home, environment?, ca?}; default: ~/.config/whab/default.budget. Relative home/CA paths resolve beside the profile")
    options.add_argument("--ca", help="Override the runtime CA certificate")
    return options


def configuration(args):
    profile = Path(args.profile).expanduser() if args.profile else Path.home() / ".config" / "whab" / "default.budget"
    defaults = connection_defaults([str(profile)])[1] if args.profile or profile.exists() else {}
    if "url" in defaults:
        raise CommandError("Use a local home profile with whab; use whab-cli for remote profiles.")
    home = args.home or os.environ.get("WHAB_HOME") or defaults.get("home") or str(Path.home() / ".whab")
    environment = args.environment or defaults.get("environment", "production")
    return str(Path(home).expanduser().resolve()), environment, args.ca or defaults.get("ca")


def exchange(connection, method, path, *, accepted=(200,), import_errors=False, plugin_errors=False, bank_errors=False, ledger_errors=False, **kwargs):
    if audit_commands.context.get() and path.endswith(("/commands", "/transaction-tags")):
        body = kwargs["json"]
        body["history"] = {**body.get("history", {}), **audit_commands.context.get()}
    with connection.stream(method, path, **kwargs) as response:
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw.extend(chunk)
            if len(raw) > 16 * 1024 * 1024:
                raise CommandError("WHAB response exceeds 16 MiB.")
        if response.status_code not in accepted:
            if ledger_errors:
                try:
                    body = json.loads(raw)
                    detail = body.get('detail', body.get('error')) if type(body) is dict else None
                except ValueError:
                    detail = None
                message = f'WHAB returned HTTP {response.status_code}'
                if type(detail) is str and 0 < len(detail) <= 1000:
                    message += ': ' + detail
                failure = CommandError(message)
                failure.status_code = response.status_code
                raise failure
            if bank_errors and response.status_code in {400, 409}:
                message = bank_error(raw)
                if message:
                    raise CommandError(message)
            if plugin_errors and response.status_code in {400, 404, 409}:
                message = selection_error(raw)
                if message:
                    raise CommandError(message)
                if response.status_code == 404:
                    raise CommandError("Plugin settings or action unavailable. Check plugin status, dependencies and restart_required.")
            detail = None
            if import_errors and response.status_code in {400, 409, 413}:
                try:
                    body = json.loads(raw)
                    detail = body.get("detail", body.get("error")) if isinstance(body, dict) else None
                except ValueError:
                    pass
            if isinstance(detail, str) and 0 < len(detail) <= 1000:
                raise CommandError(f"WHAB import returned HTTP {response.status_code}: {detail}")
            raise CommandError(f"WHAB returned HTTP {response.status_code}. Inspect whab budget list and plugin status before retrying; no operation was automatically replayed.")
        return json.loads(raw)


def resolve_budget(connection, target):
    rows = exchange(connection, "GET", PREFIX + "/budgets")["budgets"]
    ids = [row for row in rows if row["id"] == target]
    matches = ids or [row for row in rows if row["name"].casefold() == target.casefold()]
    if len(matches) != 1:
        raise CommandError("Unknown or ambiguous budget name. Use a permanent ID from whab budget list.")
    return matches[0]["id"]


def create_path(name, value):
    if value is None:
        return None
    path = Path(value).expanduser().absolute()
    if path.suffix.lower() != ".whab":
        path = path / (quote(name.strip(), safe="") + ".whab")
    return str(path)


def import_file(args):
    """Read bounded bytes and bind explicit confirmation before host acquisition."""
    with Path(args.file).expanduser().open("rb") as stream:
        raw = stream.read(10 * 1024 * 1024 + 1)
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise CommandError("Choose a ZIP export no larger than 10 MiB.")
    if not re.fullmatch(r"[A-Z]{3}", args.currency):
        raise CommandError("Confirm a three-letter uppercase export currency, for example USD.")
    fingerprint = hashlib.sha256(raw).hexdigest()
    if args.stage == "commit" and args.fingerprint != fingerprint:
        raise CommandError("The file does not match the reviewed fingerprint. Preview it again before importing.")
    return raw, fingerprint


def execute_import(connection, identifier, args, raw, fingerprint):
    path = "/budgets/" + quote(identifier, safe="") + "/api/plugins/" + quote(host_id(args.plugin), safe="") + "/import/"
    headers = {"Content-Type": "application/zip", "X-Import-Currency": args.currency}
    preview = exchange(connection, "POST", path + "preview", content=raw, headers=headers, import_errors=True)
    if (not isinstance(preview, dict) or preview.get("fingerprint") != fingerprint or preview.get("currency") != args.currency
            or not isinstance(preview.get("parserIdentity"), str) or not re.fullmatch(r"[!-~]{1,256}", preview["parserIdentity"])):
        raise CommandError("WHAB returned an invalid import preview; nothing was committed.")
    if args.stage == "preview":
        return {**preview, "budgetId": identifier}
    if preview.get("canImport") is not True:
        raise CommandError("This budget cannot import the file. Run preview to inspect the reason; nothing was committed.")
    result = exchange(connection, "POST", path + "commit", content=raw,
        headers={**headers, "X-Import-Fingerprint": fingerprint, "X-Import-Parser": preview["parserIdentity"]}, import_errors=True)
    return {**result, "budgetId": identifier, "fingerprint": fingerprint}


def execute(args, home, environment, ca):
    if args.scope == "BUDGET" and args.command in {"transactions", "trnx"} and args.filter == "list":
        validate_search(args, CommandError)
    raw, fingerprint = import_file(args) if args.scope == "BUDGET" and args.command == "import" else (None, None)
    from .local_transport import LocalClient
    options = {"request_timeout": 1800} if args.scope == "plugin" and args.market_action in {"review", "install"} else {}
    with local_connection(home, environment, ca=ca, client_factory=LocalClient, **options) as connection:
        if args.scope == "plugin":
            return execute_marketplace(connection, args, exchange)
        if args.scope == "budget":
            if args.action == "list":
                return exchange(connection, "GET", PREFIX + "/budgets")
            return exchange(connection, "POST", PREFIX + "/budgets",
                json={"name": args.name, "path": create_path(args.name, args.path)})
        identifier = resolve_budget(connection, args.target)
        prefix = "/budgets/" + quote(identifier, safe="") + PREFIX
        if getattr(args, "audit_view", None) == "transaction":
            return execute_history(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "tags":
            return execute_tags(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "settings":
            return execute_settings(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "plan":
            return execute_plan(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter in {"void", "unvoid"}:
            return execute_void(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter in {"transfers", "match-transfer", "unmatch-transfer", "match-transfers", "transfer-audit", "repair-transfers"}:
            return execute_transfer(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter in {"review", "review-audit"}:
            from .review_commands import execute_review
            return execute_review(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter == "list":
            return execute_search(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter in {"uncategorized", "uncategorised"}:
            params = {"workspace": "personal", "uncategorized": "true",
                      "posted": str(args.posted).lower(), "excludeTransfers": str(args.exclude_transfers).lower(),
                      **({"month": args.month} if args.month else {}), **({"limit": args.limit} if args.limit else {})}
            selected = optimized_read(connection, identifier, prefix, params, exchange, CommandError)
            if selected is not None:
                return selected
        if args.command in {"transactions", "trnx"} and args.filter in {"categories", "categorize", "categorise"}:
            if args.filter != 'categories':
                if len(args.transaction_id) > 1 or args.dry_run or args.atomic or args.format == "table":
                    return execute_transactions(connection, identifier, prefix, args, exchange, CommandError)
                args.transaction_id = args.transaction_id[0]
            return execute_category(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter == "note":
            return execute_note(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter in {"edit", "create"}:
            return execute_changes(connection, identifier, prefix, args, exchange, CommandError)
        if args.command in {"transactions", "trnx"} and args.filter == "edit-many":
            return execute_transactions(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "category":
            return execute_categories(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "account":
            if args.account_action == 'create':
                return execute_create(connection, identifier, prefix, args, exchange, CommandError)
            if args.account_action == 'classify':
                if len(args.account) > 1 or args.dry_run or args.atomic:
                    return execute_accounts(connection, identifier, prefix, args, exchange, CommandError)
                args.account = args.account[0]
            return execute_account(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "history":
            return execute_history(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "property":
            return execute_property(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "bank":
            method, path, kwargs = bank_request(args, identifier)
            return exchange(connection, method, path, bank_errors=True, **kwargs)
        if args.command == "import":
            return execute_import(connection, identifier, args, raw, fingerprint)
        if args.command == "plugin":
            api = "/budgets/" + quote(identifier, safe="") + "/api"
            if args.action in {"settings", "run"}:
                return settings_operation(connection, api, args, exchange, CommandError)
            if args.action == "storage":
                return storage_operation(connection, api, args, exchange)
            if args.action in {"list", "status"}:
                result = exchange(connection, "GET", prefix + "/plugins")
            else:
                if not args.plugin:
                    raise CommandError("Choose a plugin identifier. Use whab plugin list to discover plugins.")
                result = exchange(connection, "POST", prefix + "/plugins", plugin_errors=True,
                                  json={"action": args.action, "plugin": host_id(args.plugin)})
            return plugin_identifiers(result)
        if args.command == "insights" and args.report != "summary":
            return read_report(connection, identifier, prefix, args, exchange, CommandError)
        if args.command == "insights":
            from .currency import budget_currency
            currency = args.currency or budget_currency(connection, identifier, prefix, exchange, CommandError)
            result = exchange(connection, "GET", prefix + "/summary", params={"currency": currency, **({"month": args.month} if args.month else {})})
        else:
            result = exchange(connection, "GET", prefix + "/queries/transactions", params={"workspace": "personal", **({"month": args.month} if args.month else {})})
        if result.get("budgetId") != identifier or not result.get("revision") or "data" not in result:
            raise CommandError("WHAB returned another budget or an invalid response.")
        if args.command in {"transactions", "trnx"}:
            if args.filter in {'uncategorized', 'uncategorised'}:
                accounts = exchange(connection, 'GET', prefix + '/queries/accounts', params={'workspace': 'personal'})
                if accounts.get('budgetId') != identifier or accounts.get('revision') != result['revision']:
                    raise CommandError('WHAB changed while reading account names or returned another budget. Run the read again.')
                return uncategorized_report(result, accounts, args)
            result["data"] = [row for row in result["data"] if not row.get("reviewed", False) and not row.get("deleted", False)]
        return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        options = options_parser()
        # Legacy provider --profile after bank profile-save is distinct from the global connection profile.
        if "profile-save" in argv and not any(arg.partition("=")[0] == "--provider-profile" for arg in argv):
            start = argv.index("profile-save")
            if argv[start-1:start] == ["bank"]:
                argv[start:] = [arg.replace("--profile", "--provider-profile", 1) if arg.partition("=")[0] == "--profile" else arg
                                for arg in argv[start:]]
        global_args, remaining = options.parse_known_args(argv)
        if remaining and remaining[0] == "api":
            # The advanced adapter retains its existing operation-specific help.
            if "--help" in remaining or "-h" in remaining:
                return client.main(remaining[1:])
            home, environment, ca = configuration(global_args)
            forwarded = ["--home", home, "--environment", environment]
            if ca:
                forwarded += ["--ca", ca]
            return client.main([*forwarded, *remaining[1:]])
        if remaining and remaining[0] not in ROOT_COMMANDS and not remaining[0].startswith("-"):
            remaining.insert(0, "BUDGET")
        args = parser(options, remaining).parse_args(remaining, namespace=global_args)
        if args.scope == "runtime":
            result = execute_runtime(args, CommandError)
            if args.command == "household-access":
                return 0
        elif args.scope == "plugin" and args.market_action in {None, "list"}:
            result = describe(installed_catalog())
        else:
            with audit_commands.context.set(audit_commands.metadata(args)):
                result = execute(args, *configuration(args))
        if (getattr(args, "command", None) == "property"
                and getattr(args, "activity_action", None) == "download" and args.output == "-"):
            if sys.stdout.buffer.write(result) != len(result):
                raise CommandError("Incomplete PDF output. Discard the partial file.")
            sys.stdout.buffer.flush()
            return 0
        if getattr(args, "audit_view", None) and args.format == "table":
            print(audit_commands.table(result))
        elif args.scope == "runtime" and args.format == "table":
            print(runtime_table(result))
        elif getattr(args, "command", None) == "plan" and args.format == "table":
            print(plan_table(result))
        elif getattr(args, "format", None) == "table":
            print(void_table(result) if getattr(args, "filter", None) in {"void", "unvoid"} else review_audit_table(result) if getattr(args, "filter", None) == "review-audit" else transfer_table(result) if getattr(args, "filter", None) in {"transfers", "match-transfer", "unmatch-transfer", "match-transfers", "transfer-audit", "repair-transfers"} else account_table(result) if args.command == "account" and args.account_action == "create" else bulk_table(result) if "dryRun" in result and args.command != "category" else account_table(result) if args.command == "account" else category_table(result) if args.command == "category"
                  else note_table(result) if args.filter == "note" else search_table(result) if args.filter == "list" else transaction_table(result))
        else:
            print(json.dumps(result, allow_nan=False))
        return 0
    except SystemExit:
        raise
    except (CommandError, ConfigError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, httpx.HTTPError):
        print(json.dumps({"error": "WHAB command failed. Check the runtime, profile and selected budget. Inspect state before retrying; commands are never automatically replayed."}), file=sys.stderr)
        return 1
