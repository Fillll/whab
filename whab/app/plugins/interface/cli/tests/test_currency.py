"""Exact decimal entry and the budget-addressed currency shared with Settings."""

import json

import pytest
from whab_plugin_cli import console
from whab_plugin_cli.currency import budget_currency, decimal_amount, display_money, entered_amount

from whab.domain.dates import current_month
from whab.plugins import SUPPORTED_CURRENCIES, currency_minor_units
from whab.plugins.local import local_connection


def test_decimal_point_means_major_units_for_every_supported_currency():
    for currency in SUPPORTED_CURRENCIES:
        scale = 10 ** currency_minor_units(currency)
        assert entered_amount("250.00", currency, ValueError) == 250 * scale
        assert decimal_amount(250 * scale, currency) == "250.00"
        assert entered_amount("25000", currency, ValueError) == 25000
    for text, currency, value in (("-0.01", "CAD", -1), ("-1.234", "KWD", -1234),
                                  ("15.0001", "CLF", 150001), ("1.1000", "EUR", 110)):
        assert entered_amount(text, currency, ValueError) == value
        assert entered_amount(decimal_amount(value, currency), currency, ValueError) == value
    assert display_money(-1234567, "KWD") == "-KWD 1,234.567"
    assert display_money(4, "JPY") == "JPY 4.00"
    for text, currency in (("1.001", "EUR"), ("250.50", "JPY"), ("250,00", "USD"),
                           ("NaN", "USD"), ("1e2", "GBP"), ("9" * 65, "EUR"),
                           ("99999999999999999.12", "EUR"), ("1.00", "XYZ")):
        with pytest.raises(ValueError):
            entered_amount(text, currency, ValueError)


@pytest.mark.parametrize("response, save", [({"budgetId": "other"}, None),
    ({"budgetId": "one", "defaultCurrency": "XYZ"}, None), ({"budgetId": "one", "defaultCurrency": "USD"}, "EUR")])
def test_currency_response_is_verified(response, save):
    with pytest.raises(ValueError):
        budget_currency(None, "one", "/local", lambda *a, **k: response, ValueError, save=save)


def test_headless_budget_currency_and_decimal_operations(tmp_path, monkeypatch, capsys):
    home = tmp_path / "runtime"
    monkeypatch.setenv("HOME", str(tmp_path))
    for key, value in {"WHAB_HOME": str(home), "WHAB_UI": "", "WHAB_PLUGINS": "", "WHAB_STORAGE": "sqlite",
                       "ALLOW_LIVE_PLAID": "false"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("WHAB_BUDGET", raising=False)
    name = "Currency practice"

    def cli(*args, ok=True):
        status = console.main(["--home", str(home), "--environment", "sandbox", *args])
        out = capsys.readouterr()
        assert status == (0 if ok else 1), out.err
        return json.loads(out.out if ok else out.err)

    with local_connection(home, "sandbox"):
        budget = cli("budget", "create", name)["id"]
        assert cli(name, "settings", "currency")["defaultCurrency"] == "USD"
        assert cli(name, "settings", "currency", "KWD")["defaultCurrency"] == "KWD"
        assert cli("default", "settings", "currency")["defaultCurrency"] == "USD"
        assert cli(name, "settings", "currency", "ZZZ", ok=False)["error"]
        assert cli(name, "insights", "summary")["data"]["currency"] == "KWD"
        month = current_month()
        plan = cli(name, "plan", "show")["data"]
        assert (plan["currency"], plan["summaryAmounts"]["spent"]) == ("KWD", "0.00")
        group = cli(name, "category", "group", "create", "Travel")["data"]["id"]
        category = cli(name, "category", "create", "Rail", "--parent", group, "--target", "250.00")["data"]
        assert (category["targetAmount"], category["target"], category["currency"]) == ("250.00", 250000, "KWD")
        account = cli(name, "account", "create", "Pocket", "--type", "depository", "--on-budget")["data"]
        assert account["currency"] == "KWD"
        # Supply a known Sandbox snapshot for allocation.
        cli("api", "--budget", budget, "command", "add_account", "--revision", cli(name, "plan", "show")["revision"],
            "--request-id", "fictional-currency-cash", "--parameters", json.dumps(
                {"name": "Fictional reserves", "type": "depository", "balance": 1000000, "currency": "KWD"}))
        assign = cli(name, "plan", "assign", category["id"], "--month", month, "--amount", "250.00")
        assert assign["data"]["envelopes"][0]["amounts"]["assigned"] == "250.00"
        fund = cli(name, "plan", "fund-next", "--month", month, "--amount", "12.345")
        assert fund["data"]["summaryAmounts"]["assignedNextMonth"] == "12.345"
        assert cli(name, "plan", "assign", category["id"], "--month", month, "--amount", "250.0001", ok=False)["error"]
        assert cli(name, "plan", "show")["revision"] == fund["revision"]
        yen = cli(name, "category", "create", "Yen rail", "--parent", group, "--target", "250.00", "--currency", "JPY")["data"]
        assert (yen["currency"], yen["target"], yen["targetAmount"]) == ("JPY", 250, "250.00")
        assert cli(name, "plan", "show", "--currency", "JPY")["data"]["currency"] == "JPY"
        transaction = cli(name, "trnx", "create", "--account", "Pocket", "--date", month + "-01", "--payee", "Rail",
                          "--amount", "1.235")["data"]["createdIds"][0]
        assert cli(name, "trnx", "edit", transaction, "--amount", "2.345")["data"]["changes"][0]["after"]["amount"] == 2345
        cli(name, "settings", "currency", "USD")
        assert "KWD" in cli(name, "trnx", "edit", transaction, "--amount", "250.00", ok=False)["error"]
        assert cli(name, "trnx", "edit", transaction, "--amount", "-2.125", "--currency", "KWD")["data"]["changes"][0]["after"]["amount"] == -2125
        legacy = cli(name, "trnx", "edit", transaction, "--amount", "6125")["data"]["changes"][0]["after"]
        assert (legacy["amount"], legacy["currency"]) == (6125, "KWD")
        assert cli(name, "trnx", "edit", transaction, "--currency", "KWD", "--note", "test", ok=False)["error"]
        assert cli(name, "settings", "currency")["defaultCurrency"] == "USD"
