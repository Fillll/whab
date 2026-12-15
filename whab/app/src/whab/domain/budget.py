"""Pure month projections, envelope carryover and conservative cash allocation.

No imported income is added to balance snapshots. Pre-budget history remains
analytics data; stale cash and unknown credit balances cannot create funding.
"""

from collections import defaultdict

from .accounts import account_summary, is_liability, is_on_budget, normalize_account
from .categories import category_tree, ensure_child_category, public_categories
from .dates import shift_month
from .errors import StoreError
from .money import MAX_SAFE_INTEGER, currency_code, currency_minor_units, minor_units
from .transactions import public_transaction
from .validation import validate_month

ROLLOVER_MODES = frozenset({"category", "balance"})


def posted_expense_amount(transaction: dict, kind: str) -> int:
    """Net expense activity for a transaction already scoped to on-budget accounts."""
    if kind != "expense" or transaction.get("pending") or transaction.get("deleted") or transaction.get("isTransfer"):
        return 0
    amount = transaction["amount"]
    return amount if transaction.get("categoryId") is not None else max(0, amount)


def posted_income_amount(transaction: dict, kind: str, account_type: str) -> int:
    """Income and reversals follow the ledger convention, including unclassified deposits."""
    if (account_type == "credit" or transaction.get("pending") or transaction.get("deleted")
            or transaction.get("isTransfer") or kind in {"opening_balance", "transfer"}):
        return 0
    if kind == "income" or (transaction.get("categoryId") is None and transaction["amount"] < 0):
        return -transaction["amount"]
    return 0


def rollover_mode(state: dict, month: str, currency: str) -> str:
    """A source month's rule controls the boundary into its following month."""
    return state.get("rolloverModes", {}).get(month, {}).get(currency, "category")


def _carryover_start(state: dict, month: str, currency: str) -> str:
    boundaries = [
        shift_month(source, 1)
        for source, rows in state.get("rolloverModes", {}).items()
        if source < month and rows.get(currency) == "balance"
    ]
    return max([state["budgetStartMonth"], *boundaries])


def effective_month_funding(state: dict, month: str, currency: str) -> int:
    """Explicit money set aside for a target month, independent of its plans."""
    return state.get("futureFunding", {}).get(month, {}).get(currency, 0)


def _net_account_funds(
    state: dict, month: str, currency: str, *, opening: bool = False, history: dict | None = None,
) -> int:
    """Reconstruct a boundary from snapshots, never add imported income twice."""
    accounts = [
        account for account in state["accounts"].values()
        if account.get("currency", "USD") == currency and is_on_budget(account)
    ]
    later_by_account = defaultdict(int)
    if history is None:
        for row in state["transactions"].values():
            if (
                not row.get("deleted") and not row["pending"]
                and (row["date"][:7] >= month if opening else row["date"][:7] > month)
            ):
                if (opening and row["date"][:7] == month
                        and state["accounts"][row["accountId"]]["type"] == "credit"
                        and state["categories"].get(row.get("categoryId"), {}).get("kind") == "opening_balance"):
                    # Opening debt was already owed at this month's boundary;
                    # it is not new spending to reverse out of the snapshot.
                    continue
                later_by_account[row["accountId"]] += row["amount"]
    else:
        for source, totals in history["posted"].items():
            if source >= month if opening else source > month:
                for account_id, amount in totals.items():
                    opening_debt = history["openingCredit"].get(source, {}).get(account_id, 0) if opening and source == month else 0
                    later_by_account[account_id] += amount - opening_debt

    def balance_at(account):
        return account["balance"] + (-1 if is_liability(account) else 1) * later_by_account[account["id"]]

    cash = sum(
        balance_at(account) for account in accounts
        if account["type"] == "depository"
        and not account.get("stale") and not account.get("balanceUnknown")
    )
    debt = sum(max(0, balance_at(account)) for account in accounts if account["type"] == "credit")
    return cash - debt


def _cash_capacity(
    state: dict, month: str, currency: str, budget: list[dict], *, history: dict | None = None,
) -> int:
    """Keep category deficits from offsetting cash reserved in other envelopes."""
    safe = _net_account_funds(state, month, currency, history=history) - sum(
        max(0, row["available"]) for row in budget
    ) - effective_month_funding(state, shift_month(month, 1), currency)
    if any(
        account.get("balanceUnknown") and account["type"] == "credit"
        for account in state["accounts"].values()
        if account.get("currency", "USD") == currency and is_on_budget(account)
    ):
        safe = min(0, safe)
    return safe


def _currency_history(state: dict) -> dict:
    """Index one validated currency snapshot without copying historical records.

    Posted account movements include transfers. Envelope activity excludes
    transfers and off-budget accounts; the two totals must remain independent.
    """
    transactions = defaultdict(list)
    posted = defaultdict(lambda: defaultdict(int))
    spending = defaultdict(lambda: defaultdict(int))
    income = defaultdict(int)
    spent = defaultdict(int)
    classified_income = defaultdict(int)
    unclassified_income = defaultdict(int)
    opening_funding = defaultdict(int)
    transfer_funding = defaultdict(int)
    opening_credit = defaultdict(lambda: defaultdict(int))
    on_budget = {key for key, account in state["accounts"].items() if is_on_budget(account)}
    from .transfer_matching import incoming_links, valid_pair
    incoming = incoming_links(state['transactions'])
    # A credit payment can reduce debt to zero, but overpayment is not cash.
    # Reconstruct exact posted balances without altering the saved snapshots.
    paired_accounts = {row['accountId'] for row in state['transactions'].values()
                            if row.get('transferPeerId') in state['transactions']}
    credit_balances = {key: account['balance'] for key, account in state['accounts'].items()
                       if key in on_budget and key in paired_accounts and account['type'] == 'credit'}
    for row in state['transactions'].values():
        if row['accountId'] in credit_balances and not row.get('pending') and not row.get('deleted'):
            credit_balances[row['accountId']] -= row['amount']
    credit_effects = {}
    credit_rows = [row for row in state['transactions'].values()
                   if row['accountId'] in credit_balances and not row.get('pending') and not row.get('deleted')]
    for row in sorted(credit_rows, key=lambda row: (row['date'], row['id'])):
        before = credit_balances[row['accountId']]
        after = before + row['amount']
        credit_balances[row['accountId']] = after
        credit_effects[row['id']] = max(0, before) - max(0, after)
    for row in state["transactions"].values():
        if row.get("deleted"):
            continue
        source = row["date"][:7]
        category = row.get("categoryId")
        kind = state['categories'].get(category, {}).get('kind', 'expense')
        account = state['accounts'][row['accountId']]
        transactions[source].append(row)
        if not row["pending"]:
            posted[source][row["accountId"]] += row["amount"]
            if kind == 'opening_balance' and account['type'] == 'credit':
                opening_credit[source][row['accountId']] += row['amount']
        if row.get("pending") or row["accountId"] not in on_budget:
            continue
        amount = row["amount"]
        if kind == 'opening_balance':
            if account['type'] == 'depository' and not account.get('stale') and not account.get('balanceUnknown'):
                opening_funding[source] -= amount
            continue
        if row.get("isTransfer") or kind == 'transfer':
            if valid_pair(row, state['transactions'], state['accounts'], state['categories'], incoming=incoming):
                if account['type'] == 'credit':
                    transfer_funding[source] += credit_effects[row['id']]
                elif account['type'] == 'depository' and not account.get('stale') and not account.get('balanceUnknown'):
                    transfer_funding[source] -= amount
            continue
        received = posted_income_amount(row, kind, account.get("type"))
        if received:
            income[source] += received
            breakdown = classified_income if kind == "income" else unclassified_income
            breakdown[source] += received
        if kind == "income":
            continue
        spending[source][category] += amount
        spent[source] += posted_expense_amount(row, kind)
    return {"transactions": transactions, "posted": posted, "spending": spending,
            "income": income, "spent": spent, "classifiedIncome": classified_income,
            "unclassifiedIncome": unclassified_income, "openingFunding": opening_funding,
            "transferFunding": transfer_funding,
            "openingCredit": opening_credit}


def spending_breakdown(categories, accounts_by_id, transactions):
    """Rank one currency's expense categories and top five payees, and count purchases.

    Accept the public monthly view with transactions newest first. Stable sorting
    retains the same tie order for both interactive and machine-readable reports.
    """
    category_kinds = {row["id"]: row.get("kind", "expense") for row in categories}
    spending = defaultdict(int)
    payees = defaultdict(int)
    purchases = 0
    for transaction in transactions:
        account = accounts_by_id.get(transaction.get("accountId"))
        if (
            transaction["pending"] or transaction.get("isTransfer")
            or (account is not None and not is_on_budget(account))
        ):
            continue
        if category_kinds.get(transaction.get("categoryId")) in {"income", "transfer", "opening_balance"}:
            continue
        if transaction["amount"] > 0:
            purchases += 1
        if transaction["categoryId"]:
            spending[transaction["categoryId"]] += transaction["amount"]
        if transaction["amount"] > 0 or transaction["categoryId"]:
            payees[transaction["merchant"]] += transaction["amount"]
    spending_rows = [
        {"category": c, "spent": spending[c["id"]]} for c in categories if spending[c["id"]] > 0
    ]
    spending_rows.sort(key=lambda row: row["spent"], reverse=True)
    top_payees = sorted(
        ((name, amount) for name, amount in payees.items() if amount > 0),
        key=lambda row: row[1], reverse=True,
    )[:5]
    return spending_rows, top_payees, purchases


def uncategorized_spending(data):
    """Sum the displayed cleared purchases that have no category to review."""
    accounts = {account["id"]: account for account in data["accounts"]}
    return sum(
        transaction["amount"]
        for transaction in data["transactions"]
        if not transaction["pending"] and not transaction.get("isTransfer")
        and transaction["amount"] > 0 and not transaction["categoryId"]
        and (
            transaction.get("accountId") not in accounts
            or is_on_budget(accounts[transaction["accountId"]])
        )
    )


def _planner_period(period: dict) -> dict:
    """Preserve one month's envelope values without sending the underlying register."""
    return {
        **period,
        "uncategorizedSpending": uncategorized_spending(period),
        "toReview": sum(not row["reviewed"] and not row["pending"] for row in period["transactions"]),
        "transactions": [],
    }


def planner_projection(rows: list[dict], currency: str) -> dict:
    """Share one set of account and category metadata across the visible months."""
    periods = [_planner_period(select_currency(row, currency)) for row in rows]
    fields = ("month", "summary", "budget", "monthlyFundingFlow", "nextMonthFundingEditable",
              "incomingRolloverMode", "rolloverMode", "rolloverModeEditable", "uncategorizedSpending")
    return {**periods[0], "periods": [
        {key: row[key] for key in fields if key in row} for row in periods
    ]}


def register_activity(register: dict, month: str) -> dict:
    """Read only posted activity from a currency-scoped month, without projecting balances."""
    history = _currency_history({
        name: {row["id"]: row for row in register[name]}
        for name in ("accounts", "categories", "transactions")
    })
    totals = {name: history[name].get(month, 0) for name in ("income", "spent")}
    if any(abs(value) > MAX_SAFE_INTEGER for value in totals.values()):
        raise StoreError("Ledger totals exceed the supported range.")
    return totals


def _calculate_currency(state: dict, month: str, currency: str, history: dict) -> dict:
    accounts = [account.copy() for account in state["accounts"].values()]
    from .transfer_matching import incoming_links, valid_pair
    incoming = incoming_links(state['transactions'])

    start = state["budgetStartMonth"]
    carry_start = _carryover_start(state, month, currency)
    prior_spending = defaultdict(int)
    active_spending = history["spending"].get(month, {})
    prior_assignments = defaultdict(int)
    for source, totals in history["spending"].items():
        if carry_start <= source < month:
            for category_id, amount in totals.items():
                prior_spending[category_id] += amount
    for source, rows in state["budget"].items():
        if carry_start <= source < month:
            for category_id, amount in rows.items():
                prior_assignments[category_id] += amount
    previous_month = shift_month(month, -1)
    incoming_mode = rollover_mode(state, previous_month, currency) if previous_month >= start else None
    balance_carryover = 0
    if incoming_mode == "balance":
        pool_start = _carryover_start(state, previous_month, currency)
        balance_carryover = sum(
            amount
            for source, rows in state["budget"].items()
            if pool_start <= source <= previous_month
            for amount in rows.values()
        ) - sum(
            amount for source, totals in history["spending"].items()
            if pool_start <= source <= previous_month
            for category_id, amount in totals.items() if category_id is not None
        )
    budget = []
    for category in state["categories"].values():
        if category.get("kind", "expense") != "expense":
            continue
        category_id = category["id"]
        assigned = state["budget"].get(month, {}).get(category_id, 0) if month >= start else 0
        carryover = prior_assignments[category_id] - prior_spending[category_id]
        spent = active_spending.get(category_id, 0) if month >= start else 0
        budget.append(
            {
                "categoryId": category_id,
                "assigned": assigned,
                "spent": spent,
                "carryover": carryover,
                "available": carryover + assigned - spent,
                "target": category["target"],
            }
        )
    income = history["income"].get(month, 0)
    opening_funding = history["openingFunding"].get(month, 0)
    transfer_funding = history['transferFunding'].get(month, 0)
    next_month_funding = effective_month_funding(state, shift_month(month, 1), currency)
    carried_in_set_aside = effective_month_funding(state, month, currency) if month > start else 0
    carried_in = (
        _net_account_funds(state, month, currency, opening=True, history=history)
        - sum(row["carryover"] for row in budget)
        if month >= start else 0
    )
    carried_in_unassigned = carried_in - carried_in_set_aside - balance_carryover
    ready = income + opening_funding + transfer_funding + carried_in - next_month_funding - sum(row["assigned"] for row in budget)
    safe = _cash_capacity(state, month, currency, budget, history=history)
    if month < start:
        next_month_funding = ready = safe = 0
    summary = {
        "income": income,
        "classifiedIncome": history["classifiedIncome"].get(month, 0),
        "unclassifiedIncome": history["unclassifiedIncome"].get(month, 0),
        "openingFunding": opening_funding,
        "transferFunding": transfer_funding,
        "carriedIn": carried_in,
        "carriedInUnassigned": carried_in_unassigned,
        "carriedInSetAside": carried_in_set_aside,
        "fundingCapacity": min(ready, safe),
        "previousOverspending": sum(max(0, -b["carryover"]) for b in budget),
        "balanceCarryover": balance_carryover,
        "assignedNextMonth": next_month_funding,
        "spent": history["spent"].get(month, 0),
        "assigned": sum(b["assigned"] for b in budget),
        "available": sum(b["available"] for b in budget),
        "readyToAssign": ready,
    }
    if any(abs(value) > MAX_SAFE_INTEGER for value in summary.values()):
        raise StoreError("Ledger totals exceed the supported range.")
    trend = []
    for offset in range(-5, 1):
        m = shift_month(month, offset)
        trend.append({"month": m, "income": history["income"].get(m, 0), "spent": history["spent"].get(m, 0),
                      "openingFunding": history["openingFunding"].get(m, 0), 'transferFunding': history['transferFunding'].get(m, 0)})
    return {
        "month": month,
        "budgetStartMonth": start,
        "rolloverMode": rollover_mode(state, month, currency),
        "incomingRolloverMode": incoming_mode,
        "rolloverModeEditable": True,
        "monthlyFundingFlow": True,
        "accounts": accounts,
        "categories": [category.copy() for category in state["categories"].values()],
        "transactions": sorted(
            [public_transaction({**row, "currency": currency,
                                 **({'transferPairValid': valid_pair(row, state['transactions'], state['accounts'], state['categories'], incoming=incoming)}
                                    if row.get('transferPeerId') else {})}, categories=state["categories"])
             for row in history["transactions"].get(month, ())],
            key=lambda t: (t["date"], t["id"]), reverse=True,
        ),
        "budget": budget,
        "summary": summary,
        "accountSummary": account_summary(accounts),
        "trend": trend,
    }


def ensure_assignment_allowed(
    state: dict, category_id: str, month: str, assigned: int, as_of_month: str
) -> None:
    category = ensure_child_category(state["categories"], category_id)
    if category.get("kind", "expense") != "expense":
        raise StoreError("Income, Transfer and Opening Balance categories cannot receive monthly assignments.")
    currency = category.get("currency", "USD")
    if month < state["budgetStartMonth"]:
        raise StoreError(
            "This month is before the budget start month. Historical data remains available in analytics."
        )
    previous = state["budget"].get(month, {}).get(category_id, 0)
    increase = assigned - previous
    projection = select_currency(calculate_workspace(state, month), currency)
    available = projection["summary"]["readyToAssign"]
    unknown_credit = any(
        account.get("balanceUnknown") and account["type"] == "credit"
        for account in projection["accounts"] if is_on_budget(account)
    )
    if increase > 0 and unknown_credit:
        raise StoreError("Assignment exceeds available money. Review unknown credit account balances.")
    if increase > 0 and increase > available:
        raise StoreError("Assignment exceeds available money.")
    if assigned > previous:
        candidate = {
            **state,
            "budget": {
                **state["budget"],
                month: {**state["budget"].get(month, {}), category_id: assigned},
            },
        }
        ensure_funding_capacity_preserved(state, candidate, month, as_of_month, currency)


def funding_capacity(state: dict, month: str, currency: str) -> int:
    """Protect real cash independently of the monthly allocation identity."""
    return calculate_workspace(state, month)["summariesByCurrency"].get(
        currency, {},
    ).get("fundingCapacity", 0)


def _affected_months(state: dict, candidate: dict, source_month: str, as_of_month: str) -> list[str]:
    """Include every sparse ledger boundary that an edited plan can affect."""
    months = {source_month, as_of_month}
    if source_month < "2200-12":
        months.add(shift_month(source_month, 1))
    for ledger in (state, candidate):
        months.update(ledger["budget"])
        months.update(row["date"][:7] for row in ledger["transactions"].values())
        for source in ledger.get("rolloverModes", {}):
            months.update((source, shift_month(source, 1)))
        for target in ledger.get("futureFunding", {}):
            months.update((shift_month(target, -1), target))
    affected_start = min(source_month, as_of_month)
    return sorted(month for month in months if affected_start <= month <= "2200-12")


def ensure_projection_totals_supported(
    state: dict, candidate: dict, source_month: str, as_of_month: str,
) -> None:
    """Validate aggregate ranges without treating a negative balance as invalid."""
    for month in _affected_months(state, candidate, source_month, as_of_month):
        calculate_workspace(candidate, month)


def ensure_funding_capacity_preserved(
    state: dict, candidate: dict, source_month: str, as_of_month: str, currency: str,
) -> None:
    """New assignments must not create or worsen an affected funding deficit.

    Cash, assignments and category carryover change only at ledger months or
    saved boundaries. Checking those sparse points also protects intervening
    historical months that a later pooling boundary would otherwise hide.
    """
    for month in _affected_months(state, candidate, source_month, as_of_month):
        before = select_currency(calculate_workspace(state, month), currency)
        after = select_currency(calculate_workspace(candidate, month), currency)
        context = "the current month" if month == as_of_month else month
        before_cash = _cash_capacity(state, month, currency, before["budget"])
        after_cash = _cash_capacity(candidate, month, currency, after["budget"])
        if after_cash < min(before_cash, 0):
            detail = (
                " Review overspending, uncategorized spending, transfers, or account reserves."
                if after_cash < after["summary"]["readyToAssign"] else ""
            )
            raise StoreError(f"Change exceeds available money in {context}.{detail}")
        if after["summary"]["readyToAssign"] < min(before["summary"]["readyToAssign"], 0):
            raise StoreError(f"Change exceeds available money in {context}.")


def _known_child_category(categories: dict, category_id: str) -> dict:
    """Resolve a reference after every category record has already been validated."""
    if type(category_id) is not str or category_id not in categories:
        raise StoreError("Category not found. Only child categories can be assigned.")
    return categories[category_id]


def calculate_workspace(state: dict, month: str, *, as_of_month: str | None = None) -> dict:
    """Project each month's own income, incoming money and explicit allocations.

    The adapter's as-of month remains a validated compatibility argument. Monthly
    pools follow dated ledger boundaries, independently of the viewing date.
    """
    validate_month(month)
    as_of_month = month if as_of_month is None else as_of_month
    validate_month(as_of_month)
    return _project_workspace(_prepare_workspace(state), month)


def calculate_workspace_periods(
    state: dict, month: str, count: int, *, as_of_month: str | None = None,
) -> list[dict]:
    """Project consecutive months from one request-local validated ledger index.

    Validate the entire request before preparing history or returning a period.
    Each result owns its public records; no index survives this calculation.
    """
    validate_month(month)
    if type(count) is not int or not 1 <= count <= 12:
        raise StoreError("Period count must be an integer between 1 and 12.")
    months = [shift_month(month, offset) for offset in range(count)]
    for target in months:
        validate_month(target)
    validate_month(month if as_of_month is None else as_of_month)
    prepared = _prepare_workspace(state)
    return [_project_workspace(prepared, target) for target in months]


def _prepare_workspace(state: dict) -> dict:
    """Validate references once and retain only request-local currency indexes."""
    accounts = {
        key: normalize_account({**row, "currency": currency_code(row.get("currency", "USD"))})
        for key, row in state["accounts"].items()
    }
    categories = {row["id"]: row for row in public_categories(state["categories"])}
    funding = state.get("futureFunding", {})
    if type(funding) is not dict:
        raise StoreError("Invalid next-month funding records.")
    for target, rows in funding.items():
        validate_month(target)
        if not state["budgetStartMonth"] < target <= "2200-12":
            raise StoreError("Next-month funding must target a supported month after the budget start.")
        if type(rows) is not dict:
            raise StoreError("Invalid next-month funding records.")
        for currency, assigned in rows.items():
            minor_units(assigned, currency)
            if assigned < 0:
                raise StoreError("Next-month funding cannot be negative.")
    modes = state.get("rolloverModes", {})
    if type(modes) is not dict:
        raise StoreError("Invalid rollover mode records.")
    for source, rows in modes.items():
        validate_month(source)
        if not state["budgetStartMonth"] <= source < "2200-12":
            raise StoreError("Rollover requires a supported source month from the budget start.")
        if type(rows) is not dict:
            raise StoreError("Invalid rollover mode records.")
        for currency, mode in rows.items():
            currency_code(currency)
            if type(mode) is not str or mode not in ROLLOVER_MODES:
                raise StoreError("Rollover mode must be category or balance.")
    currencies = sorted(
        {
            "USD",
            *(a["currency"] for a in accounts.values()),
            *(c["currency"] for c in categories.values()),
            *(currency for rows in funding.values() for currency in rows),
            *(currency for rows in modes.values() for currency in rows),
        }
    )
    for rows in state["budget"].values():
        for category_id in rows:
            if _known_child_category(categories, category_id).get("kind", "expense") != "expense":
                raise StoreError("Income, Transfer and Opening Balance categories cannot receive monthly assignments.")
    transactions = defaultdict(dict)
    for key, row in state["transactions"].items():
        account = accounts.get(row["accountId"])
        if account is None:
            raise StoreError("Transaction account not found.")
        category_id = row.get("categoryId")
        if category_id is not None:
            category = _known_child_category(categories, category_id)
            if category["currency"] != account["currency"]:
                raise StoreError("Category currency must match the account currency.")
        transactions[account["currency"]][key] = row
    scoped = {}
    histories = {}
    for currency in currencies:
        children = {key: c for key, c in categories.items() if c["currency"] == currency}
        scoped[currency] = {
            **state,
            "accounts": {key: a for key, a in accounts.items() if a["currency"] == currency},
            "categories": children,
            "transactions": transactions[currency],
            "budget": {
                m: {key: amount for key, amount in rows.items() if key in children}
                for m, rows in state["budget"].items()
            },
        }
        histories[currency] = _currency_history(scoped[currency])
    return {"categoryGroups": state.get("categoryGroups", []), "accounts": accounts, "categories": categories, "currencies": currencies,
            "scoped": scoped, "histories": histories}


def _project_workspace(prepared: dict, month: str) -> dict:
    accounts, categories, currencies = (
        prepared["accounts"], prepared["categories"], prepared["currencies"],
    )
    projections = {
        currency: _calculate_currency(prepared["scoped"][currency], month, currency, prepared["histories"][currency])
        for currency in currencies
    }
    default = projections["USD"]
    return {
        **default,
        "currency": "USD",
        "currencyMinorUnits": 2,
        "nextMonthFundingEditable": True,
        "currencies": list(currencies),
        "accounts": [account.copy() for account in accounts.values()],
        "categories": [category.copy() for category in categories.values()],
        "categoryGroups": category_tree(categories, prepared["categoryGroups"]),
        "transactions": sorted(
            [t for p in projections.values() for t in p["transactions"]],
            key=lambda t: (t["date"], t["id"]),
            reverse=True,
        ),
        "budget": [
            {**b, "currency": currency} for currency, p in projections.items() for b in p["budget"]
        ],
        "summariesByCurrency": {c: p["summary"] for c, p in projections.items()},
        "rolloverModesByCurrency": {c: p["rolloverMode"] for c, p in projections.items()},
        "incomingRolloverModesByCurrency": {
            c: p["incomingRolloverMode"] for c, p in projections.items()
        },
        "accountSummariesByCurrency": {c: p["accountSummary"] for c, p in projections.items()},
        "trendsByCurrency": {c: p["trend"] for c, p in projections.items()},
    }


def select_currency(data: dict, currency: str = "USD") -> dict:
    """A homogeneous public view for interfaces and immutable plugin snapshots."""
    currency = currency_code(currency)
    categories = [c for c in data["categories"] if c.get("currency", "USD") == currency]
    accounts = [a for a in data["accounts"] if a.get("currency", "USD") == currency]
    account_ids = {a["id"] for a in accounts}
    category_ids = {c["id"] for c in categories}
    empty_summary = dict.fromkeys((
        "income", "classifiedIncome", "unclassifiedIncome", "openingFunding", "transferFunding", "carriedIn", "carriedInUnassigned", "carriedInSetAside", "fundingCapacity",
        "previousOverspending", "balanceCarryover", "assignedNextMonth", "spent", "assigned",
        "available", "readyToAssign",
    ), 0)
    return {
        **data,
        "currency": currency,
        "currencyMinorUnits": currency_minor_units(currency),
        "rolloverMode": data.get("rolloverModesByCurrency", {}).get(currency, "category"),
        "incomingRolloverMode": data.get("incomingRolloverModesByCurrency", {}).get(currency),
        "currencies": sorted({*data.get("currencies", ["USD"]), currency}),
        "accounts": accounts,
        "accountSummary": data.get("accountSummariesByCurrency", {}).get(
            currency, account_summary(accounts)
        ),
        "categories": categories,
        "categoryGroups": category_tree(categories, [{"id": row["id"], "name": row["name"]} for row in data.get("categoryGroups", []) if not row["children"]]),
        "transactions": [t for t in data["transactions"] if t["accountId"] in account_ids],
        "budget": [b for b in data["budget"] if b["categoryId"] in category_ids],
        "summary": data.get("summariesByCurrency", {"USD": data["summary"]}).get(
            currency, empty_summary
        ),
        "trend": data.get("trendsByCurrency", {"USD": data["trend"]}).get(
            currency, [{"month": row["month"], "income": 0, "spent": 0, "openingFunding": 0, 'transferFunding': 0} for row in data["trend"]]
        ),
    }
