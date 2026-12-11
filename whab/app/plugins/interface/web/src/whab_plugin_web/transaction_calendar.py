"""Presentation of validated calendar results. Financial classification belongs to the report."""

from calendar import monthrange
from datetime import date, timedelta


def calendar_grid(month, inflows, outflows):
    year, number = map(int, month.split("-"))
    first, length = monthrange(year, number)
    return {"offset": (first + 1) % 7, "length": length,
            "peak": max(1, *inflows, *outflows)}


def calendar_detail(month, buckets, requested_day, transactions, category_labels):
    buckets = list(buckets)
    active_days = [i for i, ids in enumerate(buckets, 1) if ids]
    selected = active_days[-1] if active_days else 1
    for index in range(1, len(buckets) + 1):
        if requested_day == f"{month}-{index:02d}":
            selected = index
            break
    day = date.fromisoformat(f"{month}-{selected:02d}")
    by_id = {row["id"]: row for row in transactions}
    rows = [by_id[identifier] for identifier in buckets[selected - 1]]
    categories = {}
    for row in rows:
        if row["amount"] > 0:
            label = category_labels.get(row["categoryId"], "Uncategorized")
            categories[label] = categories.get(label, 0) + row["amount"]
    return {"number": selected, "date": day.isoformat(), "label": f"{day:%A, %B} {day.day}",
            "previous": (day - timedelta(days=1)).isoformat(), "next": (day + timedelta(days=1)).isoformat(),
            "rows": rows, "categories": sorted(categories.items(), key=lambda item: (-item[1], item[0]))}
