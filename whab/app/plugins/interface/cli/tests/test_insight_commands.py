"""End-to-end agent reports on a fictional budget with no Web interface enabled."""

import json

import pytest
from whab_plugin_cli import console
from whab_plugin_cli.insight_commands import read_report

from whab.plugins.local import local_connection


def test_insights_console(tmp_path, monkeypatch, capsys):
    home = tmp_path / "runtime"
    monkeypatch.setenv("HOME", str(tmp_path))
    for key, value in {"WHAB_HOME": str(home), "WHAB_UI": "", "WHAB_PLUGINS": "",
                       "WHAB_STORAGE": "sqlite", "ALLOW_LIVE_PLAID": "false"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("WHAB_BUDGET", raising=False)

    def cli(*args, ok=True):
        code = console.main(["--home", str(home), "--environment", "sandbox", *args])
        out = capsys.readouterr()
        assert code == (0 if ok else 1), out.err
        return json.loads(out.out if ok else out.err)

    name = "Practice insights"

    def read(report, *args):
        return cli(name, "insights", report, *args)["data"]

    with local_connection(home, "sandbox"):
        budget = cli("budget", "create", name)["id"]
        assert {r["report"] for r in read("list")["reports"]} == {"overview", "categories", "payees"}
        assert "not enabled" in cli(name, "insights", "monthly-spending", ok=False)["error"]
        plugins = {"spending-pace", "monthly-spending", "transaction-calendar"}
        for plugin in sorted(plugins):
            cli(name, "plugin", "enable", plugin)
        assert {r["plugin"] for r in read("list")["reports"] if "plugin" in r} == plugins
        before = cli(name, "insights", "summary")
        cli("api", "--budget", budget, "command", "add_account", "--revision", before["revision"],
            "--request-id", "practice-account", "--parameters", json.dumps(
                {"name": "Travel wallet", "type": "depository", "balance": 90000}))
        group = cli(name, "category", "group", "create", "Trips")["data"]["id"]
        category = cli(name, "category", "create", "Rail", "--parent", group)["data"]["id"]
        for date, amount in [("2024-01-01", "5.00"), ("2024-02-02", "12.34"), ("2024-02-02", "-2.00")]:
            cli(name, "trnx", "create", "--date", date, "--account", "Travel wallet", "--currency", "USD",
                "--payee", "Train", "--category", category, "--amount", amount)
        month = ("--month", "2024-02")
        summary = cli(name, "insights", "summary", *month)
        overview = read("overview", *month)
        assert overview["summary"] == summary["data"]["summary"]
        assert overview["purchases"] == 1 and overview["trend"][-1]["spent"] == 1034
        assert overview["changePercent"] == pytest.approx(106.8)
        chart = overview["breakdown"]
        assert chart["totals"] == [0, 0, 0, 0, 500, 1034] and chart["purchases"] == 1
        assert chart["series"] == [{"id": group, "label": "Trips", "amounts": chart["totals"],
                                    "sharesBps": [None, None, None, None, 10000, 10000]}]
        assert overview["accounts"][0]["group_id"] == "On-budget"
        details = read("overview", *month, "--account", "Travel wallet", "--group", "Trips", "--group-by", "category")
        assert details["breakdown"]["series"][0]["label"] == "Trips / Rail"
        assert read("overview", *month, "--exclude-account", "Travel wallet")["breakdown"]["purchases"] == 0
        assert read("overview", *month, "--all-accounts", "--exclude-category", "Trips / Rail")["breakdown"]["series"] == []
        assert read("overview", *month, "--all-accounts")["breakdown"] == chart
        assert read("categories", *month)["categories"] == [
            {"id": category, "group": "Trips", "name": "Rail", "spent": 1034}]
        assert read("payees", *month)["payees"] == [{"payee": "Train", "spent": 1034}]
        assert read("overview", *month, "--currency", "EUR")["summary"]["spent"] == 0
        choices = read("filters")
        assert {"label": "Trips / Rail", "id": "category:" + category, "group_id": group} in choices["categories"]
        period = ("--from", "2024-01", "--to", "2024-02")
        filters = ("--account", "Travel wallet", "--group", "Trips", "--category", "Trips / Rail",
                   "--category", "Uncategorized")
        chart = read("monthly-spending", *period, *filters, "--group-by", "category",
                     "--contributors")["insights"][0]["chart"]
        assert chart["months"] == ["2024-01", "2024-02"] and chart["totals"] == [500, 1034]
        row = chart["series"][0]["contributors"][1][0]
        assert (row["account"], row["category"], row["payee"], row["amount_cents"]) == (
            "Travel wallet", "Trips / Rail", "Train", 1234)
        simple = read("plugin", "monthly-spending", *period)["insights"][0]["chart"]
        assert simple["totals"] == chart["totals"] and "contributors" not in simple["series"][0]
        assert read("monthly-spending", *period, "--exclude-group", group)["insights"][0]["chart"]["totals"] == [0, 0]
        pace = read("spending-pace", *month, "--compare", "range", "--from", "2023-12", "--to", "2024-01",
                    *filters)["insights"][0]["daily_chart"]
        assert pace["focus"][:2] == [0, 1034] and len(pace["focus"]) == 29
        assert pace["comparisonMonths"] == ["2023-12", "2024-01"]
        assert pace["comparisons"][0]["values"] == [250] * 29
        assert pace["throughDay"] == 29 and pace["focusTotal"] == 1034
        assert pace["comparisons"][0]["total"] == 250 and pace["comparisons"][0]["difference"] == 784
        average = read("spending-pace", *month, "--compare", "selected", "--reference", "2024-01",
                       "--reference", "2023-12")["insights"][0]["daily_chart"]
        assert average["comparisons"][0]["values"] == pace["comparisons"][0]["values"]
        lines = read("spending-pace", *month, "--compare", "months", "--reference", "2024-01",
                     "--reference", "2023-12", "--exclude-account", "Travel wallet")["insights"][0]["daily_chart"]
        assert len(lines["comparisons"]) == 2 and lines["focus"] == [0] * 29
        totals = read("transaction-calendar", *month)["insights"][0]["calendar"]
        assert totals["inflow"] == 200 and totals["outflow"] == 1234 and len(totals["days"]) == 29
        assert "transactions" not in totals["days"][1] and totals["days"][1]["transactionCount"] == 2
        day = read("transaction-calendar", "--day", "2024-02-02")["insights"][0]["calendar"]["days"][1]
        assert day["date"] == "2024-02-02" and [t["amount"] for t in day["transactions"]] == [-1234, 200]
        assert day["categories"] == [{"category": "Trips / Rail", "outflow": 1234}]
        assert cli(name, "insights", "summary", *month) == summary
        cli(name, "plugin", "enable", "subscriptions")
        # Enabling this plugin requires a restart. Do not advertise it prematurely.
        assert "subscriptions" not in {row["report"] for row in read("list")["reports"]}


def test_report_refuses_mismatched_data():
    args = console.parser(console.options_parser()).parse_args(["BUDGET", "Practice", "insights", "overview"])
    with pytest.raises(console.CommandError, match="mismatched"):
        read_report(None, "practice", "", args, lambda *a, **kw: {"budgetId": "different"}, console.CommandError)
