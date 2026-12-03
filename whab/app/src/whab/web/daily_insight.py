"""Resolve the daily comparison request into a bounded, read-only report snapshot."""

from calendar import month_name
from dataclasses import replace

from whab.domain.dates import shift_month, today
from whab.plugins.sdk import MAX_INSIGHT_MONTHS, DailySpendingComparison, _insight_month
from whab.plugins.ui_render import MAX_UI_QUERY_FIELDS
from whab.services.ledger import InsightRangeTooLarge
from whab.web.insight_options import spending_filter_choices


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


def _filters(snapshot, query):
    choices = spending_filter_choices(snapshot)
    options = {"max_fields": MAX_UI_QUERY_FIELDS}
    ledger_filters = {}
    for key, plural in (("account", "accounts"), ("category", "categories")):
        name = "pace_" + key
        available = [row["id"] for row in choices[plural]]
        include = set(query.getlist(name))
        exclude = set(query.getlist(name + "_except"))
        none = query.getlist(name + "_none")
        native = query.getlist(name + "_set")
        # A plain HTML form with all checkboxes unchecked sends only its presence marker.
        if native == ["1"] and not include and not exclude and not none:
            none = ["1"]
        options[plural] = choices[plural]
        options[key + "_ids"] = [value for value in available if value in include or (exclude and value not in exclude)]
        options[key + "_none"] = bool(none or (exclude and not options[key + "_ids"]))
        if (sum(map(bool, (include, exclude, none))) > 1 or (none and none != ["1"])
                or (native and (native != ["1"] or exclude))):
            options["error"] = f"Choose {plural} to include, exclude, or deselect all."
        elif (include | exclude).difference(available):
            options["error"] = f"Choose {plural} available for this budget and currency."
        elif options[key + "_none"]:
            ledger_filters["match_none"] = True
        elif include or exclude:
            values = options[key + "_ids"]
            if key == "category":
                values = [None if value == "uncategorized" else value.removeprefix("category:") for value in values]
            ledger_filters[key + "_ids"] = tuple(values)
    return options, ledger_filters


def daily_insight_snapshot(snapshot, query, service):
    observed = today()
    focus = query.get("pace_focus", min(snapshot.month, observed[:7]))
    options, filters = _filters(snapshot, query)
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
