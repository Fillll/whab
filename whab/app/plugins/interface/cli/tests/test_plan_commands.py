"""Named planning, guarded readback and month-boundary accounting via the normal CLI."""

import json
from copy import deepcopy

import pytest
from whab_plugin_cli import console
from whab_plugin_cli.plan_commands import execute_plan

from whab.domain.dates import current_month, shift_month
from whab.plugins.local import local_connection


def test_fictional_monthly_plan(tmp_path, monkeypatch, capsys):
    home = tmp_path / "runtime"
    monkeypatch.setenv("HOME", str(tmp_path))
    for key, value in {"WHAB_HOME": str(home), "WHAB_UI": "", "WHAB_PLUGINS": "",
                       "WHAB_STORAGE": "sqlite", "ALLOW_LIVE_PLAID": "false"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("WHAB_BUDGET", raising=False)
    month = current_month()
    following = shift_month(month, 1)
    name = "Fictional monthly plan"

    def cli(*args, ok=True):
        status = console.main(["--home", str(home), "--environment", "sandbox", *args])
        out = capsys.readouterr()
        assert status == (0 if ok else 1), out.err
        if "table" in args:
            return out.out
        return json.loads(out.out if ok else out.err)

    def plan(*args, ok=True):
        return cli(name, "plan", *args, ok=ok)

    with local_connection(home, "sandbox"):
        budget = cli("budget", "create", name)["id"]
        before = plan("show")
        assert before["data"]["month"] == month and before["budgetId"] == budget
        # Supply a known fictional cash snapshot; the exercise below uses ordinary agent commands.
        cli("api", "--budget", budget, "command", "add_account", "--revision", before["revision"],
            "--request-id", "fictional-cash", "--parameters", json.dumps(
                {"name": "Fixture cash", "type": "depository", "balance": 100000}))
        group = cli(name, "category", "group", "create", "Projects")["data"]["id"]
        category = cli(name, "category", "create", "Supplies", "--parent", group, "--target", "30000")["data"]["id"]
        cli(name, "category", "create", "Salary", "--parent", group, "--type", "income")
        assert plan("show", "--group", group)["data"]["envelopes"][0]["status"] == "balanced"
        assignment = ("assign", "Projects / Supplies", "--amount", "25000", "--month", month, "--agent", "Codex")
        first = plan(*assignment)
        assert first["data"]["envelopes"][0]["assigned"] == 25000
        assert plan(*assignment, "--request-id", first["requestId"], "--revision", first["expectedRevision"])["replayed"]
        assert plan("assign", category, "--amount", "20000", "--month", month, "--revision", before["revision"],
                    ok=False)["error"]
        assert plan("assign", category, "--amount", "100001", "--month", month, ok=False)["error"]
        assert plan("assign", category, "--amount", "-1", "--month", month, ok=False)["error"]
        assert plan("assign", "Salary", "--amount", "0", "--month", month, ok=False)["error"]

        for amount in (32000, -2000):
            cli(name, "trnx", "create", "--account", "Fixture cash", "--date", month + "-01", "--payee", "Fixture shop",
                "--currency", "USD", "--category", category, "--amount", str(amount))
        report = plan("show", "--status", "overspent")["data"]
        assert len(report["envelopes"]) == 1 and report["summary"]["spent"] == 30000
        row = report["envelopes"][0]
        assert (row["target"], row["spent"], row["assignedMinusSpent"], row["available"]) == (30000, 30000, -5000, -5000)
        assert "Projects / Supplies" in plan("show", "--group", "Projects", "--format", "table")
        assert "No matching envelopes" in plan("show", "--status", "underspent", "--format", "table")
        assert plan("show", "--currency", "JPY")["data"]["envelopes"] == []

        source = ("--month", month)
        assert "Reserved for next month $50.00" in plan("fund-next", "--amount", "5000", *source, "--format", "table")
        def next_plan():
            return plan("show", "--month", following, "--category", category)["data"]

        assert next_plan()["envelopes"][0]["carryover"] == -5000
        assert next_plan()["summary"]["carriedInSetAside"] == 5000
        plan("rollover", "balance", *source)
        pooled = next_plan()
        assert pooled["incomingRolloverMode"] == "balance" and pooled["envelopes"][0]["carryover"] == 0
        assert pooled["summary"]["balanceCarryover"] == -5000
        plan("rollover", "category", *source)
        plan("assign", category, "--amount", "34000", *source)
        carried = next_plan()["envelopes"][0]
        assert (carried["status"], carried["available"], carried["assignedMinusSpent"]) == ("underspent", 4000, 0)
        assert plan("fund-next", "--amount", "0", *source)["data"]["summary"]["assignedNextMonth"] == 0
        assert plan("assign", category, "--amount", "0", *source)["data"]["envelopes"][0]["assigned"] == 0


@pytest.mark.parametrize("fault", ["old host", "wrong currency", "wrong month", "wrong assignment", "missing row"])
def test_mismatched_plans_never_trigger_another_write(fault):
    argv = ["BUDGET", "Practice", "plan", "assign", "supplies", "--amount", "100", "--month", "2026-12"]
    args = console.parser(console.options_parser(), argv).parse_args(argv)
    state = {"data": {"month": "2026-12", "currency": "USD", "envelopes": [{"id": "supplies", "assigned": 0}]},
             "revision": "before", "budgetId": "practice"}
    if fault == "old host":
        del state["data"]["envelopes"]
    if fault == "wrong currency":
        state["data"]["currency"] = "EUR"
    if fault == "wrong month":
        state["data"]["month"] = "2027-01"
    writes = []

    def exchange(connection, method, path, **kwargs):
        if path.endswith("/settings/currency"):
            return {"budgetId": "practice", "defaultCurrency": "USD"}
        if method == "POST":
            writes.append(kwargs["json"])
            state["revision"] = "saved"
            if fault == "missing row":
                state["data"]["envelopes"] = []
            return {**state, "data": None}
        return deepcopy(state)

    with pytest.raises(console.CommandError):
        execute_plan(None, "practice", "/local", args, exchange, console.CommandError)
    assert len(writes) == (1 if fault in {"wrong assignment", "missing row"} else 0)
