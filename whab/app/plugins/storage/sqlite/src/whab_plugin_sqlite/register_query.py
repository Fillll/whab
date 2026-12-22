"""Bound parameters for saved-value filters and allowlisted register ordering."""

import json
from contextlib import contextmanager

from whab.plugins import StoreError


def column_conditions(columns, categories, currency, arguments):
    if columns["none"]:
        return ["0"]
    terms = []

    def member(expression, values):
        arguments.extend(values)
        return expression + " (" + ",".join("?" for _ in values) + ")"

    if columns["categories"] or columns["groups"] or columns["uncategorized"]:
        selected = set(columns["categories"])
        groups = set(columns["groups"])
        selected.update(row["id"] for row in categories if row["currency"] == currency and row["parentId"] in groups)
        # A group can contain more children than the SQL variable limit.
        # An absent group must still restrict the selection.
        arguments.append(json.dumps(sorted(selected), separators=(",", ":")))
        category = "t.category_id IN (SELECT value FROM json_each(?))"
        if columns["uncategorized"]:
            category += " OR t.category_id IS NULL"
        terms.append("(" + category + ")")
    if columns["payees"]:
        terms.append(member("t.merchant IN", columns["payees"]))
    if columns["exceptPayees"]:
        terms.append(member("t.merchant NOT IN", columns["exceptPayees"]))
    if columns["minimum"] is not None:
        terms.append("t.amount<=?")
        arguments.append(-columns["minimum"])
    if columns["maximum"] is not None:
        terms.append("t.amount>=?")
        arguments.append(-columns["maximum"])
    if columns["memo"]:
        terms.append("instr(whab_casefold(t.note),?)>0")
        arguments.append(columns["memo"])
    return terms


# No part of a user-supplied name or direction becomes SQL.
_KEYS = {
    "date": "t.date", "reviewed": "t.reviewed", "amount": "t.amount",
    "merchant": "whab_casefold(t.merchant)", "note": "whab_casefold(t.note)",
    "account": "whab_casefold(a.name)", "currency": "a.currency",
    "category": "whab_casefold(coalesce(c.group_name || ' > ' || c.name, 'uncategorized'))",
    "tags": "whab_tag_rank(t.id)",
}


@contextmanager
def order_by(db, ordering, tag_ranks):
    fields = set()
    keys = []
    for field, direction in ordering:
        if field not in _KEYS or field in fields or direction not in ("asc", "desc"):
            raise StoreError("Invalid register ordering.")
        fields.add(field)
        if field == "currency":
            continue  # The entire selection is already in one currency.
        # Stored outflows are positive. The register displays them as negative.
        ascending = (direction == "asc") != (field == "amount")
        keys.append(_KEYS[field] + (" ASC" if ascending else " DESC") + (" NULLS LAST" if field == "tags" else ""))
    if "date" not in fields:
        keys.append("t.date DESC")
    keys.append("t.id DESC")
    join = ""
    if "category" in fields:
        join = (" LEFT JOIN categories c ON c.workspace=t.workspace AND c.id=t.category_id"
                " AND c.currency=a.currency")
    if "tags" in fields:
        db.create_function("whab_tag_rank", 1, tag_ranks.get, deterministic=True)
    try:
        yield join, " ORDER BY " + ",".join(keys)
    finally:
        if "tags" in fields:
            db.create_function("whab_tag_rank", 1, None)
