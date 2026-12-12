"""Consecutive month projections from one coherent SQLite ledger snapshot."""

from copy import deepcopy

from whab.domain.budget import calculate_workspace_periods
from whab.domain.dates import current_month
from whab.domain.validation import validate_month
from whab.plugins.storage_model import planner_projection

from .projection_reads import snapshot


def workspace_periods(store, workspace: str, month: str, count: int) -> list[dict]:
    state = snapshot(store, workspace, month, count)
    validate_month(month)
    as_of_month = current_month()
    return calculate_workspace_periods(state, month, count, as_of_month=as_of_month)


def budget_planner(store, workspace: str, month: str, count: int, currency: str) -> dict:
    """Reuse one transaction-free result only while SQLite proves the snapshot unchanged."""
    with store._lock:
        # Uncommitted changes, including a read inside a later rollback, never
        # populate or reuse the last committed planner.
        if store.db.in_transaction or type(count) is not int:
            return planner_projection(store.workspace_periods(workspace, month, count), currency)
        with store._snapshot():
            # data_version tracks other connections. total_changes tracks this one.
            stamp = (workspace, month, count, currency, current_month(), store.db.total_changes,
                     store.db.execute("PRAGMA data_version").fetchone()[0])
            if store._planner is not None and store._planner[0] == stamp:
                return deepcopy(store._planner[1])
            result = planner_projection(store.workspace_periods(workspace, month, count), currency)
        store._planner = (stamp, deepcopy(result))
        return result
