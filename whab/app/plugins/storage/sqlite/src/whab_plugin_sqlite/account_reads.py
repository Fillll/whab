"""Account metadata and history checks without materializing the saved ledger."""

from whab.plugins import StoreError


def account_overview(store, workspace, month, currency, *, tag_selection=None):
    """Read metadata and one review count from the same SQLite snapshot."""
    with store._snapshot():
        store._require_workspace(workspace)
        accounts = store._read_accounts(workspace)
        categories = store.categories(workspace)
        arguments = [workspace, currency, month + "-01", month + "-31"]
        condition = ""
        if tag_selection is not None:
            from .register import tag_condition

            condition = " AND " + tag_condition("t.id", tag_selection, arguments)
        count = store.db.execute(
            "SELECT COUNT(*) FROM transactions t JOIN accounts a "
            "ON a.workspace=t.workspace AND a.id=t.account_id "
            "WHERE t.workspace=? AND a.currency=? AND t.date>=? AND t.date<=? "
            "AND t.deleted=0 AND t.pending=0 AND t.reviewed=0" + condition, arguments,
        ).fetchone()[0]
        return {"accounts": accounts, "categories": categories, "toReview": count}


def category_report_metadata(store, workspace, month, currency, tag_selection):
    """Preserve navigation choices even when a saved group or currency has no activity."""
    with store._snapshot():
        data = account_overview(store, workspace, month, currency, tag_selection=tag_selection)
        data.update(workspace=workspace, month=month, currency=currency)
        data["categoryGroups"] = [group for group in store.category_tree(workspace) if not group["children"]]
        data["currencies"] = sorted({
            "USD", currency, *(row["currency"] for row in data["accounts"] + data["categories"]),
            *(row[0] for row in store.db.execute(
                "SELECT currency FROM future_funding WHERE workspace=? "
                "UNION SELECT currency FROM rollover_modes WHERE workspace=?", (workspace, workspace),
            )),
        })
        return data


def account_settings(store, workspace, account_id):
    """Historical records, including removed transactions, prevent currency changes."""
    with store._snapshot():
        store._require_workspace(workspace)
        account = next((row for row in store._read_accounts(workspace) if row["id"] == account_id), None)
        if account is None:
            raise StoreError("Account not found.")
        has_history = store.db.execute(
            "SELECT EXISTS(SELECT 1 FROM transactions WHERE workspace=? AND account_id=?)",
            (workspace, account_id),
        ).fetchone()[0]
        return {"account": account, "currencyEditable": not bool(has_history)}
