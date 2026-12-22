"""A single scoped register scan for monthly category totals."""

from collections import defaultdict

from whab.domain.budget import posted_expense_amount
from whab.domain.errors import StoreError
from whab.domain.money import MAX_SAFE_INTEGER
from whab.domain.validation import validate_date

from .register import _count_scope, _scope


def category_spending_totals(store, workspace, start_date, end_date, currency, account_ids, tag_selection, limit):
    if type(limit) is not int or not 0 <= limit <= 30_000:
        raise StoreError("Invalid spending read limit.")
    tagged = set(tag_selection["ids"]) if tag_selection is not None else None
    with store._snapshot():
        store._require_workspace(workspace)
        terms, args = _scope(workspace, start_date, end_date, currency, account_ids)
        scope, args = _count_scope(terms, args, account_ids)
        # Probe the boundary before reading amounts or filtering by tags.
        if store.db.execute("SELECT 1" + scope + " LIMIT 1 OFFSET ?", [*args, limit]).fetchone():
            return {"total": limit + 1}
        accounts = [row[0] for row in store.db.execute(
            "SELECT id FROM accounts WHERE workspace=? AND currency=?", (workspace, currency),
        )]
        categories = [
            {"id": row["id"], "parentId": row["parentId"], "kind": row.get("kind", "expense")}
            for row in store.categories(workspace) if row["currency"] == currency
        ]
        kinds = {row["id"]: row["kind"] for row in categories}
        # Preserve the public register's first contributing row order.
        rows = store.db.execute(
            "SELECT t.id,t.date,t.category_id,t.amount,t.pending,t.is_transfer" + scope
            + " ORDER BY t.date DESC,t.id DESC LIMIT ?", [*args, limit],
        )
        total = 0
        previous_date = None
        amounts = defaultdict(int)
        for identifier, date, category, amount, pending, transfer in rows:
            total += 1
            if date != previous_date:
                validate_date(date)
                previous_date = date
            if tagged is not None and (identifier in tagged) == tag_selection["exclude"]:
                continue
            # Leave exceptional older records to the complete register reader.
            if category is not None and category not in kinds:
                return None
            value = posted_expense_amount(
                {"categoryId": category, "amount": amount, "pending": pending, "isTransfer": transfer},
                kinds.get(category, "expense"),
            )
            if value:
                amounts[date[:7], category] += value
        # A total outside the worker's integer range may still be excluded
        # by a host category filter. Never round it or widen the wire format.
        if any(abs(value) > MAX_SAFE_INTEGER for value in amounts.values()):
            return None
        return {
            "workspace": workspace, "currency": currency, "accountIds": accounts, "categories": categories,
            "total": total, "amounts": [[month, key, value] for (month, key), value in amounts.items() if value],
        }
