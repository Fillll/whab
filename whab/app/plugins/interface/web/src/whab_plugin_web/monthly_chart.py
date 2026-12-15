"""Geometry and stable series colors for the typed monthly chart presentation."""

from calendar import monthrange
from hashlib import sha256

from whab.plugins import currency_minor_units


def series_color(identifier):
    """Keep each series hue stable across view changes, reloads and themes."""
    digest = sha256(identifier.encode("utf-8")).digest()
    hue = int.from_bytes(digest[:2], "big") * 360 / 65536
    saturation = 54 + digest[2] % 18
    lightness = 43 + digest[3] % 16
    return f"hsl({hue:.2f} {saturation}% {lightness}%)"


def _tick_step(span, digits):
    major = 10**digits
    target = max(1, (span + 4 * major - 1) // (4 * major))
    scale = 10 ** (len(str(target)) - 1)
    size = (1, 2, 5, 10)[sum(target > step * scale for step in (1, 2, 5))]
    return major * scale * size


def stacked_monthly_plot(months, vectors, currency):
    """Map signed minor-unit series to separate positive and negative stacks."""
    values = [[] for _ in months]
    for vector in vectors:
        for column, amount in zip(values, vector, strict=True):
            column.append(amount)

    positive = [sum(max(0, amount) for amount in column) for column in values]
    negative = [sum(min(0, amount) for amount in column) for column in values]
    high, low = max(positive), min(negative)
    step = _tick_step(high - low, currency_minor_units(currency))
    top = max(step, (high + step - 1) // step * step)
    bottom = low // step * step
    width = max(350, 150 + 65 * len(months))
    left, right = 118, width - 15
    stride = (right - left) / len(months)
    bar_width = min(56, stride * 0.62)

    def y(amount):
        return round(18 + 228 * (top - amount) / (top - bottom), 2)

    columns = []
    for index, (month, amounts) in enumerate(zip(months, values, strict=True)):
        center = round(left + stride * (index + 0.5), 2)
        segments = []
        above, below = 0, 0
        for series, amount in enumerate(amounts):
            if not amount:
                continue
            if amount > 0:
                start, end = above, above + amount
                above = end
            else:
                start, end = below + amount, below
                below = start
            segments.append({
                "series": series, "amount": amount, "y": y(end),
                "height": round(y(start) - y(end), 2),
            })
        net = above + below
        columns.append({
            "month": month, "x": center, "bar_x": round(center - bar_width / 2, 2),
            "net": net, "net_y": y(net), "segments": segments,
        })
    return {
        "width": width, "left": left, "right": right, "bar_width": round(bar_width, 2),
        "ticks": [{"amount": amount, "y": y(amount)} for amount in range(bottom, top + step, step)],
        "columns": columns,
    }


def daily_spending_plot(month, focus, references, currency):
    """Position cumulative lines on the same calendar, including a zero baseline."""
    days = monthrange(int(month[:4]), int(month[5:]))[1]
    curves = [focus, *references]
    low = min(0, *(min(values) for values in curves))
    high = max(0, *(max(values) for values in curves))
    step = _tick_step(high - low, currency_minor_units(currency))
    bottom = low // step * step
    top = max(0, (high + step - 1) // step * step, bottom + step)

    def x(day):
        return round(100 * day / days, 3)

    def y(amount):
        return round(100 * (top - amount) / (top - bottom), 3)

    lines = []
    for values in curves:
        points = [(0, y(0)), *((x(day), y(amount)) for day, amount in enumerate(values, 1))]
        lines.append({"points": " ".join(f"{a},{b}" for a, b in points), "x": points[-1][0], "y": points[-1][1]})
    return {"lines": lines, "baseline": y(0), "through": min(map(len, curves)),
            "days": range(1, max(map(len, curves)) + 1),
            "labels": [(day, x(day)) for day in (1, 7, 14, 21, days)],
            "ticks": [(amount, y(amount)) for amount in range(bottom, top + step, step)]}


def overview_plot(vectors, currency, *, share=False, trend=False, preview=False):
    """Stack both sides of zero separately. Never interpolate through missing shares."""
    columns = list(zip(*vectors, strict=True))
    high = max(sum(max(0, v or 0) for v in column) for column in columns)
    low = min(sum(min(0, v or 0) for v in column) for column in columns)
    step = 2500 if share else _tick_step(high - low, currency_minor_units(currency))
    top = 10000 if share else max(step, (high + step - 1) // step * step)
    bottom = low // step * step
    count = len(columns)
    if preview:
        width, height = 306, 134
        left, right = 42, width - 21
    else:
        width = max(880 if trend else 456, 150 + (count - 1) * 78)
        height = 170 if trend else 202
        left, right = 118, width - 39

    def y(amount):
        return round(18 + height * (top - amount) / (top - bottom), 2)

    xs = [round(left + (right - left) * (i / (count - 1) if count > 1 else 0.5), 2) for i in range(count)]
    ticks = [{"amount": value, "y": y(value)} for value in range(bottom, top + step, step)]
    bands = []
    for sign in (1, -1):
        bases = [0] * count
        for index, vector in enumerate(vectors):
            if not any(sign * (v or 0) > 0 for v in vector):
                continue
            for start, end in _runs(vector):
                upper, lower, dots = [], [], []
                for i in range(start, end):
                    amount = sign * max(0, sign * vector[i])
                    lower.append((xs[i], y(bases[i])))
                    bases[i] += amount
                    upper.append((xs[i], y(bases[i])))
                    if amount:
                        dots.append(upper[-1])
                if not dots:
                    continue
                if end - start == 1:
                    # One isolated month still needs a visible band.
                    upper, lower = ([(xs[start] + dx, edge[0][1]) for dx in (-13, 13)] for edge in (upper, lower))
                bands.append({"index": index, "outline": _path(upper), "dots": dots,
                              "area": _path(upper + lower[::-1]) + "Z"})
    return {"width": width, "height": height + 58, "ticks": ticks, "zero": y(0), "bands": bands, "xs": xs,
            "points": [{"x": x, "y": y(v), "spent": v} for x, v in zip(xs, vectors[0], strict=True)] if trend else [],
            "trend": _path([(x, y(v)) for x, v in zip(xs, vectors[0], strict=True)]) if trend else ""}


def _runs(values):
    start = 0
    for i, value in enumerate([*values, None]):
        if value is None:
            if i > start:
                yield start, i
            start = i + 1


def _path(points):
    return "M" + " L".join(f"{x},{y}" for x, y in points)
