"""Check the optional storage projection before applying report filters."""

from whab.domain.errors import StoreError
from whab.domain.money import MAX_SAFE_INTEGER
from whab.services.transaction_tags import Selection


def read_spending_totals(store, workspace, bounds, currency, account_ids, tags, months, limit):
    read = getattr(store, "category_spending_totals", None)
    if not callable(read):
        return None
    # An unbounded tag history or a custom predicate stays on the host.
    if tags is not None and (not isinstance(tags, Selection) or len(tags.ids) > limit):
        return None
    data = read(workspace, bounds["start_date"], bounds["end_date"], currency, account_ids,
                tags.wire() if tags is not None else None, limit)
    if data is not None:
        _validate(data, workspace, currency, months, limit)
    return data


def _validate(data, workspace, currency, months, limit):
    """Accept one exact integer per nonempty month and expense category."""
    try:
        total = data["total"]
        if type(total) is not int or not 0 <= total <= limit + 1:
            raise ValueError
        if total > limit:
            if set(data) != {"total"}:
                raise ValueError
            return
        if data["workspace"] != workspace or data["currency"] != currency:
            raise ValueError
        accounts, categories, amounts = data["accountIds"], data["categories"], data["amounts"]
        if (type(accounts) is not list or any(type(key) is not str or not key for key in accounts)
                or len(set(accounts)) != len(accounts) or total and not accounts
                or type(categories) is not list or type(amounts) is not list or len(amounts) > total):
            raise ValueError
        kinds = {}
        for row in categories:
            key = row["id"]
            if (type(key) is not str or not key or key in kinds
                    or type(row["parentId"]) is not str or not row["parentId"] or type(row["kind"]) is not str):
                raise ValueError
            kinds[key] = row["kind"]
        seen = set()
        for month, category, amount in amounts:
            if (month not in months or (month, category) in seen
                    or type(amount) is not int or not 0 < abs(amount) <= MAX_SAFE_INTEGER
                    or (category is None and amount < 0)
                    or (category is not None and kinds.get(category) != "expense")):
                raise ValueError
            seen.add((month, category))
    except (KeyError, TypeError, ValueError):
        raise StoreError("Storage returned invalid category spending totals.") from None
