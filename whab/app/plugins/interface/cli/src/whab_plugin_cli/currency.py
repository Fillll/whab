"""Currency selection and exact decimal notation at the command-line boundary."""

import re

lazy from whab.plugins import StoreError, currency_code, currency_minor_units, minor_units


def budget_currency(connection, identifier, prefix, exchange, error, *, save=None):
    path = prefix + "/settings/currency"
    method, options = ("GET", {}) if save is None else ("PUT", {"json": {"defaultCurrency": save}})
    result = exchange(connection, method, path, ledger_errors=True, **options)
    if result.get("budgetId") != identifier:
        raise error("Currency settings returned a different budget.")
    try:
        received = currency_code(result.get("defaultCurrency"))
    except StoreError as failure:
        raise error(str(failure)) from None
    if save is not None and received != save:
        raise error("The saved default currency did not match the requested currency. Read settings currency again.")
    return received


def entered_amount(text, currency, error):
    """Dotted amounts are major units. Undotted integers retain the original CLI contract."""
    if len(text) > 64 or not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", text):
        raise error("Enter an amount such as 250.00, using a period and no grouping separators.")
    try:
        places = currency_minor_units(currency)
        whole, point, fraction = text.partition(".")
        if fraction[places:].strip("0"):
            raise error(f"{currency} supports {places} fractional digits. Enter an exact amount.")
        digits = whole + fraction[:places].ljust(places, "0") if point else whole
        return minor_units(int(digits), currency)
    except StoreError as failure:
        raise error(str(failure)) from None


def decimal_amount(value, currency, *, grouped=False):
    places = currency_minor_units(currency)
    whole, fraction = divmod(abs(value), 10**places)
    integer = f"{whole:,}" if grouped else str(whole)
    digits = f"{fraction:0{places}d}".rstrip("0").ljust(2, "0")
    return f"{'-' if value < 0 else ''}{integer}.{digits}"


def display_money(value, currency):
    number = decimal_amount(abs(value), currency, grouped=True)
    prefix = "$" if currency == "USD" else f"{currency} "
    return f"{'-' if value < 0 else ''}{prefix}{number}"
