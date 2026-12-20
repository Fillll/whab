"""Browser register periods over inclusive household-local calendar dates."""

import re
from calendar import month_name, monthrange
from dataclasses import dataclass

from whab.domain.dates import current_month, shift_month
from whab.domain.errors import StoreError
from whab.domain.money import amount_to_minor_units, currency_minor_units
from whab.domain.validation import validate_date
from whab.plugins.ui_render import MAX_UI_QUERY_FIELDS
from whab.services.register_filters import RegisterFilters


@dataclass(frozen=True)
class TransactionPeriod:
    selection: str
    start: str | None
    end: str | None
    month: str
    query_month: str | None
    label: str
    count_label: str


def transaction_period(month, month_token, selection, start, end, all_dates):
    """Keep old month/all-date bookmarks while supporting explicit period filters."""
    legacy_month = selection is None and not all_dates and not start and not end
    if selection is None:
        selection = "all" if all_dates else "custom" if start or end or month_token != "current-month" else "current-month"
    if selection not in {"current-month", "previous-month", "current-year", "previous-year", "custom", "all"}:
        raise ValueError("Invalid transaction period.")
    if selection in {"current-year", "previous-year"}:
        year = int(current_month()[:4]) - (selection == "previous-year")
        month = f"{year:04d}-01"
        start, end = f"{year:04d}-01-01", f"{year:04d}-12-31"
    elif selection in {"current-month", "previous-month"} or legacy_month:
        if selection in {"current-month", "previous-month"}:
            month = current_month() if selection == "current-month" else shift_month(current_month(), -1)
        year, number = map(int, month.split("-"))
        start, end = month + "-01", f"{month}-{monthrange(year, number)[1]:02d}"
    elif selection == "all":
        start = end = None
    for value in (start, end):
        if value is not None:
            validate_date(value)
    if start is not None and end is not None and start > end:
        raise ValueError("Start date must not be after end date.")
    query_month = None
    if start and end and start[:7] == end[:7]:
        year, number = map(int, start[:7].split("-"))
        if start.endswith("-01") and int(end[-2:]) == monthrange(year, number)[1]:
            query_month = start[:7]
    if selection in {"current-year", "previous-year"}:
        label = start[:4]
    elif query_month:
        label = f"{month_name[int(query_month[-2:])]} {query_month[:4]}"
    elif start and end:
        label = f"{start} – {end}"
    elif start:
        label = f"From {start}"
    elif end:
        label = f"Through {end}"
    else:
        label = "Custom dates"
    return TransactionPeriod(selection, start, end, month, query_month, label,
                             label if start or end else "All dates")


REPEATED_COLUMNS = ("tx_category", "tx_group", "tx_payee", "tx_except_payee")
_SINGLE_COLUMNS = ("tx_uncategorized", "tx_no_categories", "tx_no_payees", "tx_memo", "tx_min", "tx_max", "tx_receipt")


def register_columns(query, currency, receipts, workspace):
    """Parse register-only URL values without dropping or rounding selections."""
    if len(query.multi_items()) > MAX_UI_QUERY_FIELDS or any(
        len(key) > 4096 or len(value) > 4096 for key, value in query.multi_items()
    ):
        raise StoreError("Too many transaction filter values. Choose fewer items or whole groups.")
    if not any(key in query for key in (*REPEATED_COLUMNS, *_SINGLE_COLUMNS)):
        return None
    if any(len(query.getlist(key)) > 1 for key in _SINGLE_COLUMNS):
        raise StoreError("Choose each transaction filter setting only once.")
    if any(key in query and query[key] != "1" for key in ("tx_uncategorized", "tx_no_categories", "tx_no_payees")):
        raise StoreError("Invalid transaction selection.")
    if ("tx_no_categories" in query and any(key in query for key in ("tx_category", "tx_group", "tx_uncategorized"))
            or sum(key in query for key in ("tx_no_payees", "tx_payee", "tx_except_payee")) > 1):
        raise StoreError("Choose one selection mode for each column.")
    if any(not item.strip() for key in ("tx_category", "tx_group") for item in query.getlist(key)):
        raise StoreError("Select a category or group.")
    memo = query.get("tx_memo", "").strip()
    if len(memo) > 1000:
        raise StoreError("A memo filter can contain up to 1000 characters.")

    def amount(key):
        if key not in query:
            return None
        value = query[key].strip()
        if (not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", value)
                or len(value.partition(".")[2]) > currency_minor_units(currency)):
            raise StoreError("Enter a signed amount with the precision of the selected currency.")
        return amount_to_minor_units(value, currency)

    minimum, maximum = amount("tx_min"), amount("tx_max")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise StoreError("Minimum amount must not exceed maximum amount.")
    receipt = query.get("tx_receipt")
    if receipt is not None and (receipt not in {"yes", "no"} or not receipts or not receipts.supported):
        raise StoreError("Choose an available receipt filter.")
    return RegisterFilters(
        categories=frozenset(query.getlist("tx_category")), groups=frozenset(query.getlist("tx_group")),
        uncategorized="tx_uncategorized" in query, no_categories="tx_no_categories" in query,
        payees=frozenset(query.getlist("tx_payee")), no_payees="tx_no_payees" in query,
        except_payees=frozenset(query.getlist("tx_except_payee")),
        memo=memo.casefold(), minimum=minimum, maximum=maximum,
        receipt_ids=frozenset(receipts.index(workspace)["transactionIds"]) if receipt else frozenset(),
        with_receipt=None if receipt is None else receipt == "yes",
    )
