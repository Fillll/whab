"""Proportional layouts for a ranked breakdown of exact minor-unit totals."""

from itertools import accumulate


def _tiles(rows, total, x=0, y=0, width=100, height=100):
    """Bisect around half the weight, splitting along the longer side."""
    if len(rows) == 1:
        rows[0].update(x=x, y=y, width=width, height=height)
        return
    boundaries = list(accumulate(row["amount"] for row in rows[:-1]))
    cut = min(range(len(boundaries)), key=lambda i: abs(2 * boundaries[i] - total))
    part = boundaries[cut]
    left, right = rows[:cut + 1], rows[cut + 1:]
    if width * 1.5 >= height:
        dx = width * part / total
        _tiles(left, part, x, y, dx, height)
        _tiles(right, total - part, x + dx, y, width - dx, height)
    else:
        dy = height * part / total
        _tiles(left, part, x, y, width, dy)
        _tiles(right, total - part, x, y + dy, width, height - dy)


def spending_plot(values):
    """Place signed totals in the legend, using only positive amounts for area and share."""
    rows = sorted((dict(row) for row in values if row["amount"]),
                  key=lambda row: (-row["amount"], row["label"].casefold(), row["id"]))
    positive = [row for row in rows if row["amount"] > 0]
    total = sum(row["amount"] for row in positive)
    if positive:
        _tiles(positive, total)
        cumulative = boundary = 0
        for row in positive:
            start = cumulative
            cumulative += row["amount"]
            end = (cumulative * 1000 + total // 2) // total
            row.update(start=start * 100 / total, end=cumulative * 100 / total, tenths=end - boundary,
                       length=row["amount"] * 100 / positive[0]["amount"])
            boundary = end
    return {"rows": rows, "positive": positive, "total": total, "net": sum(row["amount"] for row in rows)}
