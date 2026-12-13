"""Name-addressed Insights, including reports installed after the CLI was built."""

import argparse
from datetime import date

from .currency import budget_currency
lazy from .subscription_commands import add_subscription_views, manage_subscriptions

_BUNDLED = ("monthly-spending", "spending-pace", "transaction-calendar")
_REPORTS = {
    "list": ("Discover built-in and enabled plugin reports on this budget", ""),
    "filters": ("List eligible account, group and category labels and IDs", "--currency USD"),
    "summary": ("Read the core monthly budget summary", "--month 2026-02 --currency USD"),
    "overview": ("Read the monthly summary and six-month spending amounts and shares",
                 "--month 2026-02 --group-by category --group Travel"),
    "categories": ("Rank positive net expense totals with uncategorized spending separate", "--month 2026-02"),
    "payees": ("Read the five largest payees after categorized refunds", "--month 2026-02"),
    "monthly-spending": ("Read monthly totals and aligned stacked series",
                         "--from 2025-09 --to 2026-02 --group-by category"),
    "spending-pace": ("Read cumulative daily values and comparison lines",
                      "--month 2026-02 --compare average3 --exclude-group Travel"),
    "transaction-calendar": ("Read daily inflows and outflows, optionally expand one day", "--day 2026-02-14"),
    "subscriptions": ("Read costs, review plans and payments, or explicitly set a subscription label",
                      "--month 2026-02 --category 'Fun / Music' --cadence monthly"),
    "plugin": ("Run any enabled Insights plugin by exact ID", "monthly-spending --group-by group"),
}
_HELP = """Reports return read-only JSON for graphing. Start with whab BUDGET insights list.
For subscriptions use data.choices. For other reports use insights filters
for labels or IDs. Repeat a filter to include several choices. Different filters
intersect. Accounts default to on-budget. Only subscriptions set-label writes labels.
Check budgetId, revision and data.currency before combining reads. Monetary values
are integer minor units. Divide by 10 ** data.currencyMinorUnits for display.
Plugin records are in data.insights. Chart values follow chart.months in order.
Daily arrays start on day 1 and stop at the last observed day. A calendar day
shows signed cash flow (outgoing negative), unlike positive spending totals.
If a report is missing, verify plugin status. Correct filters or retry a changed
revision. Only enabled plugins can run. Detailed output can contain private data."""
_FIELDS = ("tag", "exclude_tag", "untagged", "plugin", "all_accounts", "month", "currency", "from", "to", "group_by", "contributors", "compare",
           "reference", "day", "account", "group", "category", "exclude_account", "exclude_group", "exclude_category")


def add_insights(commands):
    parser = commands.add_parser("insights", help="Inspect reports and chart data as JSON",
                                 epilog=_HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    reports = parser.add_subparsers(dest="report", required=True)
    for report, (description, example) in _REPORTS.items():
        command = reports.add_parser(report, help=description, description=description,
            epilog=f"Example: whab example-budget insights {report} {example}\n\n{_HELP}",
            formatter_class=argparse.RawDescriptionHelpFormatter)
        if report == "list":
            continue
        command.add_argument("--month", help="YYYY-MM, default current month. Sets the focus or reporting month.")
        command.add_argument("--currency", help="One ISO currency, e.g. EUR. Defaults to the budget currency.")
        if report == "subscriptions":
            command.epilog += """
Requires Subscriptions 1.5+ enabled on this budget. Match exact labels from
data.choices. Repeated choices combine within a filter. Read data.byCategory,
data.byPayee and data.months. Active plans with unknown frequency count toward
actual charges only. The default report includes no payment records.
Use insights subscriptions plans or payments to drill down. Review payments
before using insights subscriptions set-label. No model or bank sync runs.
Tag filters need Subscriptions 1.6+ and apply to the report only.
Example: whab Practice insights subscriptions --tag Work"""
            add_subscription_views(command)
        if report not in {"summary", "filters"}:
            from .tag_commands import filter_options
            filter_options(command)
        if report == "plugin":
            command.add_argument("plugin", help="Enabled ID from insights list. Only use options supported by its report.")
        if report in {"monthly-spending", "spending-pace", "plugin"}:
            command.add_argument("--from", help="Inclusive first YYYY-MM for monthly bars or a range average (up to 24 months)")
            command.add_argument("--to", help="Inclusive last YYYY-MM. Monthly bars default to six months ending at --month.")
        if report == "overview":
            command.add_argument("--all-accounts", action="store_const", const="1",
                                 help="Include off-budget accounts too. Can combine with --exclude-account.")
            command.epilog += """
For overview, data.accounts includes off-budget choices. Use --account for
an explicit selection from either section. The unfiltered budget summary,
trend, purchases and changePercent stay intact. Read data.breakdown for the
filtered totals, purchase count, change and series in months order. amounts
are signed net expenses. sharesBps uses 10000 for 100% of positive net
spending and null for a month without any positive balances."""
        if report in {"overview", "monthly-spending", "spending-pace", "plugin"}:
            for key, label in (("account", "account name"), ("group", "category group"), ("category", "Group / Child or Uncategorized")):
                selection = command.add_mutually_exclusive_group()
                selection.add_argument("--" + key, action="append", help=f"Include by {label} or ID. Repeatable.")
                selection.add_argument("--exclude-" + key, action="append", help=f"Exclude by {label} or ID. Repeatable.")
        if report in {"overview", "monthly-spending", "plugin"}:
            command.add_argument("--group-by", choices=("group", "category"), help="Stack by category group (default) or category")
        if report in {"monthly-spending", "plugin"}:
            command.add_argument("--contributors", action="store_const", const="1",
                                 help="Include up to five contributing payees, accounts, categories and amounts per bucket")
        if report in {"spending-pace", "plugin"}:
            command.add_argument("--compare", choices=("previous", "month", "months", "average3", "average6",
                                                        "average12", "selected", "range"),
                                 help="Previous month (default), specific month, separate months, trailing average, "
                                      "selected average or range average (--from and --to). Averages use completed months.")
            command.add_argument("--reference", action="append",
                                 help="YYYY-MM for month, repeat for months (up to 6 lines) or selected (up to 24 averaged)")
        if report in {"transaction-calendar", "plugin"}:
            command.add_argument("--day", help="YYYY-MM-DD. Sets the month and includes this day's transactions and category totals.")


def read_report(connection, identifier, prefix, args, exchange, error):
    params = {key: value for key in _FIELDS if (value := getattr(args, key, None)) is not None}
    report = args.report
    tags = {key: value if isinstance(value, list) else [value] for key, value in params.items()
            if key in {"tag", "exclude_tag", "untagged"}}
    if report == "subscriptions" and args.subscription_view:
        if tags:
            raise error("Use tag filters with the subscriptions report, outside subscription management.")
        return manage_subscriptions(connection, identifier, prefix, args, exchange, error)
    if report in _BUNDLED:
        params["plugin"] = report
        report = "plugin"
    if report == "subscriptions":
        params["month"] = args.month or date.today().strftime("%Y-%m")
        params["currency"] = (args.currency or budget_currency(connection, identifier, prefix, exchange, error)).upper()
        filters = {key: getattr(args, key) for key in ("account", "category", "payee", "cadence") if getattr(args, key)}
        result = exchange(connection, "POST", prefix.removesuffix("/local/v1") + "/plugin-settings/subscriptions",
                          headers={"Authorization": ""}, plugin_errors=True,
                          json={"action": "insight", "workspace": "personal", "month": params["month"],
                                "currency": params["currency"], "filters": filters, **({"tags": tags} if tags else {})})
    else:
        result = exchange(connection, "GET", f"{prefix}/insights/{report}", params=params, ledger_errors=True)
    data = result.get("data")
    if (result.get("budgetId") != identifier or not result.get("revision") or not isinstance(data, dict)
            or data.get("report") != report or data.get("plugin") != params.get("plugin")
            or ("currency" in params and data.get("currency") != params["currency"].upper())
            or ("month" in params and data.get("month") != params["month"])):
        raise error("WHAB returned an invalid or mismatched Insights report. Check the budget and refresh.")
    if report == "list":
        status = exchange(connection, "GET", prefix + "/plugins", plugin_errors=True)
        if any(capability["name"] == "subscriptions.insight"
               for row in status["plugins"] if row["id"] == "subscriptions" and row["active"]
               for capability in row["compatibility"]["capabilities"]):
            data["reports"].append({"report": "subscriptions", "title": "Subscriptions"})
    return result
