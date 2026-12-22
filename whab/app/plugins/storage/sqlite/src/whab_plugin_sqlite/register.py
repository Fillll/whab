"""Bounded public register snapshots with complete-selection counts."""

import json
from hashlib import sha256

from whab.domain.transactions import public_transaction

from .register_query import column_conditions, order_by


def transaction_tag_rows(store, workspace, ids, peers):
    """Read just the fields required to validate IDs and match recurring payments."""
    with store._snapshot():
        store._require_workspace(workspace)
        condition = "t.id IN (SELECT value FROM json_each(?))"
        if peers:
            condition = """(t.account_id,t.amount) IN (
                SELECT account_id,amount FROM transactions
                WHERE workspace=? AND deleted=0 AND id IN (SELECT value FROM json_each(?)))"""
        return [dict(row) for row in store.db.execute(
            """SELECT t.id,t.date,t.merchant,t.amount,t.account_id AS accountId,a.currency,
                      t.pending,t.is_transfer AS isTransfer,t.inferred_transfer AS inferredTransfer,
                      coalesce(c.kind,'expense') AS categoryKind
               FROM transactions t JOIN accounts a ON a.workspace=t.workspace AND a.id=t.account_id
               LEFT JOIN categories c ON c.workspace=t.workspace AND c.id=t.category_id
               WHERE t.workspace=? AND t.deleted=0 AND """ + condition,
            [workspace, *([workspace] if peers else []), json.dumps(ids)],
        )]


def tag_condition(column, selection, arguments):
    arguments.append(json.dumps(selection["ids"], separators=(",", ":")))
    operator = "NOT IN" if selection["exclude"] else "IN"
    return f"{column} {operator} (SELECT value FROM json_each(?))"


_JOIN = " FROM transactions t JOIN accounts a ON a.workspace=t.workspace AND a.id=t.account_id"


def _scope(workspace, start_date, end_date, currency, account_ids):
    terms = ["t.workspace=?", "t.deleted=0", "a.currency=?"]
    arguments = [workspace, currency]
    if start_date is not None:
        terms.append("t.date>=?")
        arguments.append(start_date)
    if end_date is not None:
        terms.append("t.date<=?")
        arguments.append(end_date)
    if account_ids is not None:
        terms.append("t.account_id IN (" + ",".join("?" for _ in account_ids) + ")")
        arguments.extend(account_ids)
    return terms, arguments


def _count_scope(terms, arguments, account_ids):
    if account_ids is not None:
        return _JOIN + " WHERE " + " AND ".join(terms), arguments
    # Resolve the currency's accounts once rather than joining every transaction.
    workspace, currency, *bounds = arguments
    scope = " FROM transactions t WHERE " + " AND ".join([
        "t.workspace=?", "t.deleted=0",
        "t.account_id IN (SELECT id FROM accounts WHERE workspace=? AND currency=?)",
        *terms[3:],
    ])
    return scope, [workspace, workspace, currency, *bounds]


def transaction_payees(store, workspace, start_date, end_date, currency, account_ids):
    with store._snapshot():
        store._require_workspace(workspace)
        terms, args = _scope(workspace, start_date, end_date, currency, account_ids)
        scope, args = _count_scope(terms, args, account_ids)
        return [row[0] for row in store.db.execute("SELECT DISTINCT t.merchant" + scope, args)]


def _counts(store, sql, args, reuse):
    """Last aggregate only. Never retain transactions, memo text or selected IDs."""
    if not reuse:
        return tuple(store.db.execute(sql, args).fetchone())
    stamp = (store.db.total_changes, store.db.execute("PRAGMA data_version").fetchone()[0],
             sha256(json.dumps([sql, args], ensure_ascii=False).encode()).digest())
    if store._register_counts is None or stamp != store._register_counts[0]:
        store._register_counts = stamp, tuple(store.db.execute(sql, args).fetchone())
    return store._register_counts[1]


def transaction_register_page(
    store, workspace, start_date, end_date, currency, account_ids, search, review, page, page_size,
    tag_selection=None, *, columns=None, ordering=(), tag_ranks=None,
):
    """Count and select in one snapshot. Never reuse counts in an outer transaction."""
    with store._lock:
        reuse = not store.db.in_transaction
        with store._snapshot():
            store._require_workspace(workspace)
            accounts = store.accounts(workspace)
            categories = store.categories(workspace)
            terms, args = _scope(workspace, start_date, end_date, currency, account_ids)
            matches, values = [], []
            query = search.strip().casefold()
            if query or ordering or columns and columns["memo"]:
                store.db.create_function("whab_casefold", 1, str.casefold, deterministic=True)
            if tag_selection is not None:
                matches.append(tag_condition("t.id", tag_selection, values))
            if columns:
                matches.extend(column_conditions(columns, categories, currency, values))
                if columns["receipts"] is not None:
                    matches.append(tag_condition("t.id", columns["receipts"], values))
            if query:
                matches.append("instr(whab_casefold(t.merchant || ' ' || t.note),?)>0")
                values.append(query)
            if review == "needs-review":
                matches.append("t.reviewed=0")
            elif review == "reviewed":
                matches.append("t.reviewed=1")

            predicate = " AND ".join(matches)
            matched = "COALESCE(SUM(CASE WHEN " + predicate + " THEN 1 ELSE 0 END),0)" if matches else "COUNT(*)"
            scope, count_args = _count_scope(terms, args, account_ids)
            total, to_review, count = _counts(
                store,
                "SELECT COUNT(*) AS total,"
                "COALESCE(SUM(CASE WHEN t.reviewed=0 AND t.pending=0 THEN 1 ELSE 0 END),0) AS to_review,"
                + matched + " AS matched" + scope,
                [*values, *count_args], reuse,
            )
            pages = max(1, (count + page_size - 1) // page_size)
            page = max(1, min(page, pages))
            offset = (page - 1) * page_size
            with order_by(store.db, ordering, tag_ranks) as (join, order):
                rows = store.db.execute(
                    "SELECT t.id,t.account_id AS accountId,t.date,t.merchant,"
                    "t.merchant_logo AS merchantLogo,t.amount,t.category_id AS categoryId,"
                    "t.pending,t.reviewed,t.source,t.note,t.is_transfer AS isTransfer,"
                    "t.inferred_transfer AS inferredTransfer,t.category_agent AS categoryAgent,"
                    "t.transfer_peer_id AS transferPeerId,a.currency"
                    + _JOIN + join + " WHERE " + " AND ".join([*terms, *matches])
                    + order + " LIMIT ? OFFSET ?",
                    [*args, *values, page_size, offset],
                ).fetchall()
            from .transfer_pairs import public_validity
            by_id = {row["id"]: row for row in categories}
            transactions = [
                public_transaction({**dict(row), **{key: bool(row[key]) for key in (
                    "pending", "reviewed", "isTransfer", "inferredTransfer",
                )}}, categories=by_id)
                for row in rows
            ]
            return {
                "accounts": accounts, "categories": categories,
                "transactions": public_validity(store, workspace, transactions),
                "transactionPage": {
                    "total": total, "count": count, "page": page, "pages": pages,
                    "start": offset + 1 if count else 0, "end": min(offset + page_size, count),
                    "toReview": to_review,
                },
            }
