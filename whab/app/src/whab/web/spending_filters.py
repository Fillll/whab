"""Shared date and selection semantics for built-in spending reports."""

from calendar import monthrange

from whab.domain.dates import current_month, shift_month
from whab.domain.errors import StoreError
from whab.domain.validation import validate_date
from whab.services.ledger import MAX_REPORT_MONTHS
from whab.web.insight_options import compact_filters, spending_filter_choices


def spending_filters(snapshot, query, *, prefix="overview", all_accounts=False):
    """A missing account filter defaults to on-budget unless a report opts into all."""
    choices = spending_filter_choices(snapshot, include_off_budget=True)
    options, filters = compact_filters(choices, query, prefix)
    options["account_groups"] = [
        {"name": name, "accounts": accounts} for name in ("On-budget", "Off-budget")
        if (accounts := [row for row in choices["accounts"] if row["group_id"] == name])
    ]
    group_by = query.get(prefix + "_group", "group")
    options["group_by"] = group_by
    if group_by not in ("group", "category") or len(query.getlist(prefix + "_group")) > 1:
        options["error"] = "Choose groups or categories."
    explicit_all = query.getlist(prefix + "_account_all")
    if explicit_all and (explicit_all != ["1"] or "account_ids" in filters or options["account_none"]):
        options["error"] = "Choose all accounts or a selection."
    elif not all_accounts and not explicit_all and not options["account_none"] and "account_ids" not in filters:
        options["account_ids"] = [a.id for a in snapshot.accounts if a.on_budget]
        if options["account_ids"]:
            filters["account_ids"] = tuple(options["account_ids"])
        else:
            filters["match_none"] = options["account_none"] = True

    return choices, options, filters


def report_dates(options, query, month, *, default="month", prefix="overview"):
    """Resolve calendar presets in household time, keeping the chosen month as an anchor."""
    period = query.get(prefix + "_period", default)
    # Native GET forms can supply a reference directly. Enhanced navigation puts it in the path.
    if period in ("month", "last3", "last6", "selected") and (prefix + "_year" in query or prefix + "_month" in query):
        year = query.get(prefix + "_year", month[:4])
        number = month[5:] if period == "selected" else query.get(prefix + "_month", month[5:])
        if (any(len(query.getlist(prefix + "_" + key)) > 1 for key in ("year", "month")) or
                len(year) != 4 or not year.isascii() or not year.isdigit() or not "1900" <= year <= "2200" or
                number not in {f"{n:02d}" for n in range(1, 13)}):
            options["error"] = "Choose a valid month and year."
        else:
            month = f"{year}-{number}"
            options["anchor"] = month
    now = current_month()
    year = now[:4]
    previous = str(int(year) - 1)
    presets = {
        "month": (month, month),
        "current": (now, now),
        "last3": (max("1900-01", shift_month(month, -2)), month),
        "last6": (max("1900-01", shift_month(month, -5)), month),
        "year": (year + "-01", year + "-12"),
        "previous": (previous + "-01", previous + "-12"),
        "selected": (month[:4] + "-01", month[:4] + "-12"),
    }
    first, last = presets.get(period, (month, month))
    start = first + "-01"
    end = f"{last}-{monthrange(int(last[:4]), int(last[5:]))[1]:02d}"
    if period == "custom":
        start, end = query.get(prefix + "_from", ""), query.get(prefix + "_to", "")
    options.update(period=period, start=start, end=end)
    if any(len(query.getlist(prefix + "_" + key)) > 1 for key in ("period", "from", "to")) or (
        period != "custom" and period not in presets
    ):
        options["error"] = "Choose one date range."
        return
    try:
        validate_date(start)
        validate_date(end)
        if not "1900-01-01" <= start <= end <= "2200-12-31":
            raise StoreError("Invalid range.")
    except StoreError:
        options["error"] = "Choose a valid start date and an end date on or after it."
        return
    if end[:7] >= shift_month(start[:7], MAX_REPORT_MONTHS):
        options["error"] = f"Choose a date range covering at most {MAX_REPORT_MONTHS} calendar months."
