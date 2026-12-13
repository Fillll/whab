"""Resolve the daily comparison request into a bounded, read-only report snapshot."""

from calendar import month_name
from dataclasses import replace

from whab.domain.dates import shift_month, today
from whab.plugins.sdk import MAX_INSIGHT_MONTHS, DailySpendingComparison, _insight_month
from whab.services.ledger import InsightRangeTooLarge
from whab.web.insight_options import compact_filters, spending_filter_choices


def _label(month):
    return f"{month_name[int(month[5:])]} {month[:4]}"


def _references(mode, options):
    focus = options["focus"]
    if mode == "previous":
        return [shift_month(focus, -1)]
    if mode == "month":
        return [options["reference"]]
    if mode in {"average3", "average6", "average12"}:
        count = int(mode[7:])
        return [shift_month(focus, -offset) for offset in range(count, 0, -1)]
    if mode in {"months", "selected"}:
        return [value.strip() for value in options["selected"].split(",")]
    if mode == "range":
        start, end = options["start"], options["end"]
        count = _insight_month(end) - _insight_month(start) + 1
        if not 1 <= count <= MAX_INSIGHT_MONTHS:
            raise ValueError("Choose an inclusive range of 1 to 24 months.")
        return [shift_month(start, offset) for offset in range(count)]
    raise ValueError("Choose a listed comparison.")


def daily_insight_snapshot(snapshot, query, service):
    observed = today()
    focus = query.get("pace_focus", min(snapshot.month, observed[:7]))
    options, filters = compact_filters(spending_filter_choices(snapshot), query, "pace")
    options.update(focus=focus, mode=query.get("pace_mode", "previous"), latest=observed[:7])
    try:
        _insight_month(focus)
        if focus > observed[:7]:
            raise ValueError("Choose a focus month through the current month.")
        previous = shift_month(focus, -1)
        options.update(reference=query.get("pace_reference", previous), selected=query.get("pace_selected", previous),
                       start=query.get("pace_from", shift_month(focus, -3)), end=query.get("pace_to", previous))
        months = _references(options["mode"], options)
        if not 1 <= len(months) <= MAX_INSIGHT_MONTHS or len(set(months)) != len(months):
            raise ValueError("Choose 1 to 24 distinct comparison months.")
        for month in months:
            _insight_month(month)
            if month > observed[:7] or (month == observed[:7] and options["mode"] not in {"previous", "month", "months"}):
                raise ValueError("Averages use completed months. A single comparison may also use the current month.")
        if options["mode"] == "months" and len(months) > 6:
            raise ValueError("Choose up to six months for separate lines, or compare their average.")
        if len(months) == 1:
            label = _label(months[0])
        elif options["mode"] in {"months", "selected"}:
            label = f"Average of {len(months)} selected months"
        else:
            label = f"{len(months)}-month average · {_label(months[0])} – {_label(months[-1])}"
    except ValueError as error:
        options["error"] = str(error)
        return snapshot, options

    if "error" in options:
        return snapshot, options
    try:
        rows = service.insight_daily_spending(snapshot.workspace, (focus, *months), snapshot.currency, observed, **filters)
        daily = DailySpendingComparison(rows[focus], tuple(rows[month] for month in months), label, individual=options["mode"] == "months")
        return replace(snapshot, daily_spending=daily), options
    except InsightRangeTooLarge as error:
        options["error"] = str(error)
    except ValueError:
        options["error"] = "Could not read this spending comparison. Refresh Insights or choose fewer months."
    return snapshot, options
