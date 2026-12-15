"""Sankey geometry and the unabridged, text-based breakdown use the same amounts."""

from dataclasses import asdict

import pytest
from whab_plugin_web.cash_flow import cash_plot

from whab.plugins import CashFlowLine

GROUPS = [{"id": "food", "name": "Food", "rows": [
    {"category": {"id": "bread", "name": "Bakery"}}, {"category": {"id": "fruit", "name": "Fruit"}},
]}]


def test_pool_conserves_width_and_does_not_link_a_source_to_a_purchase():
    lines = [
        CashFlowLine("income", "Oak", 800), CashFlowLine("income", "Fir", 200),
        CashFlowLine("expense", "bread", 240), CashFlowLine("expense", "fruit", 160),
        CashFlowLine("expense", None, 80), CashFlowLine("excluded", None, 120),
        CashFlowLine("surplus", None, 400),
    ]
    plot = cash_plot(lines, GROUPS)
    assert (plot["income"], plot["spending"], plot["excluded"], plot["balance"]) == (1000, 480, 120, 400)
    assert plot["uses"][0]["amount"] == 400
    assert [row["label"] for row in plot["uses"][0]["children"]] == ["Bakery", "Fruit"]
    assert plot["uses"][1]["label"] == "Uncategorized"
    assert not plot["uses"][1]["children"] and plot["pool"] == "Total income"
    diagram = plot["diagram"]
    assert diagram["labels"] and not diagram["condensed"]
    nodes = diagram["nodes"]
    pool, oak, fir = nodes[:3]
    assert oak["size"] == 4 * fir["size"]
    assert sum(x["size"] for x in nodes if x["side"] == "group") == pytest.approx(pool["size"])
    assert all(row["size"] / row["amount"] == pytest.approx(pool["size"] / 1000) for row in nodes)
    assert len(diagram["ribbons"]) == len(nodes) - 1
    for row in nodes:
        assert 0 <= row["y"] < row["y"] + row["size"] <= diagram["height"]
    assert not cash_plot([asdict(row) for row in lines], GROUPS, True)["diagram"]["labels"]


def test_incoming_credits_and_corrections_can_exceed_the_periods_income():
    plot = cash_plot([
        CashFlowLine("income", "", 10), CashFlowLine("reversal", "Linen", 80),
        CashFlowLine("refund", "fruit", 30), CashFlowLine("excluded_refund", None, 15),
        CashFlowLine("shortfall", None, 25),
    ], GROUPS)
    assert [r["label"] for r in plot["sources"]] == [
        "Refund · Food / Fruit", "Shortfall", "Excluded net credits", "Unspecified payer",
    ]
    assert plot["uses"][0]["label"] == "Income returned · Linen"
    assert (plot["income"], plot["spending"], plot["excluded"], plot["balance"]) == (-70, -30, -15, -25)
    assert plot["pool"] == "Total needed" and not plot["diagram"]["branches"]
    assert plot["diagram"]["nodes"][-1]["x"] == 738
    assert not cash_plot([], [])["diagram"]


def test_dense_previews_are_bounded_and_the_text_key_keeps_every_source():
    lines = [CashFlowLine("income", str(i), 1) for i in range(40)] + [CashFlowLine("surplus", None, 40)]
    for mini in (True, False):
        plot = cash_plot(lines, [], mini)
        assert plot["diagram"]["condensed"]
        assert len(plot["sources"]) == 40
        assert sum(n["amount"] for n in plot["diagram"]["nodes"] if n["side"] == "source") == 40
