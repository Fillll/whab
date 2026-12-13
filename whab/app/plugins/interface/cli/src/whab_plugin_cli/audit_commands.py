"""Shared agent labels and paginated read-only history commands."""

import argparse
import json
import os
from contextvars import ContextVar

from .config import ConfigError

context = ContextVar("cli_history", default={})
_OPTIONS = (
    ("session-id", "sessionId", "Stable conversation ID. Codex also accepts CODEX_THREAD_ID"),
    ("session-name", "sessionName", "Display title, never used for matching"),
    ("agent-instance", "instanceId", "Agent instance or sub-identifier"),
    ("parent-session-id", "parentSessionId", "Parent conversation ID, for display only"),
    ("reason", "reason", "Short change reason, up to 500 characters. Never include secrets or prompts"),
)


def add_attribution(parser):
    group = parser.add_argument_group("Permanent history", "Optional with --agent. Use WHAB_AGENT to reuse the label. Keep all values unchanged on retry.")
    for flag, key, help_text in _OPTIONS:
        group.add_argument("--" + flag, dest="audit_" + key, help=help_text + ". Default WHAB_" + flag.upper().replace("-", "_"))


def metadata(args):
    actor = getattr(args, "agent", None) or getattr(args, "audit_agent", None)
    if not actor and hasattr(args, "audit_sessionId"):
        actor = os.getenv("WHAB_AGENT")
        if actor and hasattr(args, "agent"):
            args.agent = actor
    result = {}
    for flag, key, _ in _OPTIONS:
        value = getattr(args, "audit_" + key, None)
        if value is None and actor:
            value = os.getenv("WHAB_" + flag.upper().replace("-", "_"))
        if value is not None:
            result[key] = value
    if actor == "Codex" and "sessionId" not in result and os.getenv("CODEX_THREAD_ID"):
        result["sessionId"] = os.environ["CODEX_THREAD_ID"]
    if result.keys() - {"reason"} and not actor:
        raise ConfigError("Session information requires --agent or WHAB_AGENT.")
    if result.keys() & {"sessionName", "parentSessionId"} and "sessionId" not in result:
        raise ConfigError("Provide --session-id or WHAB_SESSION_ID.")
    if actor and (result or getattr(args, "audit_agent", None) or not hasattr(args, "agent")):
        result.update(actor=actor, actorKind="agent")
    return result


FILTERS = {
    "transaction": "Exact transaction ID", "account": "Account name or ID", "payee": "Payee substring",
    "category": "Category name, parent or ID", "field": "Changed field such as category, memo, amount, date, review, tags or subscription",
    "actor": "Exact actor label", "actorType": "user, agent, importer, provider, plugin or system",
    "interface": "web, cli, api, import, bank, plugin or background", "agent": "Exact declared agent label",
    "sessionId": "Stable session ID", "batchId": "Exact batch ID", "operation": "Operation or action, including undo, redo and restore",
    "since": "Inclusive UTC date or ISO timestamp with offset", "until": "Inclusive UTC date or ISO timestamp with offset",
    "search": "Case-insensitive text across events",
}
FLAGS = {"sessionId": "--session-id", "batchId": "--batch", "actorType": "--actor-type"}
GUIDE = """Examples with fictional IDs
  whab Practice trnx categorize tx-1 --category Groceries --agent Codex --session-id review-1 --session-name "May review" --reason "Checked the receipt"
  whab Practice trnx history tx-1 --field category --format table
  whab Practice trnx history tx-1 --original
  whab Practice history sessions --agent Codex
  whab Practice history session review-1 --agent Codex --summary
  whab Practice history list --events --limit 20 --before EVENT_ID
  whab Practice history show EVENT_ID
  whab api describe --offline --plugin cli --operation history.session --json

Filters intersect. Money uses integer minor units, positive for outflows.
Missing information is null. Use data.next unchanged with --before until null.
Plain history list/show retain the original journal and reversal targets.
Use --events, filters or table format for transaction-level events and annotations.
Session IDs are scoped to an agent and workspace. Names may repeat.
Use WHAB_AGENT, WHAB_SESSION_ID, WHAB_SESSION_NAME, WHAB_AGENT_INSTANCE,
WHAB_PARENT_SESSION_ID and WHAB_REASON to reuse context. Explicit flags win.
Never put credentials or conversation contents in these permanent labels."""


def add_read(parser, view):
    parser.set_defaults(audit_view=view)
    parser.epilog = GUIDE
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    if view == "transaction":
        parser.add_argument("query_transaction", metavar="TX_ID", help="Stable transaction ID")
        parser.add_argument("--original", action="store_true", help="Original, current, provider values and last editors without the timeline")
    if view == "session":
        parser.add_argument("query_sessionId", metavar="SESSION_ID", help="Use the ID from history sessions")
    for key, description in FILTERS.items():
        if (view, key) in {("transaction", "transaction"), ("session", "sessionId")}:
            continue
        parser.add_argument(FLAGS.get(key, "--" + key), dest="query_" + key, help=description)
    if view in ("events", "show"):
        parser.add_argument("--events", action="store_true", help="Use the unified timeline including annotation decisions")
    parser.add_argument("--summary", action="store_true", help="Return filtered totals without event rows")
    parser.add_argument("--limit", type=int, default=50, help="Page size 1–100, default 50")
    parser.add_argument("--before", help="Exact data.next cursor from the preceding page")
    parser.add_argument("--format", choices=("json", "table"), default="json", help="Structured JSON (default) or readable text")


def parameters(args):
    values = {k: v for k in FILTERS if (v := getattr(args, "query_" + k, None)) is not None}
    if args.audit_view == "show":
        values["eventId"] = args.history_target
    if (args.audit_view in ("events", "show") and not values.keys() - {"eventId"}
            and not args.events and not args.summary and args.format == "json" and "~" not in values.get("eventId", "")):
        return None
    values.update(view=args.audit_view, limit=args.limit)
    for flag in ("before", "summary", "original"):
        if value := getattr(args, flag, None):
            values[flag] = value
    return {"audit": values}


def table(result):
    data = result["data"]
    def display(value):
        return "Unavailable" if value is None else json.dumps(value, ensure_ascii=False)
    lines = [" · ".join(f"{key} {value}" for key, value in data["summary"].items())]
    if tx := data.get("transaction"):
        lines.extend([f"Original  {display(tx['original'])}", f"Current   {display(tx['current'])}",
                      f"Provider  {display(tx['providerValues'])}", f"Latest editors  {display(tx['latest'])}"])
    for session in data.get("sessions", []):
        lines.append(f"{session['last']}  {session['agent']}  {session['name'] or 'Untitled'}  {session['id']}  {session['summary']['events']} events")
    for event in data.get("events", []):
        actor, session = event["actor"], event["session"] or {}
        lines.append(f"{event['timestamp']}  {event['transactionId'] or 'Budget'}  {event['action']} / {event['operation']}  "
                     f"{actor['name']} ({actor['type']}, {actor['interface'] or 'unavailable'})  {event['eventId']}")
        if session or event["reason"]:
            lines.append(f"  {session.get('name') or ''}  {session.get('id') or ''}  {event['reason'] or ''}")
        for part in event["changes"]:
            lines.append(f"  {part['field']}  {display(part['before'])} → {display(part['after'])}")
    if data["next"]:
        lines.append(f"Next page  --before {data['next']}")
    return "\n".join(lines)
