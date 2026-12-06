"""Read and change the same budget preferences and saved copies as Web Settings."""

from pathlib import Path
from urllib.parse import quote


def add_settings_parser(commands):
    settings = commands.add_parser("settings", help="Read or change budget preferences and saved copy locations",
        epilog="Use plugin settings PLUGIN for plugin actions, bank --help for providers and history --help for snapshots.")
    actions = settings.add_subparsers(dest="preference", required=True)
    actions.add_parser("list", help="Read budget currency, theme and hidden sidebar accounts")
    currency = actions.add_parser("currency", help="Read or set the budget default currency",
        epilog='Examples: whab "My budget" settings currency   |   whab "My budget" settings currency EUR')
    currency.add_argument("code", nargs="?", help="Supported uppercase ISO code. Omit to read the default (initially USD).")
    theme = actions.add_parser("theme", help="Read or set this budget's Web theme on every device",
        epilog="browser follows each browser's saved appearance or system preference. Reload an open web page to see CLI changes.")
    theme.add_argument("theme", choices=("browser", "light", "dark"), nargs="?", help="Theme to save; omit to read it")
    sidebar = actions.add_parser("sidebar", help="List hidden accounts or set an account's sidebar visibility")
    sidebar.add_argument("account_id", nargs="?", help="Account ID from account list; omit to list hidden IDs")
    visibility = sidebar.add_mutually_exclusive_group()
    visibility.add_argument("--show", action="store_true", help="Show this account in the sidebar")
    visibility.add_argument("--hide", action="store_true", help="Hide this account from the sidebar")
    actions.add_parser("copies", help="Show portable budget file and configured save destinations")
    add_copy = actions.add_parser("add-copy", help="Add a named .whab save destination on this device")
    add_copy.add_argument("name", help="Name for the saved copy")
    add_copy.add_argument("path", help="Absolute path to the destination .whab file")
    actions.add_parser("save-copies", help="Save the current portable budget to its configured destinations")


def execute_settings(connection, identifier, prefix, args, exchange, error):
    from .currency import budget_currency
    api = "/budgets/" + quote(identifier, safe="") + "/api"
    operation = args.preference
    if operation == "currency":
        code = budget_currency(connection, identifier, prefix, exchange, error, save=args.code)
        return {"budget": args.target, "budgetId": identifier, "defaultCurrency": code}
    if operation == "theme":
        path = api + "/ui/preferences/theme"
        if args.theme is None:
            return exchange(connection, "GET", path, params={"workspace": "personal"})
        return exchange(connection, "PUT", path, json={"workspace": "personal", "theme": args.theme})
    if operation in {"copies", "add-copy", "save-copies"}:
        if operation == "copies":
            return exchange(connection, "GET", api + "/budget")
        if operation == "save-copies":
            return exchange(connection, "POST", api + "/budget/save", json={})
        path = Path(args.path).expanduser()
        if not path.is_absolute():
            raise error("Choose an absolute destination path for the budget copy.")
        return exchange(connection, "POST", api + "/budget/copies", json={"name": args.name, "path": str(path)})
    path = api + "/ui/preferences"
    if operation == "sidebar":
        if bool(args.account_id) != (args.show or args.hide):
            raise error("Provide an account ID with --show or --hide, or omit both to list hidden accounts.")
        if args.account_id:
            return exchange(connection, "PATCH", path + "/accounts/" + quote(args.account_id, safe=""),
                            json={"workspace": "personal", "visible": args.show})
    result = exchange(connection, "GET", path, params={"workspace": "personal"})
    return {"budgetId": identifier, "theme": "browser", **result} if operation == "list" else {"hiddenAccountIds": result["hiddenAccountIds"]}
