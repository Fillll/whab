"""SQLite plugin backend preserving the transactional legacy household ledger schema."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Callable
from uuid import uuid4

from whab.domain import commands
from whab.domain.accounts import ACCOUNT_TYPES, normalize_account
from whab.domain.bank_setup import configure_sync, select_sync
from whab.domain.budget import calculate_workspace
from whab.domain.categories import (
    add_category_group,
    category_tree,
    create_category,
    delete_category,
    delete_category_group,
    ensure_child_category,
    move_category,
    public_categories,
    rename_category,
)
from whab.domain.dates import current_month
from whab.domain.errors import StoreError
from whab.domain.file_imports import WorkspaceImport, validate_workspace_import
from whab.domain.imports import (
    ImportedAccount,
    SyncChanges,
    annotated_transaction,
    bank_identifier,
    imported_account,
    mark_provider_removed,
    sync_annotations,
    validate_imported_transaction,
)
from whab.domain.money import cents
from whab.domain.portable import validate_portable_budget
from whab.domain.transactions import (
    UNSET,
    category_agent_fields,
    public_transaction,
)
from whab.domain.validation import validate_label

from .authority import Authority
from .schema import initialize_schema
from .seeding import build_initial_state

__all__ = ["Store"]


def _has_sidecars(path):
    return any(os.path.lexists(path + suffix) for suffix in ("-wal", "-shm", "-journal"))


class Store(Authority):
    def __init__(
        self, database_path: str | Path = "data/whab-sandbox.sqlite", *, month: str | None = None,
        budget_id="default", environment=None, initial_role="primary", _authority=True, read_only=False,
        _read_preflight: Callable[[sqlite3.Connection], None] | None = None,
    ):
        if type(initial_role) is not str or initial_role not in {"primary", "staged", "copy"}:
            raise StoreError("New storage requires a primary, staged or copy role.")
        self._lock = RLock()
        self._planner = None
        self._register_counts = None
        if type(read_only) is not bool:
            raise StoreError("Storage read-only mode must be a plain boolean.")
        self._read_only = read_only
        self._read_identity = None
        self._authority_enabled = _authority
        self._writing = None
        self._uncertain = None
        self.database_path = str(database_path)
        if environment is None:
            environment = "production" if self.database_path.endswith("-production.sqlite") else "sandbox"
        if read_only:
            if self.database_path == ":memory:":
                raise StoreError("Read-only storage requires an existing native ledger.")
            path = Path(database_path).absolute()
            immutable = not _has_sidecars(self.database_path)
            if immutable:
                information = path.stat()
                self._read_identity = (information.st_dev, information.st_ino, information.st_size,
                                       information.st_mtime_ns, information.st_ctime_ns)
            # A stopped, clean WAL database otherwise creates empty -wal/-shm
            # files even with mode=ro. Immutable reads avoid that; reject any
            # observed source change because SQLite disables change detection.
            # An active writer's existing WAL remains visible via normal RO.
            self.db = sqlite3.connect(path.as_uri() + "?mode=ro" + ("&immutable=1" if immutable else ""), uri=True,
                                      timeout=10, isolation_level=None, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            try:
                with self._snapshot():
                    if _read_preflight is not None:
                        _read_preflight(self.db)
                    metadata = self._authority_metadata()
                    if metadata["formatVersion"] not in {2, 3, 4, 5, 6, 7} or "kind" not in {row[1] for row in self.db.execute("PRAGMA table_info(categories)")}:
                        raise StoreError("Read-only readiness requires the current native SQLite schema; upgrade it explicitly first.")
                    if metadata["budgetId"] != budget_id or metadata["environment"] != environment:
                        raise StoreError("SQLite storage identity belongs to another budget or environment.")
                    if self.db.execute("SELECT COUNT(*) FROM storage_operations").fetchone()[0] > 4096:
                        raise StoreError("SQLite operation receipts exceed their supported bound.")
                    for receipt in self.db.execute("SELECT operation_id,generation,record FROM storage_operations"):
                        self._read_stored_receipt(receipt, metadata)
                    self._current_evidence(metadata)
            except BaseException:
                self.db.close()
                raise
            return
        existing = self.database_path != ":memory:" and Path(database_path).is_file() and Path(database_path).stat().st_size > 0
        os.umask(0o077)
        if self.database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(
            self.database_path, timeout=10, isolation_level=None, check_same_thread=False
        )
        self.db.row_factory = sqlite3.Row
        if self.database_path != ":memory:":
            os.chmod(self.database_path, 0o600)
            # Retain overflow pages of the audited baseline between bounded edits.
            # This is a per-connection RAM recommendation, never a durability mode.
            self.db.execute("PRAGMA cache_size=-65536")
        selected_month = month or current_month()
        initialize_schema(self.db, selected_month)
        for workspace in ("demo", "personal"):
            with self._lock:
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    if not self.db.execute(
                        "SELECT 1 FROM meta WHERE workspace=?", (workspace,)
                    ).fetchone():
                        self._write_state(build_initial_state(workspace, selected_month))
                    self.db.execute("COMMIT")
                except Exception:
                    self.db.execute("ROLLBACK")
                    raise
        if _authority:
            try:
                self._authority_initialize(budget_id, environment, initial_role, existing=existing)
            except BaseException:
                self.db.close()
                raise

    def close(self) -> None:
        with self._lock:
            self._planner = None
            self._register_counts = None
            cached = getattr(self, '_merchant_index', None)
            if cached is not None:
                cached.close()
                self._merchant_index = None
            self.db.close()

    @contextmanager
    def _snapshot(self):
        with self._lock:
            self._check_read_identity()
            # A read transaction makes the account/ledger/cursor snapshot coherent
            # even if another process commits a sync between these SELECTs.
            own_transaction = not self.db.in_transaction
            if own_transaction:
                self.db.execute("BEGIN")
            try:
                yield
                self._check_read_identity()
                if own_transaction:
                    self.db.execute("COMMIT")
            except Exception:
                if own_transaction:
                    self.db.execute("ROLLBACK")
                raise

    def _check_read_identity(self):
        if self._read_identity is not None:
            try:
                information = Path(self.database_path).stat()
                identity = (information.st_dev, information.st_ino, information.st_size,
                            information.st_mtime_ns, information.st_ctime_ns)
                if identity != self._read_identity or _has_sidecars(self.database_path):
                    raise ValueError()
            except (OSError, ValueError):
                raise StoreError("The read-only native SQLite snapshot changed. Revalidate it before activation.") from None

    def state(self, workspace: str) -> dict:
        if not isinstance(workspace, str) or workspace not in {"demo", "personal"}:
            raise StoreError("Invalid workspace.")
        with self._snapshot():
            return self._read_state(workspace)

    def _read_state(self, workspace: str, *, transaction_ids=None, include_history=True) -> dict:
        meta = self.db.execute("SELECT * FROM meta WHERE workspace=?", (workspace,)).fetchone()
        if not meta:
            raise StoreError("Workspace not found.")
        state = {
            "_id": workspace,
            "budgetStartMonth": meta["budget_start_month"],
            "accounts": {},
            "categories": {},
            "transactions": {},
            "budget": {},
            "futureFunding": {},
            "rolloverModes": {},
            "items": {},
        }
        if "category_groups" in meta.keys() and meta["category_groups"] is not None:
            state["categoryGroups"] = json.loads(meta["category_groups"])
        state["accounts"] = {row["id"]: row for row in self._read_accounts(workspace)}
        for row in self.db.execute(
            "SELECT * FROM categories WHERE workspace=? ORDER BY rowid", (workspace,)
        ):
            state["categories"][row["id"]] = {
                "id": row["id"],
                "name": row["name"],
                "group": row["group_name"],
                "target": row["target"],
                "currency": row["currency"],
                **({"kind": row["kind"]} if row["kind"] is not None else {}),
            }
        for row in self.db.execute(
            "SELECT * FROM transactions WHERE workspace=? " + ("AND id IN (" + ",".join("?" for _ in transaction_ids) + ") " if transaction_ids is not None else "") + "ORDER BY rowid", (workspace, *(transaction_ids or ()))
        ):
            state["transactions"][row["id"]] = {
                "id": row["id"],
                "accountId": row["account_id"],
                "date": row["date"],
                "merchant": row["merchant"],
                "merchantLogo": row["merchant_logo"],
                "amount": row["amount"],
                "categoryId": row["category_id"],
                **category_agent_fields(dict(row).get("category_agent")),
                **({"transferPeerId": row["transfer_peer_id"]} if "transfer_peer_id" in row.keys() and row["transfer_peer_id"] is not None else {}),
                "pending": bool(row["pending"]),
                "reviewed": bool(row["reviewed"]),
                "source": row["source"],
                "note": row["note"],
                "isTransfer": bool(row["is_transfer"]),
                "inferredTransfer": bool(row["inferred_transfer"]),
                "categoryEdited": bool(row["category_edited"]),
                "deleted": bool(row["deleted"]),
                **({"voided": bool(row["voided"])} if "voided" in row.keys() and row["voided"] is not None else {}),
                **({"providerDeleted": True} if "provider_deleted" in row.keys() and row["provider_deleted"] else {}),
                **({"original": json.loads(row["original_details"])} if "original_details" in row.keys() and row["original_details"] is not None else {}),
            }
        for row in self.db.execute("SELECT * FROM budget WHERE workspace=?", (workspace,)):
            state["budget"].setdefault(row["month"], {})[row["category_id"]] = row["assigned"]
        # Portable format-1 images may predate the additive funding table. They
        # are read without running migrations against their untrusted schema.
        if self.db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='future_funding'").fetchone():
            for row in self.db.execute("SELECT * FROM future_funding WHERE workspace=?", (workspace,)):
                state["futureFunding"].setdefault(row["month"], {})[row["currency"]] = row["assigned"]
        if self.db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='rollover_modes'").fetchone():
            for row in self.db.execute("SELECT * FROM rollover_modes WHERE workspace=?", (workspace,)):
                state["rolloverModes"].setdefault(row["month"], {})[row["currency"]] = row["mode"]
        if workspace == "personal":
            for row in self.db.execute("SELECT * FROM items"):
                state["items"][row["id"]] = self._item_record(row)
        if include_history and self.db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='budget_history'").fetchone():
            row = self.db.execute("SELECT record FROM budget_history WHERE workspace=?", (workspace,)).fetchone()
            if row is not None:
                state["history"] = json.loads(row[0])
        return state

    def _write_state(self, state: dict) -> None:
        # Fence old native readers in this same transaction, including complete
        # local transfers. Bounded annotation writes need no additional SQL.
        writing = getattr(self, '_writing', None)
        if writing is not None:
            kinds = {row.get('kind') for row in state['categories'].values()}
            # Restored audit history may retain a type no longer present in the
            # current ledger. Older readers must not undo into unknown rules.
            journal = state.get('history') or {}
            kinds.update(row.get('kind') for row in journal.get('baseline', {}).get('categories', ()))
            kinds.update(row.get('kind') for entry in journal.get('entries', ())
                         for change in entry['changes'] if change['path'][0] == 'categories'
                         for row in (change['before'], change['after']) if row is not None)
            required = 4 if 'opening_balance' in kinds else 3 if kinds & {'income', 'transfer'} else 2
            from .transfer_pairs import retains_pairs
            if retains_pairs(state):
                required = 5
            from .transaction_voids import retains_voids
            if retains_voids(state):
                required = 6
            writing['metadata']['formatVersion'] = max(writing['metadata']['formatVersion'], required)
        workspace = state["_id"]
        if "history" in state:
            from whab.domain.history import encode_history
            self.db.execute("INSERT INTO budget_history(workspace,record) VALUES(?,?) ON CONFLICT(workspace) DO UPDATE SET record=excluded.record", (workspace, encode_history(state["history"])))
        self.db.execute(
            "INSERT INTO meta(workspace,budget_start_month) VALUES(?,?) ON CONFLICT(workspace) DO UPDATE SET budget_start_month=excluded.budget_start_month",
            (workspace, state["budgetStartMonth"]),
        )
        self.db.execute("UPDATE meta SET category_groups=? WHERE workspace=?",
                        (json.dumps(state["categoryGroups"]) if state.get("categoryGroups") else None, workspace))
        self.db.executemany(
            "INSERT INTO accounts(id,workspace,name,institution,type,balance,source,item_id,mask,active,balance_unknown,currency,on_budget,subtype,bank_website,name_overridden,closed) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(workspace,id) DO UPDATE SET name=excluded.name,institution=excluded.institution,type=excluded.type,balance=excluded.balance,source=excluded.source,item_id=excluded.item_id,mask=excluded.mask,active=excluded.active,balance_unknown=excluded.balance_unknown,currency=excluded.currency,on_budget=excluded.on_budget,subtype=excluded.subtype,bank_website=excluded.bank_website,name_overridden=excluded.name_overridden,closed=excluded.closed",
            [
                (
                    a["id"],
                    workspace,
                    a["name"],
                    a["institution"],
                    a["type"],
                    a["balance"],
                    a["source"],
                    a.get("itemId"),
                    a.get("mask"),
                    int(not a.get("stale")),
                    int(a.get("balanceUnknown", False)),
                    a.get("currency", "USD"),
                    int(a["onBudget"]),
                    a["subtype"],
                    a.get("bankWebsite"),
                    int(a.get("nameOverridden", False)),
                    int(a.get("closed", False)),
                )
                for a in map(normalize_account, state["accounts"].values())
            ],
        )
        self.db.executemany(
            "INSERT INTO categories(id,workspace,name,group_name,target,currency,kind) VALUES(?,?,?,?,?,?,?) ON CONFLICT(workspace,id) DO UPDATE SET name=excluded.name,group_name=excluded.group_name,target=excluded.target,currency=excluded.currency,kind=excluded.kind",
            [
                (c["id"], workspace, c["name"], c["group"], c["target"], c.get("currency", "USD"), c.get("kind"))
                for c in state["categories"].values()
            ],
        )
        self.db.executemany(
            "INSERT INTO transactions(id,workspace,account_id,date,merchant,amount,category_id,pending,reviewed,source,note,is_transfer,category_edited,deleted,inferred_transfer,merchant_logo,original_details,category_agent,transfer_peer_id,voided,provider_deleted) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(workspace,id) DO UPDATE SET account_id=excluded.account_id,date=excluded.date,merchant=excluded.merchant,amount=excluded.amount,category_id=excluded.category_id,pending=excluded.pending,reviewed=excluded.reviewed,source=excluded.source,note=excluded.note,is_transfer=excluded.is_transfer,category_edited=excluded.category_edited,deleted=excluded.deleted,inferred_transfer=excluded.inferred_transfer,merchant_logo=excluded.merchant_logo,original_details=excluded.original_details,category_agent=excluded.category_agent,transfer_peer_id=excluded.transfer_peer_id,voided=excluded.voided,provider_deleted=excluded.provider_deleted",
            [
                (
                    t["id"],
                    workspace,
                    t["accountId"],
                    t["date"],
                    t["merchant"],
                    t["amount"],
                    t.get("categoryId"),
                    int(t.get("pending", False)),
                    int(t.get("reviewed", False)),
                    t["source"],
                    t.get("note", ""),
                    int(t.get("isTransfer", False)),
                    int(t.get("categoryEdited", False)),
                    int(t.get("deleted", False)),
                    int(t.get("inferredTransfer", False)),
                    t.get("merchantLogo"),
                    json.dumps(t["original"]) if "original" in t else None,
                    t.get("categoryAgent"),
                    t.get("transferPeerId"),
                    int(t["voided"]) if "voided" in t else None,
                    int(t.get("providerDeleted", False)),
                )
                for t in state["transactions"].values()
            ],
        )
        self.db.executemany(
            "INSERT INTO budget(workspace,month,category_id,assigned) VALUES(?,?,?,?) ON CONFLICT(workspace,month,category_id) DO UPDATE SET assigned=excluded.assigned",
            [
                (workspace, month, category, assigned)
                for month, rows in state["budget"].items()
                for category, assigned in rows.items()
            ],
        )
        self.db.execute("DELETE FROM future_funding WHERE workspace=?", (workspace,))
        self.db.executemany(
            "INSERT INTO future_funding(workspace,month,currency,assigned) VALUES(?,?,?,?)",
            [
                (workspace, month, currency, assigned)
                for month, rows in state.get("futureFunding", {}).items()
                for currency, assigned in rows.items()
            ],
        )
        self.db.execute("DELETE FROM rollover_modes WHERE workspace=?", (workspace,))
        self.db.executemany(
            "INSERT INTO rollover_modes(workspace,month,currency,mode) VALUES(?,?,?,?)",
            [
                (workspace, month, currency, mode)
                for month, rows in state.get("rolloverModes", {}).items()
                for currency, mode in rows.items()
            ],
        )
        if workspace == "personal":
            self.db.executemany(
                "INSERT INTO items(id,token,institution_name,status,last_synced,error,cursor,provider,sync_settings,closed_account_cursors) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET token=excluded.token,institution_name=excluded.institution_name,status=excluded.status,last_synced=excluded.last_synced,error=excluded.error,cursor=excluded.cursor,provider=excluded.provider,sync_settings=excluded.sync_settings,closed_account_cursors=excluded.closed_account_cursors",
                [
                    (
                        item["id"],
                        item.get("token"),
                        item["institutionName"],
                        item["status"],
                        item.get("lastSynced"),
                        item.get("error"),
                        item.get("cursor"),
                        item.get("provider", "plaid"),
                        json.dumps(item["syncSettings"]) if "syncSettings" in item else None,
                        json.dumps(item["closedAccountCursors"]) if "closedAccountCursors" in item else None,
                    )
                    for item in state["items"].values()
                ],
            )

    def _mutate(
        self,
        workspace: str,
        operation: Callable[[dict], Any],
        *,
        write_if: Callable[[Any], bool] | None = None,
        source=None,
    ) -> Any:
        with self._authority_write(workspace=workspace) as transaction:
            transaction["workspace"] = workspace
            state = self.state(workspace)
            result = operation(state)
            if write_if is None or write_if(result):
                self._write_state(state)
                if source:
                    from whab.domain.attribution import source_context
                    transaction["history_action"] = source_context(*source)
                transaction["dirty"] = True
            return result

    def import_workspace(
        self, workspace: str, plugin_id: str, fingerprint: str, data: WorkspaceImport
    ) -> dict:
        """Atomically initialize an empty personal ledger from a validated file."""
        self._validate_import_identifiers(workspace, plugin_id, fingerprint)

        def operation(state):
            imported = validate_workspace_import(data)
            receipt = self._workspace_import_receipt(state, plugin_id, fingerprint)
            if receipt:
                return {
                    "counts": {
                        "accounts": receipt["account_count"],
                        "categories": receipt["category_count"],
                        "transactions": receipt["transaction_count"],
                        "assignments": receipt["assignment_count"],
                    },
                    "alreadyImported": True,
                }
            counts = {
                "accounts": len(imported.accounts),
                "categories": len(imported.categories),
                "transactions": len(imported.transactions),
                "assignments": len(imported.assignments),
            }
            self.db.execute("DELETE FROM categories WHERE workspace=?", (workspace,))
            state["accounts"] = {
                record["id"]: {**record, "currency": imported.currency}
                for record in imported.accounts
            }
            state["categories"] = {
                record["id"]: {**record, "currency": imported.currency}
                for record in imported.categories
            }
            state["transactions"] = {record["id"]: record for record in imported.transactions}
            state["budget"] = {}
            for assignment in imported.assignments:
                state["budget"].setdefault(assignment["month"], {})[assignment["categoryId"]] = (
                    assignment["assigned"]
                )
            state["budgetStartMonth"] = imported.budget_start_month
            self.db.execute(
                "INSERT INTO workspace_imports(workspace,plugin_id,fingerprint,account_count,category_count,transaction_count,assignment_count) VALUES(?,?,?,?,?,?,?)",
                (workspace, plugin_id, fingerprint, *counts.values()),
            )
            return {"counts": counts, "alreadyImported": False}

        return self._mutate(
            workspace, operation, write_if=lambda result: not result["alreadyImported"],
            source=("import_workspace", {"pluginId": plugin_id})
        )

    @staticmethod
    def _validate_import_identifiers(workspace: str, plugin_id: str, fingerprint: str) -> None:
        if workspace != "personal":
            raise StoreError("Workspace imports require the personal workspace.")
        bank_identifier(plugin_id, limit=64)
        bank_identifier(fingerprint)

    def _workspace_import_receipt(
        self, state: dict, plugin_id: str, fingerprint: str
    ) -> sqlite3.Row | None:
        receipt = self.db.execute(
            "SELECT * FROM workspace_imports WHERE workspace=?", (state["_id"],)
        ).fetchone()
        if receipt:
            if receipt["plugin_id"] != plugin_id or receipt["fingerprint"] != fingerprint:
                raise StoreError("This workspace has already received a different file import.")
            return receipt
        if state.get('categoryGroups') or any(state[key] for key in ("accounts", "transactions", "budget", "futureFunding", "rolloverModes", "items")):
            raise StoreError("File imports require an empty personal workspace.")
        templates = build_initial_state("personal", state["budgetStartMonth"])["categories"]
        if state["categories"] and state["categories"] != templates:
            raise StoreError("File imports require untouched template categories.")
        if state.get("history"):
            raise StoreError("File imports cannot replace recorded budget history.")
        return None

    def preview_workspace_import(self, workspace: str, plugin_id: str, fingerprint: str) -> dict:
        """Report eligibility from one read snapshot without changing the ledger."""
        try:
            self._validate_import_identifiers(workspace, plugin_id, fingerprint)
            with self._snapshot():
                state = self._read_state(workspace)
                receipt = self._workspace_import_receipt(state, plugin_id, fingerprint)
            return {"canImport": True, "reason": "", "alreadyImported": receipt is not None}
        except StoreError as error:
            return {"canImport": False, "reason": str(error), "alreadyImported": False}

    def _read_accounts(self, workspace: str) -> list[dict]:
        accounts = []
        for row in self.db.execute(
            "SELECT * FROM accounts WHERE workspace=? ORDER BY rowid", (workspace,)
        ):
            account = {
                "id": row["id"],
                "name": row["name"],
                "institution": row["institution"],
                "type": row["type"] if row["type"] in ACCOUNT_TYPES else "other",
                "balance": row["balance"],
                "currency": row["currency"],
                "source": row["source"],
                "stale": not bool(row["active"]),
                "balanceUnknown": bool(row["balance_unknown"]),
            }
            if row["item_id"]:
                account["itemId"] = row["item_id"]
            if row["mask"]:
                account["mask"] = row["mask"]
            if "on_budget" in row.keys():
                account.update(onBudget=bool(row["on_budget"]), subtype=row["subtype"])
            if "bank_website" in row.keys() and row["bank_website"] is not None:
                account["bankWebsite"] = row["bank_website"]
            if "name_overridden" in row.keys() and row["name_overridden"]:
                account["nameOverridden"] = bool(row["name_overridden"])
            account["closed"] = bool(row["closed"]) if "closed" in row.keys() else False
            accounts.append(normalize_account(account))
        return accounts

    def accounts(self, workspace: str) -> list[dict]:
        with self._snapshot():
            self._require_workspace(workspace)
            accounts = self._read_accounts(workspace)
            if any(row.get('source') == 'manual' and row.get('balanceUnknown') for row in accounts):
                # Match the core recorded_account_activity projection in one
                # indexed grouped read; never add this field to raw saved state.
                activity = {row[0]: cents(row[1]) for row in self.db.execute(
                    "SELECT a.id,COALESCE(SUM(-t.amount),0) FROM accounts a "
                    "LEFT JOIN transactions t ON t.workspace=a.workspace AND t.account_id=a.id AND t.deleted=0 "
                    "WHERE a.workspace=? AND a.source='manual' AND a.balance_unknown=1 GROUP BY a.id",
                    (workspace,))}
                for row in accounts:
                    if row['id'] in activity:
                        row['recordedActivity'] = activity[row['id']]
            return accounts

    def account_overview(self, workspace: str, month: str, currency: str) -> dict:
        from .account_reads import account_overview

        return account_overview(self, workspace, month, currency)

    def category_report_metadata(self, workspace, month, currency, tag_selection):
        from .account_reads import category_report_metadata

        return category_report_metadata(self, workspace, month, currency, tag_selection)

    def account_settings(self, workspace: str, account_id: str) -> dict:
        from .account_reads import account_settings

        return account_settings(self, workspace, account_id)

    def export_budget(self, workspace: str = "personal") -> dict:
        """Export one coherent ledger, excluding every provider connection field."""
        from .export_reads import snapshot

        return validate_portable_budget(snapshot(self, workspace))

    def restore_budget(self, workspace: str, data: dict, *, _receipts=()) -> None:
        """Explicitly initialize a pristine personal ledger; never replace saved data."""
        if workspace != "personal":
            raise StoreError("Portable budgets require the personal workspace.")

        def operation(state):
            restored = validate_portable_budget(data)
            self._restore_validated_snapshot(state, restored, _receipts)

        self._mutate(workspace, operation)

    def _restore_validated_snapshot(self, state: dict, restored: dict, receipts=()) -> None:
        """Populate a pristine ledger from an already validated portable snapshot.

        Public restores validate before entering here. Fresh portable exports
        reuse their validated export snapshot without validating history twice.
        """
        workspace = state["_id"]
        if self._writing is not None:
            self._writing["history_restore"] = True
        receipt = self._workspace_import_receipt(state, "portable-budget", "restore")
        if receipt is not None:
            raise StoreError("Portable budgets require an empty personal workspace.")
        if "history" in restored:
            state["history"] = restored["history"]
        self.db.execute("DELETE FROM categories WHERE workspace=?", (workspace,))
        state["accounts"] = {
            record["id"]: {
                **record,
                "stale": record["stale"] or record["source"] not in {"manual", "demo"},
            }
            for record in restored["accounts"]
        }
        state["categories"] = {record["id"]: record for record in restored["categories"]}
        state.pop("categoryGroups", None)
        if restored.get("categoryGroups"):
            state["categoryGroups"] = restored["categoryGroups"]
        state["transactions"] = {record["id"]: record for record in restored["transactions"]}
        state["budget"] = {}
        for assignment in restored["assignments"]:
            state["budget"].setdefault(assignment["month"], {})[assignment["categoryId"]] = assignment["assigned"]
        state["futureFunding"] = {}
        for funding in restored["futureFunding"]:
            state["futureFunding"].setdefault(funding["month"], {})[funding["currency"]] = funding["assigned"]
        state["rolloverModes"] = {}
        for rollover in restored["rolloverModes"]:
            state["rolloverModes"].setdefault(rollover["month"], {})[rollover["currency"]] = rollover["mode"]
        state["budgetStartMonth"] = restored["budgetStartMonth"]
        # Foreign keys are deferred until _write_state inserts the validated
        # transactions. A failed restore rolls images and ledger back together.
        for transaction_id, image in receipts:
            self.db.execute(
                "INSERT INTO transaction_receipts(workspace,transaction_id,image) VALUES(?,?,?)",
                (workspace, transaction_id, image),
            )

    def export_budget_file_changes(self, workspace, previous):
        from .portable import export_file_changes
        with self._snapshot():
            return export_file_changes(self, workspace, previous)

    def export_budget_files(self, workspace: str = "personal") -> dict[str, bytes]:
        """Return the SQLite-owned data payload for a plugin budget container."""
        from .portable import export_files

        return export_files(self, workspace)

    def restore_budget_files(self, workspace: str, files: Mapping[str, bytes]) -> None:
        """Validate a SQLite image as data before an empty-ledger atomic restore."""
        from .portable import read_files

        if workspace != "personal":
            raise StoreError("Portable budgets require the personal workspace.")
        snapshot, images = read_files(files, with_receipts=True)
        # The owned image reader already validated the detached ledger/history.
        self._mutate(workspace, lambda state: self._restore_validated_snapshot(state, snapshot, images))

    def prepare_budget_files(
        self, workspace: str, files: Mapping[str, bytes], *, existing: bool = False,
    ) -> None:
        """Prepare an opaque payload without replacing an authoritative live cache."""
        from .portable import prepare_files

        if workspace != "personal" or type(existing) is not bool:
            raise StoreError("Budget preparation requires the personal workspace and a boolean cache flag.")
        prepare_files(self, files, existing=existing)

    def _require_workspace(self, workspace: str) -> None:
        if type(workspace) is not str or workspace not in {"demo", "personal"}:
            raise StoreError("Invalid workspace.")
        if not self.db.execute("SELECT 1 FROM meta WHERE workspace=?", (workspace,)).fetchone():
            raise StoreError("Workspace not found.")

    def category_tree(self, workspace):
        with self._snapshot():
            self._require_workspace(workspace)
            meta = self.db.execute("SELECT * FROM meta WHERE workspace=?", (workspace,)).fetchone()
            groups = json.loads(meta["category_groups"]) if "category_groups" in meta.keys() and meta["category_groups"] is not None else []
            return category_tree(self.categories(workspace), groups)

    def categories(self, workspace: str) -> list[dict]:
        with self._snapshot():
            self._require_workspace(workspace)
            return public_categories({
                row["id"]: {
                    "id": row["id"], "name": row["name"], "group": row["group_name"],
                    "target": row["target"], "currency": row["currency"],
                    **({"kind": row["kind"]} if row["kind"] is not None else {}),
                }
                for row in self.db.execute(
                    "SELECT * FROM categories WHERE workspace=? ORDER BY rowid", (workspace,),
                )
            })

    def transaction_register(
        self, workspace: str, month: str | None, currency: str, account_id: str | None,
    ) -> dict:
        """Read only register rows; envelope histories and banking state are not loaded."""
        with self._snapshot():
            accounts = self.accounts(workspace)
            selected = (account_id,) if any(
                row["id"] == account_id and row["currency"] == currency for row in accounts
            ) else None
            return self.transaction_register_filtered(
                workspace, month + "-01" if month else None,
                month + "-31" if month else None, currency, selected,
            )

    def transaction_register_filtered(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None,
    ) -> dict:
        """Select inclusive dates/accounts in SQL without reading unrelated histories."""
        with self._snapshot():
            self._require_workspace(workspace)
            accounts = self.accounts(workspace)
            categories = self.categories(workspace)
            conditions = ["t.workspace=?", "t.deleted=0", "a.currency=?"]
            arguments = [workspace, currency]
            if start_date is not None:
                conditions.append("t.date>=?")
                arguments.append(start_date)
            if end_date is not None:
                conditions.append("t.date<=?")
                arguments.append(end_date)
            if account_ids is not None:
                conditions.append("t.account_id IN (" + ",".join("?" for _ in account_ids) + ")")
                arguments.extend(account_ids)
            rows = self.db.execute(
                "SELECT t.id,t.account_id AS accountId,t.date,t.merchant,"
                "t.merchant_logo AS merchantLogo,t.amount,t.category_id AS categoryId,"
                "t.pending,t.reviewed,t.source,t.note,t.is_transfer AS isTransfer,"
                "t.inferred_transfer AS inferredTransfer,t.category_agent AS categoryAgent,t.transfer_peer_id AS transferPeerId,a.currency "
                "FROM transactions t JOIN accounts a "
                "ON a.workspace=t.workspace AND a.id=t.account_id WHERE "
                + " AND ".join(conditions) + " ORDER BY t.date DESC,t.id DESC",
                arguments,
            )
            from .transfer_pairs import public_validity
            transactions = [
                public_transaction({**dict(row), **{key: bool(row[key]) for key in (
                    "pending", "reviewed", "isTransfer", "inferredTransfer",
                )}}, categories={row["id"]: row for row in categories})
                for row in rows
            ]
            return {
                "accounts": accounts, "categories": categories,
                "transactions": public_validity(self, workspace, transactions),
            }

    def transaction_register_page(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None, search: str,
        review: str, page: int, page_size: int, tag_selection=None,
    ) -> dict:
        from .register import transaction_register_page

        return transaction_register_page(
            self, workspace, start_date, end_date, currency, account_ids, search, review, page, page_size, tag_selection,
        )

    def transaction_register_query(
        self, workspace, start_date, end_date, currency, account_ids, search, review, page, page_size, options,
    ):
        from .register import transaction_register_page

        return transaction_register_page(
            self, workspace, start_date, end_date, currency, account_ids, search, review, page, page_size,
            tag_selection=options["tagSelection"], columns=options["columns"],
            ordering=options["sort"], tag_ranks=options["tagRanks"],
        )

    def transaction_payees(self, workspace, start_date, end_date, currency, account_ids):
        from .register import transaction_payees

        return transaction_payees(self, workspace, start_date, end_date, currency, account_ids)

    def category_spending_totals(self, workspace, start_date, end_date, currency, account_ids, tag_selection, limit):
        from .spending import category_spending_totals

        return category_spending_totals(self, workspace, start_date, end_date, currency, account_ids, tag_selection, limit)

    def transaction_tag_rows(self, workspace, ids, peers):
        from .register import transaction_tag_rows

        return transaction_tag_rows(self, workspace, ids, peers)

    def receipt_transaction_exists(self, workspace: str, transaction_id: str) -> bool:
        from .receipts import transaction_exists

        return transaction_exists(self, workspace, transaction_id)

    def receipt_ids(self, workspace: str) -> list[str]:
        from .receipts import ids

        return ids(self, workspace)

    def receipt_ids_for(self, workspace: str, transaction_ids: tuple[str, ...]) -> list[str]:
        from .receipts import ids_for

        return ids_for(self, workspace, transaction_ids)

    def get_receipt(self, workspace: str, transaction_id: str) -> bytes | None:
        from .receipts import get

        return get(self, workspace, transaction_id)

    def save_receipt(self, workspace: str, transaction_id: str, raw: bytes) -> None:
        from .receipts import save

        with self._authority_write() as transaction:
            from whab.domain.attribution import source_context
            before = self.get_receipt(workspace, transaction_id)
            save(self, workspace, transaction_id, raw)
            metadata = source_context("save_receipt", {"transactionId": transaction_id})
            if before == raw:
                return
            transaction.update(workspace=workspace, history_action=metadata)
            transaction["dirty"] = True

    def delete_receipt(self, workspace: str, transaction_id: str) -> None:
        from .receipts import delete

        with self._authority_write() as transaction:
            from whab.domain.attribution import source_context
            before = self.get_receipt(workspace, transaction_id)
            delete(self, workspace, transaction_id)
            metadata = source_context("delete_receipt", {"transactionId": transaction_id})
            if before is None:
                return
            transaction.update(workspace=workspace, history_action=metadata)
            transaction["dirty"] = True

    def account_latest_dates(self, workspace):
        with self._snapshot():
            self._require_workspace(workspace)
            return {row[0]: row[1] for row in self.db.execute(
                "SELECT account_id,MAX(date) FROM transactions WHERE workspace=? AND deleted=0 GROUP BY account_id", (workspace,))}

    def search_transactions_json(self, workspace, filters):
        result = self.search_transactions(workspace, filters)
        return json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")

    def search_transactions(self, workspace, filters):
        from .search import search_transactions
        return search_transactions(self, workspace, filters)

    def transactions(self, workspace: str, month: str | None = None) -> list[dict]:
        return [public_transaction(row) for row in self.search_transactions(workspace, {"month": month})["data"]]

    def workspace(self, workspace: str, month: str | None = None) -> dict:
        from .projection_reads import snapshot

        as_of_month = current_month()
        selected_month = month or as_of_month
        return calculate_workspace(snapshot(self, workspace, selected_month), selected_month, as_of_month=as_of_month)

    def budget_planner(self, workspace: str, month: str, count: int, currency: str) -> dict:
        from .projections import budget_planner

        return budget_planner(self, workspace, month, count, currency)

    def workspace_periods(self, workspace: str, month: str, count: int) -> list[dict]:
        from .projections import workspace_periods

        return workspace_periods(self, workspace, month, count)

    def add_account(self, workspace: str, account: dict) -> str:
        account_id = str(uuid4())
        return self._mutate(workspace, lambda state: commands.add_account(state, account_id, account))

    def update_account(self, workspace: str, account_id: str, changes: dict) -> None:
        if type(changes) is not dict or changes.keys() & {"currency", "closed"}:
            self._mutate(workspace, lambda state: commands.update_account(state, account_id, changes))
            return
        with self._authority_write(workspace=workspace, transaction_ids=()) as write:
            state = {"accounts": {row["id"]: row for row in self._read_accounts(workspace)}, "transactions": {}}
            if account_id in state['accounts'] and changes.keys() & {'type', 'onBudget'}:
                # One real paired row suffices for the core's scope guard, including
                # implicit scope changes caused by a type change. Other transaction
                # fields cannot affect this metadata-only operation.
                paired = self.db.execute(
                    'SELECT id,account_id,transfer_peer_id FROM transactions '
                    'WHERE workspace=? AND account_id=? AND transfer_peer_id IS NOT NULL LIMIT 1',
                    (workspace, account_id),
                ).fetchone()
                if paired is not None:
                    state['transactions'][paired['id']] = {
                        'accountId': paired['account_id'], 'transferPeerId': paired['transfer_peer_id'],
                    }
            commands.update_account(state, account_id, changes)
            row = state["accounts"][account_id]
            self.db.execute("UPDATE accounts SET name=?,type=?,on_budget=?,subtype=?,bank_website=?,name_overridden=? WHERE workspace=? AND id=?",
                            (row["name"], row["type"], int(row["onBudget"]), row["subtype"], row.get("bankWebsite"), int(row.get("nameOverridden", False)), workspace, account_id))
            write.update(dirty=True, workspace=workspace, history_operation="update_account")

    def supports_category_deletion(self):
        return True

    def category_deletion_status(self, workspace, category_id):
        from whab.domain.categories import category_deletion_status
        with self._snapshot():
            return category_deletion_status(self.state(workspace), category_id, remove_zero_assignments=True)

    def delete_category(self, workspace, category_id):
        def operation(state):
            delete_category(state, category_id, remove_zero_assignments=True)
            self.db.execute('DELETE FROM budget WHERE workspace=? AND category_id=? AND assigned=0', (workspace, category_id))
            self.db.execute('DELETE FROM categories WHERE workspace=? AND id=?', (workspace, category_id))
        return self._mutate(workspace, operation)

    def delete_category_group(self, workspace, parent_id):
        return self._mutate(workspace, lambda state: delete_category_group(state, parent_id))

    def add_category_group(self, workspace, name):
        return self._mutate(workspace, lambda state: add_category_group(state, name))

    def supports_transfer_matching(self):
        return True

    def supports_bulk_transfer_matching(self):
        return True

    def supports_transaction_voiding(self):
        return True

    def preview_transaction_void(self, workspace, transaction_ids, action):
        from .transaction_voids import preview
        return preview(self, workspace, transaction_ids, action)

    def apply_transaction_void(self, workspace, transaction_ids, action, fingerprint):
        from .transaction_voids import apply
        return apply(self, workspace, transaction_ids, action, fingerprint)

    def supports_transfer_integrity(self):
        return True

    def preview_transfer_matches(self, workspace, pairs, reviewed=False):
        from .transfer_pairs import preview
        return preview(self, workspace, pairs, reviewed)

    def apply_transfer_matches(self, workspace, pairs, reviewed=False, fingerprint=None):
        from .transfer_pairs import apply
        return apply(self, workspace, pairs, reviewed, fingerprint)

    def transfer_audit(self, workspace, parameters):
        from .transfer_pairs import read_audit
        return read_audit(self, workspace, parameters)

    def preview_transfer_repair(self, workspace, transaction_ids):
        from .transfer_pairs import preview_repair
        return preview_repair(self, workspace, transaction_ids)

    def repair_transfers(self, workspace, transaction_ids, fingerprint):
        from .transfer_pairs import repair
        return repair(self, workspace, transaction_ids, fingerprint)

    def transfer_candidates(self, workspace, parameters):
        from whab.domain.transfer_matching import candidates
        with self._snapshot():
            state = self._read_state(workspace, include_history=False)
            return candidates(state['accounts'], state['transactions'].values(), parameters, categories=state['categories'])

    def preview_transfer_match(self, workspace, transaction_ids, action):
        from whab.domain.transfer_matching import plan
        with self._snapshot():
            # Validate through core before using arbitrary IDs as SQL parameters.
            state = self._read_state(workspace, include_history=False)
            return plan(state, transaction_ids, action=action)

    def apply_transfer_match(self, workspace, transaction_ids, action, fingerprint):
        from whab.domain.transfer_matching import plan
        return self._mutate(workspace, lambda state: plan(state, transaction_ids, action=action, fingerprint=fingerprint, apply=True))

    def supports_atomic_bulk_edits(self):
        return True

    def supports_atomic_transaction_changes(self):
        return True

    def preview_transaction_changes(self, workspace, edits, creates, *, preserve_balances=False):
        from .transaction_changes import preview
        return preview(self, workspace, edits, creates, preserve_balances=preserve_balances)

    def change_transactions(self, workspace, edits, creates, *, preserve_balances=False):
        from .transaction_changes import apply
        return apply(self, workspace, edits, creates, preserve_balances=preserve_balances)

    def preview_bulk_edits(self, workspace, operation, edits):
        from .bulk_edits import preview
        return preview(self, workspace, operation, edits)

    def edit_transactions(self, workspace, edits):
        from .bulk_edits import apply
        return apply(self, workspace, 'edit_transactions', edits)

    def classify_accounts(self, workspace, edits):
        from .bulk_edits import apply
        return apply(self, workspace, 'classify_accounts', edits)

    def supports_classified_review(self):
        return True

    def supports_opening_balances(self):
        return True

    def supports_category_classification(self):
        return True

    def preview_category_classification(self, workspace, category_id, kind):
        from whab.domain.categories import preview_category_classification
        return preview_category_classification(self.state(workspace), category_id, kind)

    def classify_category(self, workspace, category_id, kind):
        from whab.domain.categories import classify_category
        return self._mutate(workspace, lambda state: classify_category(state, category_id, kind))

    def supports_category_renaming(self):
        return True

    def rename_category(self, workspace, category_id, name):
        return self._mutate(workspace, lambda state: rename_category(state, category_id, name))

    def move_category(self, workspace, category_id, parent_id):
        return self._mutate(workspace, lambda state: move_category(state, category_id, parent_id))

    def add_category(self, workspace: str, category: dict) -> str:
        category_id = str(uuid4())
        if set(category) - {"name", "group", "target", "parentId", "currency", "kind"}:
            raise StoreError("Categories support exactly two levels.")

        def operation(state):
            state["categories"][category_id] = create_category(
                category_id,
                category["name"],
                category.get("group"),
                category.get("target", 0),
                categories=state["categories"], groups=state.get("categoryGroups", ()),
                parent_id=category.get("parentId"),
                currency=category.get("currency", "USD"), kind=category.get("kind", "expense"),
            )
            return category_id

        return self._mutate(workspace, operation)

    def add_transaction(self, workspace: str, transaction: dict, source: str = "manual") -> str:
        transaction_id = transaction.get("id") or str(uuid4())
        return self._mutate(
            workspace, lambda state: commands.add_transaction(state, transaction_id, transaction, source),
        )

    def supports_account_lifecycle(self):
        return True

    def supports_manual_account_creation(self):
        return True

    def supports_category_agent(self):
        return True

    def edit_transaction_details(self, workspace, transaction_id, changes):
        from .transaction_edits import edit_transaction

        return edit_transaction(self, workspace, transaction_id, details=changes)

    def edit_transaction(
        self,
        workspace: str,
        transaction_id: str,
        category_id: Any = UNSET,
        reviewed: bool | None = None,
        note: Any = UNSET,
    ) -> None:
        from .transaction_edits import edit_transaction

        edit_transaction(self, workspace, transaction_id, category_id, reviewed, note)

    def review_transactions(self, workspace: str, transaction_ids: list[str] | tuple[str, ...], reviewed: bool) -> None:
        from .bulk_review import review_transactions

        review_transactions(self, workspace, transaction_ids, reviewed)

    def assign(self, workspace: str, category_id: str, month: str, assigned: int) -> None:
        self._mutate(
            workspace,
            lambda state: commands.assign(state, category_id, month, assigned, as_of_month=current_month()),
        )

    def assign_next_month(self, workspace: str, month: str, currency: str, assigned: int) -> None:
        self._mutate(
            workspace,
            lambda state: commands.assign_next_month(state, month, currency, assigned, as_of_month=current_month()),
        )

    def set_rollover_mode(self, workspace: str, month: str, currency: str, mode: str) -> None:
        self._mutate(
            workspace,
            lambda state: commands.set_rollover_mode(state, month, currency, mode, as_of_month=current_month()),
        )

    def items(self) -> list[dict]:
        with self._snapshot():
            self._require_workspace("personal")
            return [
                {key: row[key] for key in ("id", "institutionName", "status", "lastSynced", "error")}
                for row in self.db.execute(
                    'SELECT id,token,institution_name AS institutionName,status,last_synced AS lastSynced,error FROM items ORDER BY rowid'
                ) if row["token"]
            ]

    @staticmethod
    def _item_record(row):
        return {
            "id": row["id"], "token": row["token"], "institutionName": row["institution_name"],
            "status": row["status"], "lastSynced": row["last_synced"], "error": row["error"],
            "cursor": row["cursor"], "provider": row["provider"],
            **({"syncSettings": json.loads(row["sync_settings"])} if "sync_settings" in row.keys() and row["sync_settings"] is not None else {}),
            **({"closedAccountCursors": json.loads(row["closed_account_cursors"])} if "closed_account_cursors" in row.keys() and row["closed_account_cursors"] is not None else {}),
        }

    def get_item(self, item_id: str) -> dict | None:
        with self._snapshot():
            self._require_workspace("personal")
            row = self.db.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
            return self._item_record(row) if row is not None else None

    def save_item(
        self,
        item_id: str,
        encrypted_token: str,
        institution_name: str,
        *,
        provider_id: str = "plaid",
    ) -> None:
        def operation(state):
            previous = state["items"].get(item_id, {})
            if previous and previous.get("provider", "plaid") != provider_id:
                raise StoreError("Connection belongs to another bank provider.")
            state["items"][item_id] = {
                "id": item_id,
                "token": encrypted_token,
                "institutionName": validate_label(institution_name),
                "status": "connected",
                "lastSynced": previous.get("lastSynced"),
                "error": None,
                "cursor": previous.get("cursor"),
                "provider": provider_id,
                **({"syncSettings": previous["syncSettings"]} if "syncSettings" in previous else {}),
                **({"closedAccountCursors": previous["closedAccountCursors"]} if "closedAccountCursors" in previous else {}),
            }

        self._mutate("personal", operation)

    def set_item_status(self, item_id: str, status: str, error: str | None) -> None:
        def operation(state):
            item = state["items"].get(item_id)
            if item and item.get("token"):
                item.update(status=status, error=error)

        self._mutate("personal", operation)

    def disconnect_item(self, item_id: str) -> None:
        def operation(state):
            item = state["items"].get(item_id)
            if not item or not item.get("token"):
                raise StoreError("Connection not found.")
            item.update(token=None, cursor=None, status="disconnected", error=None)
            for account in state["accounts"].values():
                if account.get("itemId") == item_id and not account.get("closed", False):
                    account["stale"] = True

        self._mutate("personal", operation)

    def configure_bank_sync(self, item_id, accounts, selection):
        def operation(state):
            result = configure_sync(state, item_id, accounts, selection)
            for identifier in result["retiredAccounts"]:
                self.db.execute("DELETE FROM accounts WHERE workspace='personal' AND id=?", (identifier,))
            return result
        return self._mutate("personal", operation)

    def apply_sync(
        self,
        item_id: str,
        changes: SyncChanges,
        cursor: str | None,
        accounts: list[ImportedAccount] | None = None,
        historical_complete: bool = True,
        *,
        expected_cursor: Any = UNSET,
    ) -> dict:
        def operation(state):
            item = state["items"].get(item_id)
            if not item or not item.get("token"):
                raise StoreError("Connection not found.")
            if expected_cursor is not UNSET and item.get("cursor") != expected_cursor:
                raise StoreError("Sync cursor changed. Please retry.")
            provider = item.get("provider", "plaid")
            sync_changes, sync_accounts = select_sync(state, item_id, changes, accounts or [])

            def owned_transaction(transaction: dict) -> bool:
                account = state["accounts"].get(transaction.get("original", {}).get("accountId", transaction["accountId"]))
                return (
                    account is not None
                    and account.get("itemId") == item_id
                    and transaction["source"] == provider
                )

            for account in state["accounts"].values():
                if account.get("itemId") == item_id and not account.get("closed", False):
                    account["stale"] = True
            for account in sync_accounts:
                normalized_account = imported_account(account)
                previous_account = state["accounts"].get(normalized_account["id"])
                if (
                    previous_account
                    and previous_account.get("currency", "USD") != normalized_account["currency"]
                ):
                    raise StoreError("An existing account currency cannot change.")
                if previous_account:
                    for field in ("type", "onBudget", "subtype"):
                        normalized_account[field] = previous_account[field]
                    for field in ("bankWebsite", "nameOverridden", "closed"):
                        if field in previous_account:
                            normalized_account[field] = previous_account[field]
                    if previous_account.get("nameOverridden"):
                        normalized_account["name"] = previous_account["name"]
                state["accounts"][normalized_account["id"]] = normalized_account
            for imported in sync_changes.get("added", []) + sync_changes.get("modified", []):
                validate_imported_transaction(imported)
                account = state["accounts"].get(imported["accountId"])
                if account is None:
                    raise StoreError("Bank account data missing.")
                if account.get("itemId") != item_id or imported["source"] != provider:
                    raise StoreError("Bank transaction belongs to another connection.")
                transaction_id = imported["id"]
                existing = state["transactions"].get(transaction_id)
                pending = state["transactions"].get(imported.get("pendingTransactionId"))
                if any(
                    not owned_transaction(previous)
                    for previous in (existing, pending)
                    if previous is not None
                ):
                    raise StoreError("Bank transaction belongs to another connection.")
                annotations = sync_annotations(existing, pending)
                normalized_transaction = annotated_transaction(imported, annotations, categories=state["categories"])
                category_id = normalized_transaction["categoryId"]
                if category_id is not None:
                    try:
                        child = ensure_child_category(state["categories"], category_id)
                        if child.get("currency", "USD") != account.get("currency", "USD"):
                            raise StoreError("Category currency must match the account currency.")
                    except StoreError:
                        if annotations.get("categoryEdited"):
                            raise
                        # A provider suggestion is optional and cannot cross currencies
                        # or introduce a parent/dangling category reference.
                        normalized_transaction["categoryId"] = None
                        normalized_transaction["reviewed"] = False
                state["transactions"][transaction_id] = normalized_transaction
                if pending is not None and pending["id"] != transaction_id:
                    if pending.get("voided"):
                        mark_provider_removed(pending)
                    # Keep the user's picture when a provider replaces a pending
                    # transaction ID with its posted ID, within the same sync.
                    self.db.execute(
                        "INSERT OR IGNORE INTO transaction_receipts(workspace,transaction_id,image) SELECT workspace,?,image FROM transaction_receipts WHERE workspace=? AND transaction_id=?",
                        (transaction_id, "personal", pending["id"]),
                    )
                    if not pending.get("voided"):
                        self.db.execute(
                            "DELETE FROM transaction_receipts WHERE workspace=? AND transaction_id=?",
                            ("personal", pending["id"]),
                        )
            for removed_id in sync_changes.get("removed", []):
                bank_identifier(removed_id)
                transaction = state["transactions"].get(removed_id)
                if transaction is None:
                    continue  # Already absent tombstones remain harmless and replayable.
                if not owned_transaction(transaction):
                    raise StoreError("Bank transaction does not belong to this connection.")
                mark_provider_removed(transaction)
            from whab.domain.transfer_matching import reconcile_matches
            reconcile_matches(state)
            item.update(
                cursor=cursor,
                lastSynced=datetime.now(timezone.utc).isoformat(),
                status="connected",
                error=None,
            )
            return {kind: len(sync_changes.get(kind, [])) for kind in ("added", "modified", "removed")}

        return self._mutate("personal", operation, source=("apply_sync", {"changes": changes}))

    @contextmanager
    def history_scope(self, metadata):
        from whab.domain.history import context
        with self._lock:
            previous = getattr(self, '_history_context', None)
            self._history_context = context(metadata)
            try:
                yield
            finally:
                self._history_context = previous

    def history_search(self, workspace, parameters, annotations):
        from whab.domain.audit import AuditIndex
        from whab.domain.history import read_history

        from .export_reads import snapshot

        with self._snapshot():
            self._require_workspace(workspace)
            stamp = self.db.total_changes, self.db.execute("PRAGMA data_version").fetchone()[0]
            cache = getattr(self, "_audit_indexes", {})
            if workspace not in cache or cache[workspace][0] != stamp:
                head = getattr(self, "_history_heads", {}).get(workspace) if stamp == getattr(self, "_history_stamp", None) else None
                if head is None:
                    record = self.db.execute("SELECT record FROM budget_history WHERE workspace=?", (workspace,)).fetchone()
                    journal = read_history(record[0], omit_rows=True) if record else None
                else:
                    journal = head.get("history")
                if journal is None:
                    # A pre-history workspace has a current row but no known original.
                    index = AuditIndex(None, snapshot(self, workspace, transaction_ids=[], include_history=False))
                else:
                    index = AuditIndex(journal)
                cache[workspace] = stamp, index
                self._audit_indexes = cache

            def lookup(ids):
                for start in range(0, len(ids), 800):
                    yield from snapshot(self, workspace, transaction_ids=ids[start:start+800],
                                        include_history=False)["transactions"]

            return cache[workspace][1].query(parameters, annotations, lookup=lookup)

    def budget_history(self, workspace, limit=50, before=None, target=None, snapshot=False):
        from whab.domain.history import listing, snapshot_at, validate_history
        state = self.state(workspace)
        journal = validate_history(state['history']) if state.get('history') else None
        if snapshot:
            if not journal:
                raise StoreError('This budget has no recorded history yet.')
            return {'snapshot': snapshot_at(journal, target)}
        if target is not None:
            entries = [e for e in (journal['entries'] if journal else []) if e['id'] == target or e['batchId'] == target]
            if not entries:
                raise StoreError('History entry or batch not found.')
            return {'entries': [{k: v for k, v in e.items() if k != 'snapshot'} for e in entries]}
        return listing(journal, limit=limit, before=before)

    def history_preview(self, workspace, action, target=None):
        from whab.domain.history import public_preview
        with self._snapshot():
            state = self.state(workspace)
            state['receipts'] = {row[0]: None for row in self.db.execute('SELECT transaction_id FROM transaction_receipts WHERE workspace=?', (workspace,))}
            return public_preview(state, action, target)

    def history_apply(self, workspace, action, target, fingerprint):
        from whab.domain.history import apply_request
        info = {**(getattr(self, '_history_context', None) or {}), 'operation': 'history', 'action': action, 'target': target}
        with self.history_scope(info):
            def change(state):
                state["receipts"] = {row[0]: None for row in self.db.execute("SELECT transaction_id FROM transaction_receipts WHERE workspace=?", (workspace,))}
                result = apply_request(state, action, target, fingerprint)
                for table, collection in (('transactions', 'transactions'), ('accounts', 'accounts'), ('categories', 'categories')):
                    existing = [row[0] for row in self.db.execute(f'SELECT id FROM {table} WHERE workspace=?', (workspace,))]
                    self.db.executemany(f'DELETE FROM {table} WHERE workspace=? AND id=?', [(workspace, identifier) for identifier in existing if identifier not in state[collection]])
                self.db.execute('DELETE FROM budget WHERE workspace=?', (workspace,))
                return result
            return self._mutate(workspace, change)
