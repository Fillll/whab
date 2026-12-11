"""The calendar is a versioned, snapshot-scoped report-worker result."""

from dataclasses import replace

import pytest

from whab.plugins import (
    AccountSnapshot,
    BudgetSnapshot,
    CalendarDay,
    Capability,
    Insight,
    Plugin,
    PluginContract,
    PluginRegistry,
    TransactionCalendar,
    TransactionSnapshot,
)
from whab.plugins.insight_wire import insight_data, read_insight
from whab.plugins.report_worker import ReportWorker
from whab.plugins.wire import WireError


def test_calendar_worker_round_trip_and_scope():
    account = AccountSnapshot("wallet", "Wallet", "depository", "checking", 0)
    transaction = TransactionSnapshot("a", "2024-02-29", "Market", 450, account.id, None)
    snapshot = BudgetSnapshot("personal", "2024-02", (account,), (), (transaction,), "EUR")
    worker = ReportWorker("transaction-calendar")
    try:
        insight, = worker.insights(snapshot)
        assert insight.calendar.days[-1] == CalendarDay(0, 450, ("a",))
        assert read_insight(insight_data(insight), include_calendar=True) == insight
        with pytest.raises(WireError):
            read_insight(insight_data(insight), include_daily=True)
    finally:
        worker.close()

    def run(version, calendar):
        contract = PluginContract(provides=(Capability("reporting.insights", version),), lifecycle="live")
        plugin = Plugin("fictional", "Fictional", insights=lambda _: (Insight("Calendar", "", calendar=calendar),), contract=contract)
        return PluginRegistry((plugin,)).insights(snapshot)[0]

    calendar = insight.calendar
    assert not run(5, calendar).error
    assert run(4, calendar).error
    assert run(5, replace(calendar, currency="USD")).error
    assert run(5, replace(calendar, days=calendar.days[::-1])).error
    with pytest.raises(ValueError):
        TransactionCalendar("EUR", "2024-02", calendar.days[:28])
    with pytest.raises(ValueError):
        replace(calendar, days=(calendar.days[-1], *calendar.days[1:]))
