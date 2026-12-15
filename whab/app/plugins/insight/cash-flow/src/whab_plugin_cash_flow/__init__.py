"""Balance aggregated cash activity without assigning particular sources to purchases."""

from collections import defaultdict

from whab.plugins import (
    BudgetSnapshot,
    Capability,
    CashFlowChart,
    CashFlowLine,
    Insight,
    Plugin,
    PluginContract,
)

_CREDITS = {"expense": "refund", "income": "reversal", "excluded": "excluded_refund"}


def insights(snapshot: BudgetSnapshot) -> tuple[Insight, ...]:
    totals = defaultdict(int)
    for row in snapshot.cash_activity:
        totals[row.kind, row.key] += row.amount_cents
    lines = []
    balance = 0
    for (kind, key), amount in totals.items():
        if amount:
            balance += amount if kind == "income" else -amount
            lines.append(CashFlowLine(_CREDITS[kind] if amount < 0 else kind, key, abs(amount)))
    lines.sort(key=lambda row: (-row.amount_cents, row.kind, row.key or ""))
    if balance:
        lines.append(CashFlowLine("surplus" if balance > 0 else "shortfall", None, abs(balance)))
    return (Insight("Cash flow", "", cash_flow=CashFlowChart(snapshot.currency, tuple(lines))),)


plugin = Plugin(
    id="cash-flow", display_name="Cash flow", insights=insights,
    contract=PluginContract(provides=(Capability("reporting.insights", 6, "additive"),), lifecycle="live"),
)
