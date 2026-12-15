"""Versioned aggregate-only inputs, worker transport and balanced chart validation."""

from dataclasses import replace

import pytest

from whab.plugins import (
    AccountSnapshot,
    BudgetSnapshot,
    Capability,
    CashFlowChart,
    CashFlowLine,
    CategorySnapshot,
    Insight,
    Plugin,
    PluginContract,
    PluginRegistry,
    TransactionSnapshot,
)
from whab.plugins.insight_wire import insight_data, read_insight
from whab.plugins.report_worker import ReportWorker, _snapshot, _snapshot_data
from whab.plugins.ui_render import public_value
from whab.plugins.wire import WireError


def sample():
    return BudgetSnapshot("demo", "2024-02", (AccountSnapshot("a", "Card", "credit", "", 0),),
                          (CategorySnapshot("food", "Food", "Home", 0, 0, 0),),
                          (TransactionSnapshot("t", "2024-02-03", "Private purchase", 800, "a", "food"),),
                          "EUR", cash_activity=(CashFlowLine("income", "Workshop", 1200),
                                               CashFlowLine("expense", "food", 800),
                                               CashFlowLine("expense", "food", -100)))


def test_worker_roundtrip_and_versioned_projection():
    snapshot = sample()
    assert "cash_activity" not in _snapshot_data(snapshot)
    raw = _snapshot_data(snapshot, include_cash=True)
    assert raw["transactions"] == [] and "Private purchase" not in str(raw)
    assert _snapshot(raw) == replace(snapshot, transactions=())
    worker = ReportWorker("cash-flow")
    try:
        insight, = worker.insights(snapshot)
        assert insight.cash_flow.lines[-1] == CashFlowLine("surplus", None, 500)
        data = insight_data(insight)
        assert public_value(insight)["cash_flow"] == data["cash_flow"]
        assert read_insight(data, include_cash=True) == insight
        with pytest.raises(WireError):
            read_insight(data, include_calendar=True)
        for invalid in (None, {"currency": "EUR", "lines": [{}]}, {**data["cash_flow"], "other": True}):
            with pytest.raises(WireError):
                read_insight({**data, "cash_flow": invalid}, include_cash=True)
        with pytest.raises(WireError):
            _snapshot({**raw, "cash_activity": [{"extra": 1}]})
        with pytest.raises(WireError):
            _snapshot({**_snapshot_data(snapshot), "cash_activity": raw["cash_activity"]})
    finally:
        worker.close()


def test_plugin_results_cannot_invent_activity_or_cross_currencies():
    snapshot = sample()
    seen = []

    def run(version, *lines, currency="EUR"):
        def report(data):
            seen.append(data)
            return (Insight("Flow", "", cash_flow=CashFlowChart(currency, lines)),)

        contract = PluginContract(provides=(Capability("reporting.insights", version),), lifecycle="live")
        plugin = Plugin("practice", "Practice", insights=report, contract=contract)
        return PluginRegistry((plugin,)).insights(snapshot)[0]

    income = CashFlowLine("income", "Workshop", 1200)
    expense = CashFlowLine("expense", "food", 700)
    surplus = CashFlowLine("surplus", None, 500)
    assert not run(6, income, expense, surplus).error
    assert seen[-1].cash_activity == snapshot.cash_activity and not seen[-1].transactions
    assert run(5, income, expense, surplus).error
    assert not seen[-1].cash_activity and seen[-1].transactions
    assert run(6, income, expense, surplus, currency="USD").error
    assert run(6, income, replace(expense, key="other"), surplus).error
    assert run(6, replace(income, key="other"), expense, surplus).error
    assert run(6, income, replace(surplus, amount_cents=1200)).error
    assert run(6, income, expense, replace(surplus, amount_cents=505), CashFlowLine("shortfall", None, 5)).error
    assert run(6, income, expense).error
    assert run(6, income, expense, surplus, surplus).error
    for invalid in (("income", 123, 1), ("refund", None, True), ("gift", None, 100),
                    ("shortfall", "account", 1), ("expense", None, 2**53)):
        with pytest.raises(ValueError):
            CashFlowLine(*invalid)
    for invalid in ([], (surplus,), (replace(expense, key="other"),)):
        with pytest.raises(ValueError):
            replace(snapshot, cash_activity=invalid)
