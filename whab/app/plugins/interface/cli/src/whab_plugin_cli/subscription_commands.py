"""Subscription review and explicit manual labels in the Insights command family."""

import argparse
from datetime import date

from whab.plugins import currency_minor_units

from .currency import budget_currency
from .transaction_commands import checked

_CADENCES = ("monthly", "quarterly", "annual", "weekly", "unknown")
_FILTERS = {"account": "account", "category": "category", "payee": "merchant", "cadence": "cadence"}


def _filters(parser):
    for key in ("account", "category", "payee"):
        parser.add_argument("--" + key, action="append", help=f"Include exact {key} label. Repeatable.")
    parser.add_argument("--cadence", action="append", choices=_CADENCES, help="Include a billing frequency. Repeatable.")


def add_subscription_views(parser):
    _filters(parser)
    views = parser.add_subparsers(dest="subscription_view", title="Subscription management")
    for view, summary in (
        ("plans", "Read plans, prices, billing intervals and payment counts as of a month"),
        ("payments", "Inspect one month's payments and fingerprints for manual labeling"),
    ):
        command = views.add_parser(view, help=summary, description=summary, argument_default=argparse.SUPPRESS,
            epilog=f"Example: whab Practice insights subscriptions {view} --month 2024-02 --currency USD\n"
                   "Read-only JSON. Amounts are in minor units. Includes private merchant and account labels. "
                   "Use exact labels from the rows. No bank sync or classification runs.",
            formatter_class=argparse.RawDescriptionHelpFormatter)
        command.add_argument("--month", help="YYYY-MM. Defaults to this month.")
        command.add_argument("--currency", help="One ISO currency. Defaults to the budget currency.")
        _filters(command)
        if view == "payments":
            command.add_argument("--status", choices=("unclassified", "needs-review", "subscription",
                                                       "not-subscription", "excluded"), help="Show only this label state.")
    label = views.add_parser("set-label", help="Save a manual subscription decision for matching payments",
        description="Write a label for the selected payment and matching payments in the same account. "
                    "Matches merchant, amount, currency and billing day. No category or balance changes.",
        epilog="Read insights subscriptions payments first. Copy its revision, payment id and fingerprint. "
               "Use a new request ID per decision and reuse it only for an identical retry.\n"
               "Example: whab Practice insights subscriptions set-label --transaction-id ID --fingerprint HASH "
               "--cadence monthly --revision REV --request-id review-1",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    label.add_argument("--transaction-id", required=True, help="Payment id from the reviewed row.")
    label.add_argument("--fingerprint", required=True, help="Fingerprint of the reviewed payment.")
    label.add_argument("--revision", required=True, help="Budget revision from the same read.")
    label.add_argument("--request-id", required=True, help="Unique ID for this decision.")
    decision = label.add_mutually_exclusive_group(required=True)
    decision.add_argument("--cadence", dest="billing", choices=_CADENCES, help="Mark as a subscription at this frequency.")
    decision.add_argument("--not-subscription", action="store_true", help="Mark as a non-subscription.")


def manage_subscriptions(connection, identifier, prefix, args, exchange, error):
    def post(path, **fields):
        result = exchange(connection, "POST", prefix + path, ledger_errors=True,
                          json={"operation": "feature", "workspace": "personal", **fields})
        return checked(result, identifier, error)

    if args.subscription_view == "set-label":
        if args.month or args.currency or any(getattr(args, key) for key in _FILTERS):
            raise error("Use report filters only with a read. Supply the exact reviewed payment to set-label.")
        return post("/commands", expected_revision=args.revision, request_id=args.request_id,
                    payload={"pluginId": "subscriptions", "action": "set_label", "parameters": {
                        "transactionId": args.transaction_id, "fingerprint": args.fingerprint,
                        "isSubscription": not args.not_subscription, "cadence": args.billing or "unknown"}})

    month = args.month or date.today().strftime("%Y-%m")
    currency = (args.currency or budget_currency(connection, identifier, prefix, exchange, error)).upper()
    result = post("/queries", parameters={"pluginId": "subscriptions", "action": "report",
                                          "parameters": {"month": month, "currency": currency}})
    source = result["data"]
    view = args.subscription_view
    rows = source["transactions"] if view == "payments" else source["subscriptions"]
    selected = {field: getattr(args, key) for key, field in _FILTERS.items() if getattr(args, key)}
    if view == "payments":
        rows = [row for row in rows if row["date"][:7] == month]
        if getattr(args, "status", None):
            selected["status"] = [args.status]
    # Return the requested rows only. A plan's full payment history can span years.
    rows = [{k: v for k, v in row.items() if k != "charges"} for row in rows
            if all(row[field] in labels for field, labels in selected.items())]
    return {"budgetId": identifier, "revision": result["revision"], "data": {
        "report": "subscriptions", "month": month, "currency": currency,
        "currencyMinorUnits": currency_minor_units(currency), "asOfDate": source["asOfDate"], view: rows}}
