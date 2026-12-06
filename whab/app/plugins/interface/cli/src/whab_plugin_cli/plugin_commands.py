"""Device installation and budget-scoped operations advertised by plugin owners."""

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

lazy from whab.plugins.operation_schema import validate_value

from .identifiers import cli_id, host_id, plugin_identifiers

MARKET_HELP = """whab plugin catalog
whab plugin review bank-logos
whab plugin install --token TOKEN
whab BUDGET plugin enable bank-logos
whab BUDGET plugin settings bank-logos

Review prepares the exact packages and dependencies and returns a single-use token valid
for 15 minutes on this host. Installation affects this WHAB environment. Enablement and
settings are separate for each budget. After an interrupted install, inspect the catalog."""
PLUGIN_HELP = """whab BUDGET plugin settings bank-logos
whab BUDGET plugin run bank-logos flush-cache
whab BUDGET plugin settings ai-credentials save-key
whab BUDGET plugin run ai-credentials save-key --input -
whab BUDGET plugin run random-forest-categorization categorization.status

Settings lists the actions and status reported by the active plugin. Add an action name
to see its JSON fields and examples. Run accepts a private JSON file or standard input.
Use whab BUDGET bank --help for bank configuration and plugin storage --help for storage roles.
Enable or disable changes take effect live when supported. Check status for restart_required.
Disabling retains settings. Primary storage is required and the CLI needs no activation."""


def add_marketplace(groups, overview):
    group = groups.add_parser("plugin", help="Discover and install plugins for this WHAB environment",
                              epilog=MARKET_HELP + "\n\n" + overview, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = group.add_subparsers(dest="market_action")
    actions.add_parser("list", help="List installed plugin documentation offline (the default)")
    actions.add_parser("catalog", help="List available marketplace packages, compatible versions, dependencies and installation status")
    review = actions.add_parser("review", help="Prepare a catalog plugin and its dependencies, returning a review token")
    review.add_argument("plugin", help="Plugin ID from whab plugin catalog")
    install = actions.add_parser("install", help="Install the exact packages prepared by a marketplace review")
    install.add_argument("--token", required=True, help="Single-use token from whab plugin review PLUGIN; expires after 15 minutes")


def execute_marketplace(connection, args, exchange):
    path = "/api/plugins/marketplace"
    if args.market_action == "catalog":
        return plugin_identifiers(exchange(connection, "GET", path))
    if args.market_action == "review":
        return plugin_identifiers(exchange(connection, "POST", path + "/review", plugin_errors=True,
                                           json={"pluginId": host_id(args.plugin)}))
    result = exchange(connection, "POST", path + "/install", plugin_errors=True, json={"token": args.token})
    return {**result, "installed": [cli_id(identifier) for identifier in result["installed"]]}


def add_plugin_controls(commands):
    group = commands.add_parser("plugin", help="Manage budget plugins, their settings and storage roles",
                                epilog=PLUGIN_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = group.add_subparsers(dest="action", required=True)
    for action in ("list", "status"):
        actions.add_parser(action, help="Read installed, configured and active plugins for this budget")
    for action in ("enable", "disable"):
        parser = actions.add_parser(action, help=f"{action.capitalize()} one installed plugin for this budget")
        parser.add_argument("plugin", nargs="?", help="Plugin ID from whab plugin list")
    settings = actions.add_parser("settings", help="Read plugin settings and discover actions, or describe one action")
    settings.add_argument("plugin", help="Active plugin ID from whab BUDGET plugin list")
    settings.add_argument("operation", nargs="?", help="Action ID to describe, including fields and an example")
    run = actions.add_parser("run", help="Run one advertised settings action using the addressed budget",
                             epilog=PLUGIN_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    run.add_argument("plugin", help="Active plugin ID")
    run.add_argument("operation", help="Exact action ID from whab BUDGET plugin settings PLUGIN")
    run.add_argument("--input", metavar="FILE", help="UTF-8 JSON object with action fields; use - for stdin. Supply secrets only by file or pipe.")
    storage = actions.add_parser("storage", help="Inspect or change a storage plugin's role",
        epilog="Preview a destination plugin, attach the returned preview ID, and poll status until synced. Promote a healthy copy ID to switch primary. Disable a secondary copy to stop syncing.")
    actions = storage.add_subparsers(dest="storage_action", required=True)
    actions.add_parser("status", help="Read primary, secondary copies, progress and health")
    for action, parameter, description in (
        ("preview", "plugin", "Review an empty destination storage plugin"),
        ("attach", "preview_id", "Attach the reviewed destination and start synchronizing"),
        ("promote", "copy_id", "Make a healthy synced copy the primary"),
        ("disable", "copy_id", "Stop syncing a secondary copy"),
        ("retry", "copy_id", "Ask the host to resume an interrupted copy"),
    ):
        item = actions.add_parser(action, help=description)
        item.add_argument(parameter, help={"plugin": "Installed destination plugin ID", "copy_id": "Copy ID from storage status",
                                           "preview_id": "ID from storage preview"}[parameter])


def read_fields(filename, error):
    if filename is None:
        return {}
    limit = 32 * 1024
    try:
        if filename == "-":
            raw = sys.stdin.buffer.read(limit + 1)
        else:
            with Path(filename).expanduser().open("rb") as stream:
                raw = stream.read(limit + 1)
        fields = json.loads(raw) if len(raw) <= limit else None
        if not isinstance(fields, dict) or {"workspace", "action", "pluginId"} & fields.keys():
            raise ValueError
        return fields
    except (OSError, ValueError, RecursionError):
        raise error("Supply a JSON object up to 32 KiB via --input FILE or --input -. The command supplies workspace, action and pluginId.") from None


def settings_operation(connection, api, args, exchange, error):
    plugin = host_id(args.plugin)
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", plugin):
        raise error("Choose an installed plugin ID from plugin list.")
    path = api + "/plugins/" + plugin + "/settings"
    current = exchange(connection, "GET", path + "/operations", plugin_errors=True)
    documented = {entry["operation"]["name"]: entry for entry in current["operations"]}
    actions = {action["id"]: action for action in current["actions"]}
    if args.action == "settings" and args.operation is None:
        return {**current, "plugin": cli_id(plugin), "operations": [
            {"id": key, "description": entry["operation"]["summary"]} for key, entry in documented.items()]}
    name = args.operation
    if name in actions:
        if args.action == "settings":
            return actions[name]
        if args.input:
            raise error("This settings action takes no input fields.")
        return exchange(connection, "POST", path + "/actions/" + quote(name, safe=""), json={}, plugin_errors=True)
    if name not in documented:
        raise error("Unknown settings action. Read plugin settings PLUGIN to see the available actions.")
    entry = documented[name]
    target, row = entry["transport"], entry["operation"]
    if args.action == "settings":
        return row
    fields = read_fields(args.input, error)
    if target == "categorization":
        body = {**fields, "action": name.removeprefix("categorization."), "pluginId": plugin}
    else:
        body = {**fields, "workspace": "personal", "action": name}
    try:
        validate_value(row["input"], body)
    except ValueError:
        raise error("Input does not match the plugin schema. Read plugin settings PLUGIN ACTION for fields and examples.") from None
    if target == "categorization":
        return exchange(connection, "POST", api + "/categorization", json={"workspace": "personal", "payload": body}, plugin_errors=True)
    # Local settings plugins receive only their public payload, never the host lease credential.
    owner = entry["owner"]
    if target != "local" or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", owner):
        raise error("The host returned an unsupported settings operation.")
    return exchange(connection, "POST", api + "/plugin-settings/" + owner, json=body,
                    headers={"Authorization": ""}, plugin_errors=True)


def storage_operation(connection, api, args, exchange):
    path = api + "/storage/copies"
    action = args.storage_action
    if action == "status":
        return exchange(connection, "GET", path)
    if action == "preview":
        return exchange(connection, "POST", path + "/preview", json={"destination": host_id(args.plugin)}, plugin_errors=True)
    if action == "attach":
        return exchange(connection, "POST", path + "/transition", json={"preview_id": args.preview_id},
                        accepted=(202,), plugin_errors=True)
    return exchange(connection, "POST", path + "/" + quote(args.copy_id, safe="") + "/" + action,
                    json={}, accepted=(200,) if action == "disable" else (202,), plugin_errors=True)
