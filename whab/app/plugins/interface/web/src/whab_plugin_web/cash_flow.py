"""Sankey layout for validated, balanced report lines. No source-to-category links."""

from collections import defaultdict
from dataclasses import asdict, is_dataclass

from .spending_chart import category_colors

_NEUTRAL = "#7b818b"
_INCOME = "#188772"
_POOL = "#477497"
_SPECIAL = {
    "surplus": ("Surplus", "#389861"),
    "shortfall": ("Shortfall", "#cd5b44"),
    "excluded": ("Excluded spending", _NEUTRAL),
    "excluded_refund": ("Excluded net credits", _NEUTRAL),
}
_INCOMING = {"income", "refund", "excluded_refund", "shortfall"}


def _node(label, amount, color):
    return {"label": label, "amount": amount, "color": color, "children": []}


def _order(row):
    return -row["amount"], row["label"].casefold(), row["label"]


def _limit(rows, limit, name):
    if len(rows) <= limit:
        return rows
    return rows[:limit] + [_node(name, sum(row["amount"] for row in rows[limit:]), _NEUTRAL)]


def _diagram(sources, uses, total, mini):
    """Use one scale for every edge. Gaps separate nodes but never enlarge small amounts."""
    original_count = len(sources) + len(uses) + sum(len(group["children"]) for group in uses)
    sources = _limit(sources, 6 if mini else 30, "Other inflows")
    uses = _limit(uses, 10 if mini else 40, "Other outflows")
    children = [_limit(group["children"], 5 if mini else 40, "Other categories") for group in uses]
    branches = any(children)
    pool_x, group_x = (246, 492) if branches else (369, 738)
    count = max(len(sources), sum(max(1, len(rows)) for rows in children))
    gap = min(16 if mini else 33, 410 / count)
    scale = (260 if mini else 194) / total
    height = total * scale + (count - 1) * gap + 38
    nodes, ribbons = [], []

    def node(row, x, y, side):
        size = row["amount"] * scale
        nodes.append({**row, "x": x, "y": y, "size": size, "side": side})
        return size

    def connect(x, y, end, target, size, color):
        mid = (x + end) / 2
        path = (f"M{x + 12},{y} C{mid},{y} {mid},{target} {end},{target} v{size} "
                f"C{mid},{target + size} {mid},{y + size} {x + 12},{y + size} Z")
        ribbons.append({"path": path, "color": color})

    top = (height - total * scale) / 2
    node(_node("Total", total, _POOL), pool_x, top, "pool")
    y = top - (len(sources) - 1) * gap / 2
    offset = top
    for row in sources:
        size = node(row, 0, y, "source")
        connect(0, y, pool_x, offset, size, row["color"])
        y += size + gap
        offset += size

    offset = top
    y = top - (len(uses) - 1) * gap / 2
    child_y = top - (sum(max(1, len(rows)) for rows in children) - 1) * gap / 2
    for group, rows in zip(uses, children):
        size = node(group, group_x, y, "group")
        connect(pool_x, offset, group_x, y, size, group["color"])
        offset += size
        cursor = y
        for child in rows:
            width = node(child, 738, child_y, "category")
            connect(group_x, cursor, 738, child_y, width, group["color"])
            cursor += width
            child_y += width + gap
        if not rows:
            child_y += size + gap
        y += size + gap
    return {"nodes": nodes, "ribbons": ribbons, "height": height, "branches": branches, "labels": not mini and gap >= 30,
            "condensed": original_count > len(sources) + len(uses) + sum(map(len, children))}


def cash_plot(lines, groups, mini=False):
    """Keep corrections and balancing flows visible, with exact signed totals in the key."""
    colors = category_colors(groups)
    categories = {row["category"]["id"]: (group["id"], group["name"], row["category"]["name"])
                  for group in groups for row in group["rows"]}
    categories[None] = (None, "Uncategorized", "Uncategorized")
    sources, uses, grouped = [], [], {}
    totals = defaultdict(int)
    for raw in lines:
        line = asdict(raw) if is_dataclass(raw) else raw
        kind, key, amount = line["kind"], line["key"], line["amount_cents"]
        totals[kind] += amount
        if kind == "expense":
            parent, group, label = categories[key]
            color = colors.get(parent, _NEUTRAL)
            bucket = grouped.setdefault(parent, _node(group, 0, color))
            bucket["amount"] += amount
            if key is not None:
                bucket["children"].append(_node(label, amount, color))
            continue
        if kind == "income":
            label, color = key or "Unspecified payer", _INCOME
        elif kind == "refund":
            _, group, child = categories[key]
            label, color = f"Refund · {group} / {child}", "#3189ae"
        elif kind == "reversal":
            label, color = "Income returned · " + (key or "Unspecified payer"), "#bb7131"
        else:
            label, color = _SPECIAL[kind]
        (sources if kind in _INCOMING else uses).append(_node(label, amount, color))

    for group in grouped.values():
        group["children"].sort(key=_order)
    sources.sort(key=_order)
    uses = sorted(grouped.values(), key=_order) + uses
    total = sum(row["amount"] for row in sources)
    diagram = _diagram(sources, uses, total, mini) if total else None
    pool = "Total needed" if totals["shortfall"] else "Pooled inflow"
    if total == totals["income"] - totals["reversal"]:
        pool = "Total income"
    return {"sources": sources, "uses": uses, "total": total, "diagram": diagram, "pool": pool,
            "shortfall": totals["shortfall"], "surplus": totals["surplus"],
            "income": totals["income"] - totals["reversal"], "spending": totals["expense"] - totals["refund"],
            "excluded": totals["excluded"] - totals["excluded_refund"],
            "balance": totals["surplus"] - totals["shortfall"]}
