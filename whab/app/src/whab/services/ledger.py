"""Validated public ledger operations, without banking credentials or transport code.

One service serializes reads and commands for a budget. Revisions are opaque,
process-specific capabilities: a restarted server rejects an old revision rather
than risking duplicate writes after losing its in-memory idempotency receipts.
"""

from bisect import insort
from calendar import monthrange
from collections import OrderedDict, defaultdict
from collections.abc import Callable
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from json import dumps
from threading import RLock
from uuid import uuid4

from whab.domain.accounts import (
    account_summary,
    bank_website_entry,
    normalize_account,
    normalize_manual_account,
)
from whab.domain.categories import category_tree
from whab.domain.dates import shift_month
from whab.domain.errors import StoreError
from whab.domain.money import cents, currency_code, currency_minor_units
from whab.domain.portable import ACCOUNT_FIELDS, validate_portable_budget
from whab.domain.transactions import UNSET, validate_review_batch
from whab.domain.validation import validate_date, validate_label, validate_month

_PRIVATE_FIELDS = frozenset({"token", "accesstoken", "encryptedtoken", "cursor", "encryptionkey", "items", "closedaccountcursors"})
MAX_REGISTER_ACCOUNTS = 500
MAX_REPORT_MONTHS = 120


class RevisionConflict(StoreError):
    """The caller must refresh its view before submitting another command."""


class RequestConflict(StoreError):
    """An idempotency key was reused for a different command."""


class InsightRangeTooLarge(StoreError):
    """A report must request fewer months to fit its bounded read."""


class CommandSavePending(RuntimeError):
    """The native command committed, but its portable save is not confirmed."""


def _identifier(value: object) -> None:
    if type(value) is not str or not 1 <= len(value) <= 200 or "\x00" in value:
        raise StoreError("Invalid identifier.")


def _month(value: str) -> None:
    validate_month(value)
    if not "1900-01" <= value <= "2200-12":
        raise StoreError("Month must be between 1900-01 and 2200-12.")


def _period_count(month: str, count: int) -> int:
    _month(month)
    if type(count) is not int or not 1 <= count <= 12:
        raise StoreError("Period count must be an integer between 1 and 12.")
    year, number = map(int, month.split("-"))
    remaining = (2200 - year) * 12 + (12 - number) + 1
    return min(count, remaining)


def _public(value):
    """Defense in depth for backend projections: never serialize private bank state."""
    if isinstance(value, dict):
        return {
            key: _public(row) for key, row in value.items()
            if key.lower().replace("_", "") not in _PRIVATE_FIELDS
        }
    if isinstance(value, list):
        return [_public(row) for row in value]
    return value


class LedgerService:
    """The public, budget-scoped command boundary over a selected storage backend."""

    def __init__(
        self, store, *, budget_id: str = "default", revision: str | None = None,
        on_commit: Callable[[], None] | None = None, lock=None,
        confirm_saved: Callable[[bool], bool] | None = None,
    ):
        _identifier(budget_id)
        self.budget_id = budget_id
        self._store = store
        self._revision = revision or str(uuid4())
        self._receipts = OrderedDict()
        self._lock = lock if lock is not None else RLock()
        self.categorization = None
        self.tags = None
        self._features = {}
        self._feature_docs = {}
        self._on_commit = on_commit
        self._confirm_saved = confirm_saved

    def register_feature(self, plugin_id, operations):
        """Register public feature operations during a local interface's startup."""
        from whab.plugins.features import FeatureOperations
        from whab.plugins.sdk import valid_plugin_name

        if not valid_plugin_name(plugin_id) or type(operations) is not FeatureOperations:
            raise ValueError("Use a plugin ID and public FeatureOperations record.")
        operations.__post_init__()
        from whab.plugins.documentation import plugin_document

        document = operations.documentation or plugin_document(plugin_id)
        if document is not None:
            declared = {(row["kind"], row["name"]) for row in document["operations"]
                        if row["kind"] in {"feature-query", "feature-command"}}
            expected = {("feature-query", name) for name in operations.queries} | {
                ("feature-command", name) for name in operations.commands}
            if declared != expected or document["plugin_id"] != plugin_id:
                raise ValueError("Every feature operation must match its packaged documentation.")
        with self._lock:
            if plugin_id in self._features:
                raise ValueError("Feature operations are already registered.")
            self._features[plugin_id] = operations
            self._feature_docs[plugin_id] = deepcopy(document)

    @property
    def operation_lock(self):
        """Shared reentrant authority lock for cooperating local feature adapters."""
        return self._lock

    def feature_adapter(self, plugin_id):
        """Local collaboration through scoped plugin IPC; never a remote API."""
        with self._lock:
            if plugin_id not in self._features:
                raise StoreError("Enable the required feature on this budget first.")
            return self._features[plugin_id].adapter

    def _feature(self, workspace, payload, *, command=False):
        if (type(payload) is not dict or set(payload) != {"pluginId", "action", "parameters"}
                or any(type(payload[key]) is not str for key in ("pluginId", "action"))
                or type(payload["parameters"]) is not dict):
            raise StoreError("Invalid feature operation fields.")
        try:
            if len(dumps(payload, allow_nan=False).encode()) > 1024 * 1024:
                raise ValueError()
        except (TypeError, ValueError):
            raise StoreError("Feature parameters must be bounded JSON data.") from None
        feature = self._features.get(payload["pluginId"])
        if feature is None:
            remote = getattr(self._store, "feature_command" if command else "feature_query", None)
            if callable(remote):
                return remote(workspace, payload)
            raise StoreError("Enable the requested feature on this budget first.")
        actions = feature.commands if command else feature.queries
        if payload["action"] not in actions:
            raise StoreError("Unknown feature operation.")
        callback = feature.command if command else feature.query
        document = self._feature_docs[payload["pluginId"]]
        if document is not None:
            from whab.plugins.documentation import operation
            from whab.plugins.operation_schema import validate_value

            documented = operation(document, "feature-command" if command else "feature-query", payload["action"])
            try:
                validate_value(documented["input"], payload["parameters"])
            except ValueError:
                raise StoreError("Feature parameters do not match its documented input fields. Read operation help.") from None
        return callback(workspace, payload["action"], deepcopy(payload["parameters"]))

    @property
    def revision(self) -> str:
        with self._lock:
            return self._revision

    @property
    def supports_transaction_details(self) -> bool:
        return callable(getattr(self._store, "edit_transaction_details", None))

    @property
    def supports_bulk_review(self) -> bool:
        return callable(getattr(self._store, "review_transactions", None))

    def invalidate_revision(self) -> None:
        """Invalidate remote readers after a host-managed mutation under the shared lock."""
        with self._lock:
            self._revision = str(uuid4())

    def external_mutation(self, operation: Callable[[], object]):
        """Serialize trusted ingestion with public commands and invalidate stale readers.

        The host may wrap its private bank/import store operations here. Those
        capabilities never become public command names or remote methods.
        """
        with self._lock:
            result = operation()
            self._revision = str(uuid4())
            if self._on_commit is not None:
                self._on_commit()
            return result

    @staticmethod
    def _workspace(workspace: str) -> None:
        if type(workspace) is not str or workspace not in {"demo", "personal"}:
            raise StoreError("Invalid workspace.")

    def tagged_subscriptions(self, workspace, query, ids):
        return self.tags.tagged_subscriptions(workspace, query, ids)

    def transaction_labels(self, workspace, ids):
        """Public tag IDs and names for a local plugin's transaction selection."""
        self._workspace(workspace)
        if type(ids) is not list or any(type(key) is not str for key in ids):
            raise StoreError("Choose a list of transaction IDs.")
        with self._lock:
            if not self.tags:
                return {}
            index = self.tags.index(workspace)
            return {key: [{"id": tag, "name": index.definitions[tag]["name"]} for tag in labels]
                    for key in ids if (labels := index.ids(key))}

    def tag_rows(self, workspace, ids, peers=False):
        """The local adapter may request public payment fields for matching candidates."""
        self._workspace(workspace)
        with self._lock:
            read = getattr(self._store, "transaction_tag_rows", None)
            if callable(read):
                return read(workspace, ids, peers)
            targets = set(ids)
            categories = {row["id"]: row.get("kind", "expense") for row in self.categories(workspace)}
            return [{**row, "categoryKind": categories.get(row.get("categoryId"), "expense")}
                    for row in self.transactions(workspace)
                    if not row.get("deleted") and (peers or row["id"] in targets)]

    def search_transactions(self, workspace, filters):
        self._workspace(workspace)
        with self._lock:
            if "tagSelection" in filters and not callable(getattr(self._store, "transaction_tag_rows", None)):
                return None  # Legacy CLI fallback filters the public transaction query.
            serialized = getattr(self._store, "search_transactions_json", None)
            if callable(serialized):
                from whab.plugins.storage_transfer import read_storage_json
                data = read_storage_json(serialized(workspace, filters), limit=16 * 1024 * 1024)
            else:
                callback = getattr(self._store, "search_transactions", None)
                if not callable(callback):
                    return None
                data = callback(workspace, filters)
            return {"budgetId": self.budget_id, "revision": self._revision, **_public(data)}

    def query(self, operation: str, workspace: str, month: str | None = None, *, parameters=None) -> dict:
        self._workspace(workspace)
        if month is not None:
            _month(month)
        with self._lock:
            if parameters is not None and operation not in {"feature", "history", "history_preview", "category_deletion_status", "preview_category_classification", "preview_bulk_edits", "transfer_candidates", "preview_transfer_match", "preview_transaction_changes", "preview_transfer_matches", "transfer_audit", "preview_transfer_repair", "preview_void_transactions", "preview_unvoid_transactions"}:
                raise StoreError("Only feature queries accept parameters.")
            if operation == 'transaction_void_policy':
                self._require_transaction_voiding()
                return {'revision': self._revision, 'data': {
                    'version': 1, 'maxTransactions': 100, 'durableTombstones': True,
                }}
            if operation in {'preview_void_transactions', 'preview_unvoid_transactions'}:
                self._require_transaction_voiding()
                if type(parameters) is not dict or parameters.keys() != {'transactionIds'}:
                    raise StoreError('Void preview requires explicit transactionIds only.')
                from whab.domain.transaction_voids import validate_void_ids
                identifiers = validate_void_ids(parameters['transactionIds'])
                action = 'void' if operation == 'preview_void_transactions' else 'unvoid'
                return {'revision': self._revision, 'data': _public(
                    self._store.preview_transaction_void(workspace, identifiers, action))}
            if operation == 'transfer_policy':
                self._require_transfer_integrity()
                self._require_bulk_transfer_matching()
                return {'revision': self._revision, 'data': {
                    'version': 1, 'maxPairs': 100, 'maxRepairTransactions': 200,
                    'twoLegsRequired': True, 'zeroAmountPairing': True,
                    'historicalClosedAccounts': True, 'crossScopeFunding': True,
                }}
            if operation in {'preview_transfer_matches', 'transfer_audit', 'preview_transfer_repair'}:
                self._require_transfer_integrity()
                values = {} if parameters is None else parameters
                if operation == 'preview_transfer_matches':
                    self._require_bulk_transfer_matching()
                    values = self._validate_transfer_pairs(values)
                    data = self._store.preview_transfer_matches(workspace, values['pairs'], values['reviewed'])
                elif operation == 'transfer_audit':
                    data = self._store.transfer_audit(workspace, values)
                else:
                    if type(values) is not dict or values.keys() != {'transactionIds'}:
                        raise StoreError('Repair preview requires explicit transactionIds only.')
                    from whab.domain.transfer_matching import validate_repair_ids
                    identifiers = validate_repair_ids(values['transactionIds'])
                    data = self._store.preview_transfer_repair(workspace, identifiers)
                return {'revision': self._revision, 'data': _public(data)}
            if operation == 'transaction_change_policy':
                self._require_transaction_changes()
                return {'revision': self._revision, 'data': {'version': 1, 'maxChanges': 100, 'preserveBalances': True}}
            if operation == 'preview_transaction_changes':
                values = self._validate_transaction_changes(parameters)
                self._require_transaction_changes()
                self._guard_opening_balances(workspace, values)
                return {'revision': self._revision, 'data': _public(self._store.preview_transaction_changes(
                    workspace, values['edits'], values['creates'], preserve_balances=values['preserveBalances']))}
            if operation in {'transfer_candidates', 'preview_transfer_match'}:
                self._require_transfer_matching()
                self._guard_opening_balances(workspace, {})
                values = {} if parameters is None else parameters
                if operation == 'transfer_candidates':
                    data = self._store.transfer_candidates(workspace, values)
                else:
                    if type(values) is not dict or values.keys() != {'transactionIds', 'action'}:
                        raise StoreError('Preview requires transactionIds and action.')
                    validate_review_batch(values['transactionIds'], False)
                    if len(values['transactionIds']) != 2 or type(values['action']) is not str or values['action'] not in {'match', 'unmatch'}:
                        raise StoreError('Choose exactly two distinct transaction IDs and match or unmatch.')
                    data = self._store.preview_transfer_match(workspace, values['transactionIds'], values['action'])
                return {'revision': self._revision, 'data': _public(data)}
            if operation == 'preview_bulk_edits':
                if type(parameters) is not dict or parameters.keys() != {'operation', 'edits'}:
                    raise StoreError('Preview requires operation and edits.')
                from whab.domain.bulk import validate_edits
                edits = validate_edits(parameters['operation'], parameters['edits'])
                if parameters['operation'] == 'edit_transactions' and any({'categoryId', 'reviewed'} & edit.keys() for edit in edits):
                    self._require_classified_review()
                self._require_atomic_bulk()
                self._guard_opening_balances(workspace, parameters)
                return {'revision': self._revision, 'data': _public(self._store.preview_bulk_edits(workspace, parameters['operation'], edits))}
            if operation == 'preview_category_classification':
                if type(parameters) is not dict or parameters.keys() != {'categoryId', 'kind'}:
                    raise StoreError('Preview requires categoryId and kind.')
                _identifier(parameters['categoryId'])
                from whab.domain.categories import validate_category_kind
                validate_category_kind(parameters['kind'])
                self._require_category_classification()
                self._guard_opening_balances(workspace, parameters)
                return {'revision': self._revision, 'data': _public(self._store.preview_category_classification(
                    workspace, parameters['categoryId'], parameters['kind']))}
            if operation == 'category_deletion_status':
                values = parameters or {}
                if type(values) is not dict or values.keys() != {'categoryId'}:
                    raise StoreError('Choose one categoryId for deletion inspection.')
                _identifier(values['categoryId'])
                callback = getattr(self._store, 'category_deletion_status', None)
                if not callable(callback):
                    raise StoreError('Update the storage plugin to inspect category deletion blockers.')
                return {'revision': self._revision, 'data': _public(callback(workspace, values['categoryId']))}
            if operation in {'history', 'history_preview'}:
                from whab.domain.history import label
                values = parameters or {}
                if operation == 'history' and type(values) is dict and values.keys() == {'audit'}:
                    read = getattr(self._store, 'history_search', None)
                    if not callable(read):
                        raise StoreError('Update the budget authority to use transaction history.')
                    annotations = self.tags.audit_records(workspace) if self.tags else []
                    return {'revision': self._revision, 'data': _public(read(workspace, values['audit'], annotations))}
                allowed = {'limit', 'before', 'target', 'snapshot'} if operation == 'history' else {'action', 'target'}
                if type(values) is not dict or values.keys() - allowed:
                    raise StoreError('Invalid history query fields.')
                for key in ('before', 'target'):
                    if key in values:
                        label(values[key], nullable=True, limit=200)
                if 'snapshot' in values and type(values['snapshot']) is not bool:
                    raise StoreError('Invalid history snapshot flag.')
                callback = getattr(self._store, 'budget_history' if operation == 'history' else 'history_preview', None)
                if not callable(callback):
                    raise StoreError('Update the storage plugin to use budget history.')
                if operation == 'history_preview' and values.get('action') not in {'undo', 'redo', 'restore', 'snapshot'}:
                    raise StoreError('Choose undo, redo, restore or snapshot.')
                if operation == 'history_preview':
                    self._guard_opening_balances(workspace, values, history=True)
                return {'revision': self._revision, 'data': _public(callback(workspace, **values))}
            if operation == "describe":
                remote = getattr(self._store, "describe_operations", None)
                if callable(remote):
                    data = remote(workspace)
                else:
                    from whab.plugins.documentation import installed_catalog

                    enabled = self.enabled_plugin_ids() if hasattr(self, "enabled_plugin_ids") else set(self._features)
                    data = installed_catalog(enabled)
                    for identifier, document in self._feature_docs.items():
                        if document is not None:
                            row = next((row for row in data["plugins"] if row["id"] == identifier), None)
                            if row is None:
                                data["plugins"].append({"id": identifier, "version": None, "enabled": True,
                                    "documented": True, "documentation": deepcopy(document)})
                            else:
                                row.update(documented=True, documentation=deepcopy(document), enabled=True)
                    if hasattr(self, "http_documentation"):
                        data["http"] = {
                            "description": "OpenAPI for this running authority. Describing local routes does not make them remotely callable.",
                            "access": "HTTPS everywhere; local Host/origin checks remain on ordinary routes, bearer authorization on enabled remote routes, provider signatures on bank webhooks.",
                            "openapi": self.http_documentation(),
                        }
                # Authored static schemas include secret field *names* but never
                # credential values. Do not strip those names from documentation.
                return {"revision": self._revision, "data": data}
            if operation == "features":
                remote = getattr(self._store, "features", None)
                data = remote(workspace) if callable(remote) else {
                    identifier: {"queries": list(feature.queries), "commands": list(feature.commands)}
                    for identifier, feature in self._features.items()
                }
            elif operation == "feature":
                data = self._feature(workspace, parameters)
            elif operation == "category_suggestions":
                data = self.category_suggestions(workspace)
            elif operation == "portable":
                exporter = getattr(self._store, "export_budget", None)
                if exporter is None:
                    raise StoreError("This storage plugin does not support portable budgets.")
                data = validate_portable_budget(exporter(workspace))
            elif operation == 'review_policy':
                self._require_classified_review()
                data = {'version': 1, 'types': ['expense', 'income', 'transfer'],
                        'classificationRequired': True, 'automaticLegacyCleanup': False}
                supported = getattr(self._store, 'supports_opening_balances', None)
                try:
                    opening_supported = callable(supported) and supported() is True
                except StoreError:
                    opening_supported = False
                if opening_supported:
                    data['types'].append('opening_balance')
                supported = getattr(self._store, 'supports_transfer_integrity', None)
                try:
                    data['transferPairRequired'] = callable(supported) and supported() is True
                except StoreError:
                    data['transferPairRequired'] = False
            elif operation == 'opening_balance_policy':
                self._require_opening_balances()
                data = {'version': 1, 'categoryType': 'opening_balance',
                        'zeroAmountReview': True, 'preservesBalances': True}
            elif operation == "category_tree":
                read = getattr(self._store, "category_tree", None)
                data = read(workspace) if callable(read) else category_tree(self._store.categories(workspace))
            elif operation in {"accounts", "categories"}:
                data = getattr(self._store, operation)(workspace)
            elif operation in {"transactions", "workspace"}:
                data = getattr(self._store, operation)(workspace, month)
            else:
                raise StoreError("Unknown ledger query.")
            return {"revision": self._revision, "data": _public(data)}

    def _require_classified_review(self):
        supported = getattr(self._store, 'supports_classified_review', None)
        if not callable(supported) or supported() is not True:
            raise StoreError('Update the storage plugin or remote host to enforce Expense/Income/Transfer classification before review.')

    def _require_category_classification(self):
        supported = getattr(self._store, 'supports_category_classification', None)
        if not callable(supported) or supported() is not True or not all(
            callable(getattr(self._store, name, None)) for name in
            ('classify_category', 'preview_category_classification', 'history_scope', 'budget_history')
        ):
            raise StoreError('Update the storage plugin to support audited Expense/Income/Transfer category classification.')

    def _require_opening_balances(self):
        supported = getattr(self._store, 'supports_opening_balances', None)
        if not callable(supported) or supported() is not True:
            raise StoreError('Update the storage plugin or remote host for Opening Balance classification and funding. No mutation was submitted.')
        self._require_category_classification()
        self._require_classified_review()

    def _guard_opening_balances(self, workspace, payload, *, history=False):
        inspection = getattr(self._store, 'inspection_scope', None)
        with inspection() if callable(inspection) else nullcontext():
            self._inspect_opening_balances(workspace, payload, history=history)

    def _inspect_opening_balances(self, workspace, payload, *, history=False):
        """Old adapters may keep ordinary ledgers but must not alter opening ledgers.

        Supported native adapters take the cheap capability path. Unsupported
        adapters inspect only category metadata; historical restores also inspect
        their exact public preview so an undone category cannot bypass the gate.
        """
        if payload.get('kind') == 'opening_balance':
            self._require_opening_balances()
            return
        supported = getattr(self._store, 'supports_opening_balances', None)
        if callable(supported):
            try:
                if supported() is True:
                    return
            except StoreError:
                # An older remote may not expose the new policy. Its ordinary
                # Expense/Income/Transfer workflows remain supported.
                pass
        categories = getattr(self._store, 'categories', None)
        if callable(categories) and any(row.get('kind') == 'opening_balance' for row in categories(workspace)):
            self._require_opening_balances()
        if history:
            preview = getattr(self._store, 'history_preview', None)
            plan = preview(workspace, payload['action'], target=payload.get('target')) if callable(preview) else None
            if type(plan) is not dict or type(plan.get('changes')) is not list:
                raise StoreError('Update the storage plugin to verify complete history changes before restoring classifications. No mutation was submitted.')
            def contains_opening(value):
                if isinstance(value, dict):
                    return value.get('kind') == 'opening_balance' or any(contains_opening(row) for row in value.values())
                return isinstance(value, list) and any(contains_opening(row) for row in value)
            if contains_opening(plan['changes']):
                self._require_opening_balances()

    @staticmethod
    def _validate(operation: str, payload: dict) -> dict:
        from whab.plugins.documentation import core_document
        from whab.plugins.documentation import operation as documented_operation
        documented = documented_operation(core_document(), "command", operation) if type(operation) is str else None
        if documented is None:
            raise StoreError("Unknown ledger command.")
        if operation == 'change_transactions':
            return LedgerService._validate_transaction_changes(payload)
        if operation in {'edit_transactions', 'classify_accounts'}:
            from whab.domain.bulk import validate_edits
            if type(payload) is not dict or payload.keys() != {'edits'}:
                raise StoreError('Bulk command requires exactly edits.')
            return {'edits': validate_edits(operation, payload['edits'])}
        schema = documented["input"]
        if (type(payload) is not dict or not set(schema["required"]) <= payload.keys()
                or payload.keys() - schema["properties"].keys()):
            raise StoreError("Invalid ledger command fields.")
        if operation in {'void_transactions', 'unvoid_transactions'}:
            from whab.domain.transaction_voids import validate_void_ids
            fingerprint = payload['fingerprint']
            if type(fingerprint) is not str or len(fingerprint) != 64 or any(c not in '0123456789abcdef' for c in fingerprint):
                raise StoreError('Use the fingerprint from the exact void or unvoid preview.')
            return {'transactionIds': validate_void_ids(payload['transactionIds']), 'fingerprint': fingerprint}
        if operation in {'match_transfers', 'repair_transfers'}:
            fingerprint = payload['fingerprint']
            if type(fingerprint) is not str or len(fingerprint) != 64 or any(c not in '0123456789abcdef' for c in fingerprint):
                raise StoreError('Use the fingerprint from the exact transfer preview.')
            if operation == 'match_transfers':
                return {**LedgerService._validate_transfer_pairs({key: value for key, value in payload.items() if key != 'fingerprint'}), 'fingerprint': fingerprint}
            from whab.domain.transfer_matching import validate_repair_ids
            return {'transactionIds': validate_repair_ids(payload['transactionIds']), 'fingerprint': fingerprint}
        if operation == 'match_transfer':
            if type(payload['action']) is not str or payload['action'] not in {'match', 'unmatch'}:
                raise StoreError('Choose match or unmatch.')
            validate_review_batch(payload['transactionIds'], False)
            if len(payload['transactionIds']) != 2:
                raise StoreError('Choose exactly two transaction IDs.')
            if type(payload['fingerprint']) is not str or len(payload['fingerprint']) != 64 or any(c not in '0123456789abcdef' for c in payload['fingerprint']):
                raise StoreError('Use the fingerprint from a transfer preview.')
            return deepcopy(payload)
        if operation == 'history_apply':
            from whab.domain.history import label
            if payload.get('action') not in {'undo', 'redo', 'restore', 'snapshot'}:
                raise StoreError('Choose undo, redo, restore or snapshot.')
            label(payload.get('target'), nullable=payload['action'] == 'snapshot', limit=200)
            fingerprint = payload.get('fingerprint')
            if type(fingerprint) is not str or len(fingerprint) != 64 or any(c not in '0123456789abcdef' for c in fingerprint):
                raise StoreError('Use the fingerprint from a history preview.')
            return deepcopy(payload)
        if operation == "categorization":
            if type(payload["action"]) is not str or payload["action"] not in {"status", "suggest", "preview", "train", "step", "cancel", "select", "delete", "rename", "dismiss"}:
                raise StoreError("Unknown categorization action.")
            for key in ("pluginId", "session", "modelId", "suggestionId"):
                if key in payload:
                    _identifier(payload[key])
            if "parameters" in payload and type(payload["parameters"]) is not dict:
                raise StoreError("Model parameters must be an object.")
            if "name" in payload:
                payload = {**payload, "name": validate_label(payload["name"])[:100]}
        if "suggestionId" in payload:
            _identifier(payload["suggestionId"])
        if operation == "review_transactions":
            payload = {**payload, "transactionIds": list(validate_review_batch(
                payload["transactionIds"], payload["reviewed"],
            ))}
        payload = deepcopy(payload)
        for name in ("name", "merchant", "group"):
            if name in payload and payload[name] is not None:
                payload[name] = validate_label(payload[name])
        for name in ("accountId", "transactionId", "parentId", "categoryId"):
            if name in payload and payload[name] is not None:
                _identifier(payload[name])
        if "currency" in payload:
            currency_code(payload["currency"])
        for name in ("balance", "target", "amount", "assigned"):
            if name in payload:
                cents(payload[name])
        for name in ("target", "assigned"):
            if name in payload and payload[name] < 0:
                raise StoreError("Targets and assignments cannot be negative.")
        if "note" in payload and (type(payload["note"]) is not str or len(payload["note"]) > 1000):
            raise StoreError("Invalid note.")
        if operation == "add_account":
            normalize_manual_account(payload)
        if operation == "set_rollover_mode" and (
            type(payload["mode"]) is not str or payload["mode"] not in {"category", "balance"}
        ):
            raise StoreError("Rollover mode must be category or balance.")
        if operation == "update_account":
            if not payload.keys() & {"type", "onBudget", "subtype", "name", "bankWebsite", "currency", "closed"}:
                raise StoreError("No account changes provided.")
            if "bankWebsite" in payload:
                payload["bankWebsite"] = bank_website_entry(payload["bankWebsite"])
            if "type" in payload:
                normalize_account(payload)
            if 'closed' in payload and type(payload['closed']) is not bool:
                raise StoreError('Invalid account lifecycle state.')
            if "onBudget" in payload and type(payload["onBudget"]) is not bool:
                raise StoreError("Invalid account budget scope.")
            if "subtype" in payload and payload["subtype"] is not None and type(payload["subtype"]) is not str:
                raise StoreError("Invalid account subtype.")
        if operation == "add_transaction" or operation == "edit_transaction" and "date" in payload:
            validate_date(payload["date"])
            if not "1900-01-01" <= payload["date"] <= "2200-12-31":
                raise StoreError("Transaction date must be between 1900-01-01 and 2200-12-31.")
            if "amount" in payload and not payload["amount"]:
                raise StoreError("Amount must not be zero.")
        if operation == 'classify_category' or operation == 'add_category' and 'kind' in payload:
            from whab.domain.categories import validate_category_kind
            validate_category_kind(payload['kind'])
        if operation == 'append_transaction_note' and (type(payload['text']) is not str or not 1 <= len(payload['text']) <= 1000):
            raise StoreError('Appended text must contain 1–1000 characters; the saved memo must fit 1000 characters.')
        if operation == "edit_transaction":
            if 'categoryAgent' in payload:
                from whab.domain.transactions import validate_category_agent
                validate_category_agent(payload['categoryAgent'])
                if 'categoryId' not in payload:
                    raise StoreError('An agent label requires an explicit category change.')
            if not payload.keys() & {"categoryId", "reviewed", "note", "accountId", "date", "merchant", "amount"}:
                raise StoreError("No transaction changes provided.")
            if "reviewed" in payload and type(payload["reviewed"]) is not bool:
                raise StoreError("Invalid review status.")
        if "month" in payload:
            _month(payload["month"])
        return payload

    def validate_command(self, operation, workspace, payload):
        """Validate and detach a public command without backend access or writes."""
        self._workspace(workspace)
        return deepcopy(self._validate(operation, payload))

    def _require_transaction_voiding(self):
        supported = getattr(self._store, 'supports_transaction_voiding', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'preview_transaction_void', 'apply_transaction_void', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for reversible atomic voids with durable tombstones, history and exact retries. Nothing was changed.')

    def _guard_void_history(self, workspace, payload):
        """An older authority must not undo away a user/provider tombstone."""
        inspection = getattr(self._store, 'inspection_scope', None)
        with inspection() if callable(inspection) else nullcontext():
            supported = getattr(self._store, 'supports_transaction_voiding', None)
            if callable(supported):
                try:
                    if supported() is True:
                        return
                except StoreError:
                    pass
            preview = getattr(self._store, 'history_preview', None)
            plan = preview(workspace, payload['action'], target=payload.get('target')) if callable(preview) else None
            if type(plan) is not dict or type(plan.get('changes')) is not list:
                raise StoreError('Update the storage backend to verify reversible void history. Nothing was changed.')
            def has_void(value):
                if isinstance(value, dict):
                    return 'voided' in value or 'providerDeleted' in value or any(has_void(row) for row in value.values())
                return isinstance(value, list) and any(has_void(row) for row in value)
            if has_void(plan['changes']):
                self._require_transaction_voiding()

    def _require_transfer_matching(self):
        supported = getattr(self._store, 'supports_transfer_matching', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'transfer_candidates', 'preview_transfer_match', 'apply_transfer_match', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for transfer matching with native atomic history. Nothing was changed.')

    @staticmethod
    def _validate_transfer_pairs(payload):
        from whab.domain.transfer_matching import validate_pairs
        if type(payload) is not dict or 'pairs' not in payload or payload.keys() - {'pairs', 'reviewed'}:
            raise StoreError('Supply pairs and an optional reviewed boolean.')
        reviewed = payload.get('reviewed', False)
        return {'pairs': validate_pairs(payload['pairs'], reviewed=reviewed), 'reviewed': reviewed}

    def _require_transfer_integrity(self):
        supported = getattr(self._store, 'supports_transfer_integrity', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'transfer_audit', 'preview_transfer_repair', 'repair_transfers', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for strict two-leg transfers and audited repair. Nothing was changed.')

    def _guard_transfer_integrity(self, workspace, payload, *, history=False):
        """Older adapters may serve ordinary ledgers, never bypass pair rules."""
        inspection = getattr(self._store, 'inspection_scope', None)
        with inspection() if callable(inspection) else nullcontext():
            supported = getattr(self._store, 'supports_transfer_integrity', None)
            if callable(supported):
                try:
                    if supported() is True:
                        return
                except StoreError:
                    pass
            if payload.get('kind') == 'transfer':
                self._require_transfer_integrity()
            categories = getattr(self._store, 'categories', None)
            category_rows = categories(workspace) if callable(categories) else []
            if any(row.get('kind') == 'transfer' for row in category_rows):
                self._require_transfer_integrity()
            transactions = getattr(self._store, 'transactions', None)
            if callable(transactions):
                from whab.domain.review import effective_transfer
                category_map = {row['id']: row for row in category_rows}
                if any(row.get('transferPeerId') or effective_transfer(row, category_map) for row in transactions(workspace)):
                    self._require_transfer_integrity()
            if history:
                preview = getattr(self._store, 'history_preview', None)
                candidate = preview(workspace, payload['action'], target=payload.get('target')) if callable(preview) else None
                if type(candidate) is not dict or type(candidate.get('changes')) is not list:
                    raise StoreError('Update the storage backend to verify transfer history before reversal. Nothing was changed.')
                def has_transfer(value):
                    if isinstance(value, dict):
                        return value.get('kind') == 'transfer' or bool(value.get('transferPeerId') or value.get('isTransfer')) or any(has_transfer(row) for row in value.values())
                    return isinstance(value, list) and any(has_transfer(row) for row in value)
                if has_transfer(candidate['changes']):
                    self._require_transfer_integrity()

    def _require_bulk_transfer_matching(self):
        supported = getattr(self._store, 'supports_bulk_transfer_matching', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'preview_transfer_matches', 'apply_transfer_matches', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for native atomic transfer batches. No pairs were changed.')

    def _require_atomic_bulk(self):
        supported = getattr(self._store, 'supports_atomic_bulk_edits', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'edit_transactions', 'classify_accounts', 'preview_bulk_edits', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for atomic bulk edits with history and durable receipts. No items were changed.')

    @staticmethod
    def _validate_transaction_changes(payload):
        from whab.domain.transaction_changes import validate_transaction_changes
        if type(payload) is not dict or not {'edits', 'creates'} <= payload.keys() or payload.keys() - {'edits', 'creates', 'preserveBalances'}:
            raise StoreError('Transaction changes require edits and creates arrays, with optional preserveBalances.')
        preserve = payload.get('preserveBalances', False)
        edits, creates = validate_transaction_changes(payload['edits'], payload['creates'], preserve_balances=preserve)
        return {'edits': edits, 'creates': creates, 'preserveBalances': preserve}

    def _require_transaction_changes(self):
        supported = getattr(self._store, 'supports_atomic_transaction_changes', None)
        if not callable(supported) or supported() is not True or not all(callable(getattr(self._store, name, None)) for name in (
            'change_transactions', 'preview_transaction_changes', 'history_scope', 'budget_history',
        )):
            raise StoreError('Update the storage backend/authority for atomic transaction edits and creation with history and durable receipts. Nothing was changed.')
        self._require_classified_review()

    def command(
        self, operation: str, workspace: str, payload: dict, *,
        request_id: str, expected_revision: str, history: dict | None = None,
    ) -> dict:
        with self._lock:
            response, replayed = self._command(operation, workspace, payload,
                request_id=request_id, expected_revision=expected_revision, history=history)
            # Native/durable/history scopes have exited. Keep their committed
            # receipt unchanged even when the separately durable file is pending.
            if self._confirm_saved is not None and not self._confirm_saved(replayed):
                raise CommandSavePending(
                    "Command committed to native storage, but saving the portable budget file is pending. "
                    "Retain the exact original request, including its request ID and revision. "
                    "An exact retry can finish the save without repeating the edit.")
            return response

    def _command(
        self, operation: str, workspace: str, payload: dict, *,
        request_id: str, expected_revision: str, history: dict | None = None,
    ) -> tuple[dict, bool]:
        self._workspace(workspace)
        _identifier(request_id)
        _identifier(expected_revision)
        payload = self._validate(operation, payload)
        if operation in {'void_transactions', 'unvoid_transactions'}:
            self._require_transaction_voiding()
        if operation == 'match_transfer':
            self._require_transfer_matching()
            self._require_transfer_integrity()
        if operation in {'match_transfers', 'repair_transfers'}:
            self._require_transfer_integrity()
        if operation == 'match_transfers':
            self._require_bulk_transfer_matching()
        if operation in {'edit_transactions', 'classify_accounts'}:
            self._require_atomic_bulk()
        if operation == 'change_transactions':
            self._require_transaction_changes()
        if operation in {'delete_category', 'delete_category_group'}:
            supported = getattr(self._store, 'supports_category_deletion', None)
            if (not callable(supported) or supported() is not True
                    or not all(callable(getattr(self._store, name, None)) for name in
                               ('delete_category', 'delete_category_group', 'category_tree', 'budget_history', 'history_scope'))):
                raise StoreError('Update the storage plugin to support safe category deletion with audit history.')
        if (operation in {'review_transactions', 'history_apply'} or operation == 'edit_transaction' and {'categoryId', 'reviewed'} & payload.keys()
                or operation == 'edit_transactions' and any({'categoryId', 'reviewed'} & edit.keys() for edit in payload['edits'])):
            self._require_classified_review()
        if operation == 'classify_category' or operation == 'add_category' and 'kind' in payload:
            if payload['kind'] == 'transfer':
                self._require_classified_review()
            self._require_category_classification()
        if operation in {'rename_category', 'classify_category', 'append_transaction_note'} and not all(
            callable(getattr(self._store, name, None)) for name in ('history_scope', 'budget_history')
        ):
            raise StoreError('Update the storage plugin to retain permanent audit history for this edit.')
        if operation == 'rename_category':
            supported = getattr(self._store, 'supports_category_renaming', None)
            if not callable(supported) or supported() is not True or not callable(getattr(self._store, 'rename_category', None)):
                raise StoreError('Update the storage plugin to rename categories with identity and audit history preserved.')
        if operation in {'add_category_group', 'move_category'} and (
            not callable(getattr(self._store, 'category_tree', None))
            or not callable(getattr(self._store, operation, None))
        ):
            raise StoreError('Update the storage plugin to manage category groups and moves.')
        if 'closed' in payload and (operation == 'update_account' or operation == 'add_account' and payload['closed']):
            supported = getattr(self._store, 'supports_account_lifecycle', None)
            if not callable(supported) or supported() is not True:
                raise StoreError('Update the storage plugin to save account lifecycle state.')
        if operation == 'add_account' and (payload.get('balanceUnknown') or payload.get('uniqueName')):
            supported = getattr(self._store, 'supports_manual_account_creation', None)
            if not callable(supported) or supported() is not True:
                raise StoreError('Update the storage plugin/authority to create unknown-balance manual accounts with atomic unique-name validation. No account was created.')
        from whab.domain.attribution import attribution, declared
        info = {**declared(history, payload.get('categoryAgent')), 'operation': operation, 'requestId': request_id,
                **({'action': payload['action'], 'target': payload.get('target')} if operation == 'history_apply' else {})}
        intent = [operation, workspace, payload, expected_revision]
        if history is not None:
            intent.append(history)
        fingerprint = sha256(dumps(
            intent, sort_keys=True,
        ).encode()).hexdigest()
        with self._lock:
            if request_id in self._receipts:
                previous, response, _ = self._receipts[request_id]
                if previous != fingerprint:
                    raise RequestConflict("Request ID already belongs to another command.")
                return deepcopy(response), True
            durable_replay = getattr(self._store, "durable_command_replay", None)
            if operation not in {"categorization", "feature"} and callable(durable_replay):
                replayed = durable_replay(request_id, fingerprint)
                if replayed is not None:
                    return deepcopy(replayed), True
            if expected_revision != self._revision:
                raise RevisionConflict("Budget changed. Refresh before making this change.")
            if operation not in {'feature', 'categorization'}:
                self._guard_opening_balances(workspace, payload, history=operation == 'history_apply')
                self._guard_transfer_integrity(workspace, payload, history=operation == 'history_apply')
                if operation == 'history_apply':
                    self._guard_void_history(workspace, payload)
            response_revision = str(uuid4())
            durable_scope = getattr(self._store, "durable_command_scope", None)
            scope = (durable_scope(request_id, fingerprint, response_revision)
                     if operation not in {"categorization", "feature"} and callable(durable_scope) else nullcontext())
            history_scope = getattr(self._store, 'history_scope', None)
            recorded = history_scope(info) if callable(history_scope) and operation not in {'feature', 'categorization'} else nullcontext()
            if history is not None and not callable(history_scope):
                raise StoreError('Update the storage plugin to record labelled budget history.')
            with scope, recorded, attribution.set(info):
                if operation == 'history_apply':
                    apply = getattr(self._store, 'history_apply', None)
                    if not callable(apply):
                        raise StoreError('Update the storage plugin to use budget history.')
                    data = apply(workspace, payload['action'], payload.get('target'), payload['fingerprint'])
                elif operation == "feature":
                    data = _public(self._feature(workspace, payload, command=True))
                elif operation == "categorization":
                    if self.categorization is not None:
                        data = self.categorization.action(workspace, payload)
                    else:
                        remote = getattr(self._store, "categorize", None)
                        if not callable(remote):
                            raise StoreError("Enable a categorization plugin on the budget host first.")
                        data = remote(workspace, payload)
                elif operation in {'void_transactions', 'unvoid_transactions'}:
                    action = 'void' if operation == 'void_transactions' else 'unvoid'
                    data = _public(self._store.apply_transaction_void(
                        workspace, payload['transactionIds'], action, payload['fingerprint']))
                elif operation == 'match_transfer':
                    data = _public(self._store.apply_transfer_match(workspace, payload['transactionIds'], payload['action'], payload['fingerprint']))
                elif operation == 'match_transfers':
                    data = _public(self._store.apply_transfer_matches(workspace, payload['pairs'], payload['reviewed'], payload['fingerprint']))
                elif operation == 'repair_transfers':
                    data = _public(self._store.repair_transfers(workspace, payload['transactionIds'], payload['fingerprint']))
                elif operation in {"add_account", "add_category", "add_transaction"}:
                    data = getattr(self._store, operation)(workspace, payload)
                elif operation in {"add_category_group", "move_category"}:
                    mutate = getattr(self._store, operation)
                    data = (mutate(workspace, payload["name"]) if operation == "add_category_group"
                            else mutate(workspace, payload["categoryId"], payload["parentId"]))
                elif operation in {'delete_category', 'delete_category_group'}:
                    data = getattr(self._store, operation)(
                        workspace, payload['categoryId'] if operation == 'delete_category' else payload['parentId'])
                elif operation in {'edit_transactions', 'classify_accounts'}:
                    data = _public(getattr(self._store, operation)(workspace, payload['edits']))
                elif operation == 'change_transactions':
                    data = _public(self._store.change_transactions(workspace, payload['edits'], payload['creates'], preserve_balances=payload['preserveBalances']))
                elif operation == "classify_category":
                    data = self._store.classify_category(workspace, payload["categoryId"], payload["kind"])
                elif operation == "rename_category":
                    data = self._store.rename_category(workspace, payload["categoryId"], payload["name"])
                elif operation == "append_transaction_note":
                    transaction = next((row for row in self._store.transactions(workspace) if row['id'] == payload['transactionId']), None)
                    if transaction is None:
                        raise StoreError('Transaction not found.')
                    previous = transaction['note']
                    if type(previous) is not str:
                        raise StoreError('The saved transaction memo is invalid; no text was appended.')
                    note = previous + ('\n' if previous else '') + payload['text']
                    if len(note) > 1000:
                        raise StoreError('Appended memo exceeds the 1000-character limit; no text was appended.')
                    data = self._store.edit_transaction(workspace, payload['transactionId'], note=note)
                elif operation == "update_account":
                    update = getattr(self._store, "update_account", None)
                    if not callable(update):
                        raise StoreError("This storage plugin does not support account classification changes.")
                    data = update(
                        workspace, payload["accountId"],
                        {key: value for key, value in payload.items() if key != "accountId"},
                    )
                elif operation == "edit_transaction":
                    suggestion_id = payload.get("suggestionId")
                    suggestion = None
                    if suggestion_id and self.categorization is not None:
                        suggestion = self.categorization.verify(workspace, payload["transactionId"], suggestion_id)
                        if payload.get("reviewed") is not True:
                            raise StoreError("Review the transaction to accept a category suggestion.")
                        payload.setdefault("categoryId", suggestion["categoryId"])
                    if 'categoryAgent' in payload:
                        supported = getattr(self._store, 'supports_category_agent', None)
                        if not callable(supported) or supported() is not True:
                            raise StoreError('Update the budget storage plugin to save agent category labels.')
                    if payload.keys() & {"accountId", "date", "merchant", "amount", "categoryAgent"}:
                        details = getattr(self._store, "edit_transaction_details", None)
                        if not callable(details):
                            raise StoreError("Update the budget storage plugin to edit transaction details.")
                        data = details(workspace, payload["transactionId"], {
                            key: value for key, value in payload.items() if key not in {"transactionId", "suggestionId"}
                        })
                    else:
                        data = self._store.edit_transaction(
                            workspace, payload["transactionId"],
                            category_id=payload.get("categoryId", UNSET), reviewed=payload.get("reviewed"),
                            **({"note": payload["note"]} if "note" in payload else {}),
                            **({"suggestion_id": suggestion_id} if suggestion_id and self.categorization is None else {}),
                        )
                    if suggestion is not None:
                        self.categorization.accepted(workspace, payload["transactionId"], suggestion, payload["categoryId"])
                elif operation == "review_transactions":
                    review = getattr(self._store, "review_transactions", None)
                    if not callable(review):
                        raise StoreError("This storage plugin does not support bulk review.")
                    review(workspace, tuple(payload["transactionIds"]), payload["reviewed"])
                    data = None
                elif operation == "assign_next_month":
                    assign_next = getattr(self._store, "assign_next_month", None)
                    if not callable(assign_next):
                        raise StoreError("This storage plugin does not support next-month funding.")
                    data = assign_next(
                        workspace, payload["month"], payload["currency"], payload["assigned"],
                    )
                elif operation == "set_rollover_mode":
                    set_mode = getattr(self._store, "set_rollover_mode", None)
                    if not callable(set_mode):
                        raise StoreError("This storage plugin does not support monthly rollover settings.")
                    data = set_mode(workspace, payload["month"], payload["currency"], payload["mode"])
                else:
                    data = self._store.assign(
                        workspace, payload["categoryId"], payload["month"], payload["assigned"],
                    )
                self._revision = response_revision
                response = {"revision": self._revision, "data": data}
                self._receipts[request_id] = (fingerprint, deepcopy(response), expected_revision)
                if len(self._receipts) > 1024:
                    self._receipts.popitem(last=False)
                if self._on_commit is not None:
                    self._on_commit()
                return response, False

    def accounts(self, workspace):
        return self.query("accounts", workspace)["data"]

    def categories(self, workspace):
        return self.query("categories", workspace)["data"]

    def transactions(self, workspace, month=None):
        return self.query("transactions", workspace, month)["data"]

    def workspace(self, workspace, month=None):
        return self.query("workspace", workspace, month)["data"]

    def account_overview(self, workspace, month, currency):
        """Read account metadata without envelope histories when storage supports it."""
        self._workspace(workspace)
        _month(month)
        currency = currency_code(currency)
        with self._lock:
            read = getattr(self._store, "account_overview", None)
            data = _public(read(workspace, month, currency) if callable(read)
                           else self._store.workspace(workspace, month))
            accounts = data["accounts"]
            categories = data["categories"]
            currencies = sorted({"USD", currency, *(
                row.get("currency", "USD") for row in accounts + categories
            )})
            accounts = [row for row in accounts if row.get("currency", "USD") == currency]
            categories = [row for row in categories if row.get("currency", "USD") == currency]
            selected = {row["id"] for row in accounts}
            to_review = data["toReview"] if callable(read) else sum(
                row["accountId"] in selected and not row["pending"] and not row["reviewed"]
                for row in data["transactions"]
            )
            if type(to_review) is not int or to_review < 0:
                raise StoreError("Storage returned an invalid account review count.")
            return {
                "currency": currency, "currencyMinorUnits": currency_minor_units(currency),
                "currencies": currencies, "accounts": accounts, "categories": categories,
                "categoryGroups": category_tree(categories), "transactions": [], "budget": [],
                "periods": [], "summary": {"spent": 0}, "accountSummary": account_summary(accounts),
                "toReview": to_review,
            }

    def category_report_metadata(self, workspace, month, currency, tag_selection):
        """Read only By category navigation inputs when the backend supports them."""
        from whab.domain.budget import select_currency
        from whab.services.transaction_tags import Selection

        self._workspace(workspace)
        _month(month)
        currency_code(currency)
        with self._lock:
            read = getattr(self._store, "category_report_metadata", None)
            if not callable(read):
                return None
            if tag_selection is not None and (not isinstance(tag_selection, Selection) or len(tag_selection.ids) > 30_000):
                return None
            tags = tag_selection.wire() if tag_selection is not None else None
            data = _public(read(workspace, month, currency, tags))
            try:
                count = data["toReview"]
                if ((data["workspace"], data["month"], data["currency"]) != (workspace, month, currency)
                        or type(count) is not int or count < 0):
                    raise ValueError
                return select_currency({
                    "month": month, "accounts": data["accounts"], "categories": data["categories"],
                    "categoryGroups": data["categoryGroups"], "currencies": data["currencies"], "toReview": count,
                    "transactions": [], "periods": [], "budget": [], "summary": {}, "trend": [],
                }, currency)
            except (KeyError, TypeError, ValueError, AttributeError):
                raise StoreError("Storage returned invalid category report metadata.") from None

    def _register_selection(self, workspace, month, currency, account_id, account_ids, start_date, end_date):
        self._workspace(workspace)
        if month is not None:
            _month(month)
        currency_code(currency)
        if account_id is not None:
            _identifier(account_id)
        if account_ids is not None:
            if type(account_ids) not in (list, tuple) or len(account_ids) > MAX_REGISTER_ACCOUNTS:
                raise StoreError("Invalid account selection.")
            for identifier in account_ids:
                _identifier(identifier)
            account_ids = tuple(dict.fromkeys(account_ids))
        for value in (start_date, end_date):
            if value is not None:
                validate_date(value)
        if start_date is not None and end_date is not None and start_date > end_date:
            raise StoreError("Start date must not be after end date.")
        return account_ids

    def _bounded_scope(self, workspace, month, currency, account_id, account_ids, start_date, end_date):
        selected = account_ids
        if selected is None and account_id is not None:
            known = self._store.accounts(workspace)
            selected = (account_id,) if any(
                row["id"] == account_id and row.get("currency", "USD") == currency for row in known
            ) else None
        if month is not None:
            year, number = map(int, month.split("-"))
            first, last = month + "-01", f"{month}-{monthrange(year, number)[1]:02d}"
            start_date = max(first, start_date) if start_date is not None else first
            end_date = min(last, end_date) if end_date is not None else last
        return start_date, end_date, selected

    def transaction_payees(
        self, workspace, month, currency, account_id=None, *, account_ids=None, start_date=None, end_date=None,
    ) -> list[str]:
        """The picker spans the entire account/date selection, independent of page filters."""
        with self._lock:
            read = getattr(self._store, "transaction_payees", None)
            if callable(read):
                account_ids = self._register_selection(
                    workspace, month, currency, account_id, account_ids, start_date, end_date,
                )
                start, end, selected = self._bounded_scope(
                    workspace, month, currency, account_id, account_ids, start_date, end_date,
                )
                if selected == () or start and end and start > end:
                    return []
                names = read(workspace, start, end, currency, selected)
                if type(names) is not list or any(type(name) is not str for name in names):
                    raise StoreError("Storage returned invalid transaction payees.")
            else:
                register = self.transaction_register(
                    workspace, month, currency, account_id, account_ids=account_ids,
                    start_date=start_date, end_date=end_date,
                )
                names = [row["merchant"] for row in register["transactions"]]
            return sorted(set(names), key=lambda name: (name.casefold(), name))

    def transaction_register(
        self, workspace: str, month: str | None, currency: str, account_id: str | None = None,
        *, account_ids: list[str] | tuple[str, ...] | None = None,
        start_date: str | None = None, end_date: str | None = None,
    ) -> dict:
        """Read a scoped register without calculating unrelated envelope histories.

        Optional backend row selection avoids loading other accounts' histories.
        Existing backends retain compatibility through their public read methods.
        Every read remains serialized with commands; no financial page cache is used.
        """
        account_ids = self._register_selection(workspace, month, currency, account_id, account_ids, start_date, end_date)
        with self._lock:
            read = getattr(self._store, "transaction_register", None)
            filtered_read = getattr(self._store, "transaction_register_filtered", None)
            if callable(filtered_read) and (account_ids is not None or start_date is not None or end_date is not None):
                selected = account_ids
                if account_ids is None and account_id is not None:
                    known = self._store.accounts(workspace)
                    selected = (account_id,) if any(
                        row["id"] == account_id and row.get("currency", "USD") == currency for row in known
                    ) else None
                data = filtered_read(workspace, start_date, end_date, currency, selected)
            elif callable(read):
                data = read(workspace, month, currency, account_id if account_ids is None else None)
            else:
                data = {
                    "accounts": self._store.accounts(workspace),
                    "categories": self._store.categories(workspace),
                    "transactions": self._store.transactions(workspace, month),
                }
            accounts = _public(data["accounts"])
            categories = _public(data["categories"])
            currencies = sorted({"USD", currency, *(
                row.get("currency", "USD") for row in accounts + categories
            )})
            accounts = [row for row in accounts if row.get("currency", "USD") == currency]
            categories = [row for row in categories if row.get("currency", "USD") == currency]
            available_account_ids = {row["id"] for row in accounts}
            if account_id not in available_account_ids:
                account_id = None
            transactions = [
                row for row in _public(data["transactions"])
                if row["accountId"] in available_account_ids
                and (account_ids is None or row["accountId"] in account_ids)
                and (account_ids is not None or account_id is None or row["accountId"] == account_id)
                and (month is None or row["date"].startswith(month))
                and (start_date is None or row["date"] >= start_date)
                and (end_date is None or row["date"] <= end_date)
            ]
            return {
                "currency": currency, "currencyMinorUnits": currency_minor_units(currency),
                "currencies": currencies, "accounts": accounts, "categories": categories,
                "categoryGroups": category_tree(categories), "transactions": transactions,
            }

    def transaction_page(
        self, workspace, month, currency, account_id=None, *, account_ids=None,
        start_date=None, end_date=None, search="", review="all", page=1, page_size=100, sort=(), tag_selection=None,
        columns=None, tag_index=None,
    ) -> dict:
        """Tag each bounded register read with the same locked ledger revision."""
        with self._lock:
            data = self._transaction_page(
                workspace, month, currency, account_id, account_ids=account_ids,
                start_date=start_date, end_date=end_date, search=search, review=review,
                page=page, page_size=page_size, sort=sort, tag_selection=tag_selection,
                columns=columns, tag_index=tag_index,
            )
            return {**data, "transactionPage": {**data["transactionPage"], "revision": self._revision}}

    def insight_spending(self, workspace, start_month, end_month, currency, *,
                         account_ids=(), category_ids=(), group_ids=(), include_contributors=False,
                         include_off_budget=False, tag_selection=None, date_bounds=None, on_expense=None, on_activity=None):
        """Stream scoped activity before category filtering and net expenses after it in the same read."""
        rows, _ = self._insight_spending(workspace, start_month, end_month, currency, account_ids=account_ids,
                                         category_ids=category_ids, group_ids=group_ids, include_contributors=include_contributors,
                                         include_off_budget=include_off_budget, tag_selection=tag_selection,
                                         date_bounds=date_bounds, on_expense=on_expense, on_activity=on_activity)
        return rows

    def insight_daily_spending(self, workspace, months, currency, through_date, *, account_ids=(), category_ids=(),
                              match_none=False, tag_selection=None):
        """Read only the requested months under one lock and one shared register limit."""
        from whab.plugins.sdk import MAX_INSIGHT_MONTHS, _insight_month

        validate_date(through_date)
        if type(months) not in (tuple, list) or not 1 <= len(months) <= MAX_INSIGHT_MONTHS + 1:
            raise StoreError("Choose a focus month and up to 24 comparison months.")
        for month in months:
            _insight_month(month)
            if month > through_date[:7]:
                raise StoreError("Choose an observed month.")
        windows = []
        for month in sorted(set(months)):
            if windows and shift_month(windows[-1][-1], 1) == month and len(windows[-1]) < MAX_INSIGHT_MONTHS:
                windows[-1].append(month)
            else:
                windows.append([month])
        remaining = 30_000
        result = {}
        with self._lock:
            for window in windows:
                rows, remaining = self._insight_spending(
                    workspace, window[0], window[-1], currency, account_ids=account_ids, category_ids=category_ids,
                    through_date=through_date, remaining=remaining, match_none=match_none, tag_selection=tag_selection,
                )
                result.update((row.month, row) for row in rows)
        return result

    def _insight_spending(self, workspace, start_month, end_month, currency, *, account_ids=(), category_ids=(),
                          group_ids=(), include_contributors=False, through_date=None, remaining=30_000,
                          match_none=False, include_off_budget=False, tag_selection=None, date_bounds=None, on_expense=None, on_activity=None):
        from whab.domain.accounts import is_on_budget
        from whab.domain.budget import posted_expense_amount
        from whab.domain.categories import category_group_id
        from whab.plugins.sdk import (
            MAX_CONTRIBUTOR_PAYEE,
            MAX_INSIGHT_CONTRIBUTORS,
            MAX_INSIGHT_MONTHS,
            DailySpendingMonth,
            SpendingCategory,
            SpendingContributor,
            SpendingMonth,
        )
        from whab.services.spending_totals import read_spending_totals

        self._workspace(workspace)
        _month(start_month)
        _month(end_month)
        currency = currency_code(currency)
        def selection(values, *, allow_uncategorized=False):
            if type(values) not in (tuple, list):
                raise StoreError("Invalid spending filter selection.")
            for value in values:
                if value is not None or not allow_uncategorized:
                    _identifier(value)
            return tuple(dict.fromkeys(values))

        account_ids = selection(account_ids) or None
        selected_accounts = set(account_ids or ())
        # A compact exclusion link may resolve to more IDs than a register page accepts.
        # Keep the full membership check in collect(), even for a bounded unfiltered read.
        read_accounts = None if (through_date or include_off_budget) and len(selected_accounts) > MAX_REGISTER_ACCOUNTS else account_ids
        category_ids = set(selection(category_ids, allow_uncategorized=True))
        group_ids = set(selection(group_ids))
        limit = MAX_REPORT_MONTHS if date_bounds else MAX_INSIGHT_MONTHS
        months = tuple(month for offset in range(limit)
                       if (month := shift_month(start_month, offset)) <= end_month)
        if not months or months[-1] != end_month:
            raise StoreError(f"Choose up to {limit} consecutive months.")
        def dates(first, last):
            year, number = map(int, last.split("-"))
            return {"start_date": first + "-01", "end_date": f"{last}-{monthrange(year, number)[1]:02d}"}

        bounds = dates(start_month, end_month)
        if date_bounds:
            start_date, end_date = date_bounds
            validate_date(start_date)
            validate_date(end_date)
            if start_date[:7] != start_month or end_date[:7] != end_month or start_date > end_date:
                raise StoreError("Invalid report dates.")
            bounds.update(start_date=start_date, end_date=end_date)
        if through_date:
            bounds["end_date"] = min(bounds["end_date"], through_date)
        totals = {month: defaultdict(int) for month in months}
        contributors = {month: defaultdict(list) for month in months}
        days = {}
        if through_date:
            for month in months:
                last_day = int(through_date[8:]) if month == through_date[:7] else monthrange(int(month[:4]), int(month[5:]))[1]
                days[month] = [0] * last_day
            if match_none:
                return tuple(DailySpendingMonth(month, tuple(values)) for month, values in days.items()), remaining
        seen_ids = set()

        def dimensions(eligible, categories):
            if not selected_accounts <= eligible:
                raise StoreError("A spending account is unavailable for this budget and currency.")
            eligible = selected_accounts or eligible
            kinds = {row["id"]: row.get("kind", "expense") for row in categories}
            if any(identifier is not None and kinds.get(identifier) != "expense" for identifier in category_ids):
                raise StoreError("A spending category is unavailable for this budget and currency.")
            group_by_category = {}
            if group_ids:
                group_by_category = {
                    category["id"]: category.get("parentId") or category_group_id(category["group"])
                    for category in categories
                    if category.get("kind", "expense") == "expense"
                }
                if not group_ids.issubset(group_by_category.values()):
                    raise StoreError("A spending category group is unavailable for this budget and currency.")
            return eligible, kinds, group_by_category

        def selected_category(identifier, parents):
            return ((not category_ids or identifier in category_ids)
                    and (not group_ids or parents.get(identifier) in group_ids))

        def consume(count):
            nonlocal remaining
            remaining -= count
            if remaining < 0:
                raise InsightRangeTooLarge("More than 30,000 transactions in this range. Choose fewer months.")

        def collect(data):
            consume(len(data["transactions"]))
            eligible, kinds, group_by_category = dimensions(
                {row["id"] for row in data["accounts"] if include_off_budget or is_on_budget(row)}, data["categories"],
            )
            for row in data["transactions"]:
                if row["id"] in seen_ids:
                    raise StoreError("Transaction data changed while reading the report. Refresh Insights.")
                seen_ids.add(row["id"])
                # Legacy backends return whole months even for a partial first or last month.
                if date_bounds and not bounds["start_date"] <= row["date"] <= bounds["end_date"]:
                    continue
                if tag_selection is not None and not tag_selection.matches(row):
                    continue
                if row["accountId"] not in eligible:
                    continue
                if on_activity is not None:
                    on_activity(row)
                identifier = row["categoryId"]
                if not selected_category(identifier, group_by_category):
                    continue
                amount = posted_expense_amount(row, kinds.get(identifier, "expense"))
                if not amount:
                    continue
                month = row["date"][:7]
                if through_date:
                    if row["date"] <= through_date:
                        days[month][int(row["date"][8:]) - 1] += amount
                    continue
                totals[month][identifier] += amount
                if on_expense is not None:
                    on_expense(row, amount)
                if include_contributors:
                    account_id = row["accountId"]
                    payee = row["merchant"]
                    if len(payee) > MAX_CONTRIBUTOR_PAYEE:
                        payee = payee[:MAX_CONTRIBUTOR_PAYEE - 1] + "…"
                    order = (-abs(amount), account_id, payee, amount, row["id"])
                    bucket = contributors[month][identifier]
                    if len(bucket) < MAX_INSIGHT_CONTRIBUTORS or order < bucket[-1][0]:
                        candidate = SpendingContributor(identifier, account_id, payee, amount)
                        insort(bucket, (order, candidate), key=lambda item: item[0])
                        del bucket[MAX_INSIGHT_CONTRIBUTORS:]

        with self._lock:
            # By category requests exact dates and has no per-entry consumer.
            # Keep oversized account sets on the original broader guard scope.
            compact = None
            if (date_bounds and include_off_budget and not through_date and not include_contributors
                    and on_expense is None and on_activity is None and len(selected_accounts) <= MAX_REGISTER_ACCOUNTS):
                compact = read_spending_totals(
                    self._store, workspace, bounds, currency, read_accounts, tag_selection, totals, remaining,
                )
            if compact is not None:
                consume(compact["total"])
                _, _, parents = dimensions(set(compact["accountIds"]), compact["categories"])
                for month, identifier, value in compact["amounts"]:
                    if selected_category(identifier, parents):
                        totals[month][identifier] = value
            elif callable(getattr(self._store, "transaction_register_page", None)):
                size = 1000
                first = self._transaction_page(workspace, None, currency, account_ids=read_accounts, page_size=size, **bounds)
                window = first["transactionPage"]
                if window["total"] > remaining:
                    raise InsightRangeTooLarge("More than 30,000 transactions in this range. Choose fewer months.")
                collect(first)
                for page in range(2, window["pages"] + 1):
                    data = self._transaction_page(workspace, None, currency, account_ids=read_accounts,
                                                  page=page, page_size=size, **bounds)
                    if data["transactionPage"]["page"] != page or data["transactionPage"]["total"] != window["total"]:
                        raise StoreError("Transaction data changed while reading the report. Refresh Insights.")
                    collect(data)
            else:
                for month in months:
                    scope = {"account_ids": read_accounts, **dates(month, month)} if read_accounts else {}
                    collect(self.transaction_register(workspace, month, currency, **scope))
        if through_date:
            return tuple(DailySpendingMonth(month, tuple(values)) for month, values in days.items()), remaining
        return tuple(SpendingMonth(
            month, amounts.get(None, 0),
            tuple(SpendingCategory(identifier, amount) for identifier, amount in amounts.items()
                  if identifier is not None and amount),
            tuple(row for bucket in contributors[month].values() for _, row in bucket),
        ) for month, amounts in totals.items()), remaining

    def _transaction_page(
        self, workspace, month, currency, account_id=None, *, account_ids=None,
        start_date=None, end_date=None, search="", review="all", page=1, page_size=100, sort=(), tag_selection=None,
        columns=None, tag_index=None,
    ) -> dict:
        """Read one public register page, preserving legacy storage compatibility."""
        account_ids = self._register_selection(workspace, month, currency, account_id, account_ids, start_date, end_date)
        if type(search) is not str or len(search) > 2000:
            raise StoreError("Transaction search must be text of at most 2000 characters.")
        if type(review) is not str or review not in {"all", "needs-review", "reviewed"}:
            raise StoreError("Invalid transaction review filter.")
        if type(page) is not int or page < 1:
            raise StoreError("Transaction page must be a positive integer.")
        if type(page_size) is not int or not 1 <= page_size <= 1000:
            raise StoreError("Transaction page size must be an integer between 1 and 1000.")
        from whab.services.register_sort import normalize_sort, sort_transactions

        ordering = normalize_sort(sort)
        query = search.strip().casefold()

        def matches(row):
            return (
                (tag_selection is None or tag_selection.matches(row))
                and (not query or query in f"{row['merchant']} {row['note']}".casefold())
                and (review != "needs-review" or not row["reviewed"])
                and (review != "reviewed" or row["reviewed"])
            )

        def metadata(total, count, to_review):
            pages = max(1, (count + page_size - 1) // page_size)
            current = min(page, pages)
            offset = (current - 1) * page_size
            return {
                "total": total, "count": count, "page": current, "pages": pages,
                "start": offset + 1 if count else 0,
                "end": min(offset + page_size, count), "toReview": to_review,
            }

        advanced = bool(ordering) or columns is not None
        read = getattr(self._store, "transaction_register_query" if advanced else "transaction_register_page", None)
        index = None
        if any(field == "tags" for field, _ in ordering):
            index = tag_index or (self.tags.index(workspace) if self.tags else None)
        if not callable(read) or (
                not advanced and tag_selection is not None and not callable(getattr(self._store, "transaction_tag_rows", None))):
            data = self.transaction_register(
                workspace, month, currency, account_id, account_ids=account_ids,
                start_date=start_date, end_date=end_date,
            )
            scoped = data["transactions"]
            candidates = columns.select(scoped, data["categories"]) if columns else scoped
            rows = [row for row in candidates if matches(row)]
            if index:
                index.annotate(rows)
            rows = sort_transactions(rows, data["accounts"], data["categories"], ordering)
            to_review = sum(not row["reviewed"] and not row["pending"] for row in scoped)
            window = metadata(len(scoped), len(rows), to_review)
            offset = window["start"] - 1 if rows else 0
            return {
                **data, "transactions": rows[offset:offset + page_size],
                "transactionPage": window, "toReview": to_review,
            }

        start_date, end_date, selected = self._bounded_scope(
            workspace, month, currency, account_id, account_ids, start_date, end_date,
        )
        args = (workspace, start_date, end_date, currency, selected, search, review, page, page_size)
        selection = tag_selection.wire() if tag_selection is not None else None
        if advanced:
            data = _public(read(*args, {
                "sort": ordering, "columns": columns.wire() if columns else None,
                "tagSelection": selection, "tagRanks": index.sort_ranks(tag_selection) if index else {},
            }))
        else:
            data = _public(read(*args, **({"tag_selection": selection} if selection is not None else {})))
        try:
            accounts = data["accounts"]
            categories = data["categories"]
            currencies = sorted({"USD", currency, *(
                row.get("currency", "USD") for row in accounts + categories
            )})
            accounts = [row for row in accounts if row.get("currency", "USD") == currency]
            categories = [row for row in categories if row.get("currency", "USD") == currency]
            available = {row["id"] for row in accounts}
            counts = data["transactionPage"]
            if not all(type(counts[key]) is int and counts[key] >= 0 for key in (
                "total", "count", "toReview", "page", "pages", "start", "end",
            )) or counts["count"] > counts["total"] or counts["toReview"] > counts["total"]:
                raise ValueError
            if columns is None and tag_selection is None and not query and review == "all" and counts["count"] != counts["total"]:
                raise ValueError
            empty_scope = (
                not available or selected is not None and not available.intersection(selected)
                or start_date is not None and end_date is not None and start_date > end_date
            )
            if empty_scope and counts["total"]:
                raise ValueError
            window = metadata(counts["total"], counts["count"], counts["toReview"])
            if any(counts[key] != value for key, value in window.items()):
                raise ValueError
            rows = data["transactions"]
            expected = window["end"] - window["start"] + 1 if counts["count"] else 0
            if type(rows) is not list or len(rows) != expected:
                raise ValueError
            for row in rows:
                _identifier(row["id"])
                validate_date(row["date"])
                if (
                    row["accountId"] not in available
                    or selected is not None and row["accountId"] not in selected
                    or row.get("currency", currency) != currency or row.get("deleted")
                    or start_date is not None and row["date"] < start_date
                    or end_date is not None and row["date"] > end_date
                    or type(row["merchant"]) is not str or type(row["note"]) is not str
                    or type(row["pending"]) is not bool or type(row["reviewed"]) is not bool
                    or not matches(row)
                ):
                    raise ValueError
            if len({row["id"] for row in rows}) != len(rows):
                raise ValueError
            if columns and len(columns.select(rows, categories)) != len(rows):
                raise ValueError
            if index:
                index.annotate(rows)
            ordered = sort_transactions(rows, accounts, categories, ordering)
            if advanced and rows != ordered:
                raise ValueError
            rows = ordered
        except (KeyError, TypeError, ValueError):
            raise StoreError("Storage returned an invalid transaction page.") from None
        return {
            "currency": currency, "currencyMinorUnits": currency_minor_units(currency),
            "currencies": currencies, "accounts": accounts, "categories": categories,
            "categoryGroups": category_tree(categories), "transactions": rows,
            "transactionPage": window, "toReview": window["toReview"],
        }

    def planner(self, workspace: str, month: str, count: int, currency: str) -> dict:
        """Read the same consecutive projections, without transporting register rows."""
        from whab.domain.budget import planner_projection

        self._workspace(workspace)
        count = _period_count(month, count)
        currency = currency_code(currency)
        with self._lock:
            compact = getattr(self._store, "budget_planner", None)
            if callable(compact) and callable(getattr(self._store, "workspace_periods", None)):
                return _public(compact(workspace, month, count, currency))
        return planner_projection(self.workspace_periods(workspace, month, count), currency)

    def workspace_periods(self, workspace: str, month: str, count: int) -> list[dict]:
        """Read consecutive core projections under the budget's shared command lock.

        Backends retain the single-month workspace contract. Each projection
        therefore uses the same financial rules for local and remote storage.
        """
        self._workspace(workspace)
        count = _period_count(month, count)
        with self._lock:
            read = getattr(self._store, "workspace_periods", None)
            if callable(read):
                return _public(read(workspace, month, count))
            return [
                _public(self._store.workspace(workspace, shift_month(month, offset)))
                for offset in range(count)
            ]

    def _local_command(self, operation, workspace, payload):
        with self._lock:
            return self.command(
                operation, workspace, payload, request_id=str(uuid4()),
                expected_revision=self._revision,
            )["data"]

    def add_account(self, workspace, account):
        return self._local_command("add_account", workspace, account)

    def update_account(self, workspace, account_id, changes):
        return self._local_command("update_account", workspace, {**changes, "accountId": account_id})

    def account_settings(self, workspace, account_id):
        """Return one public account and a history-aware currency edit capability."""
        self._workspace(workspace)
        _identifier(account_id)
        with self._lock:
            read = getattr(self._store, "account_settings", None)
            if callable(read):
                result = _public(read(workspace, account_id))
                account = result["account"]
                editable = result.get("currencyEditable") is True
            else:
                if callable(getattr(self._store, "export_budget", None)):
                    snapshot = self.query("portable", workspace)["data"]
                else:
                    # Missing proof of empty history never enables currency edits.
                    snapshot = {"accounts": self.accounts(workspace), "transactions": None}
                account = next((row for row in snapshot["accounts"] if row["id"] == account_id), None)
                editable = snapshot["transactions"] is not None and not any(
                    row["accountId"] == account_id for row in snapshot["transactions"]
                )
            if account is None or account.get("id") != account_id:
                raise StoreError("Account not found.")
            account = {key: value for key, value in account.items()
                       if key in ACCOUNT_FIELDS | {"bankWebsite", "nameOverridden", "closed"}}
            return {"account": account, "currencyEditable": editable}

    def add_category(self, workspace, category):
        return self._local_command("add_category", workspace, category)

    def add_transaction(self, workspace, transaction, source="manual", *, request_id=None):
        if source != "manual":
            raise StoreError("Public commands only create manual transactions.")
        if request_id is None:
            return self._local_command("add_transaction", workspace, transaction)
        self._workspace(workspace)
        _identifier(request_id)
        with self._lock:
            previous = self._receipts.get(request_id)
            revision = previous[2] if previous is not None else self._revision
            return self.command("add_transaction", workspace, transaction,
                                request_id=request_id, expected_revision=revision)["data"]

    def category_suggestions(self, workspace, transactions=None):
        self._workspace(workspace)
        if self.categorization is not None:
            return self.categorization.suggestions(workspace, transactions)
        remote = getattr(self._store, "category_suggestions", None)
        return remote(workspace) if callable(remote) else {}

    def categorize(self, workspace, payload):
        return self._local_command("categorization", workspace, payload)

    def edit_transaction(self, workspace, transaction_id, category_id=UNSET, reviewed=None, note=UNSET, suggestion_id=None, details=None, category_agent=UNSET):
        payload = {"transactionId": transaction_id}
        if suggestion_id is not None:
            payload["suggestionId"] = suggestion_id
        if category_id is not UNSET:
            payload["categoryId"] = category_id
        if category_agent is not UNSET:
            payload['categoryAgent'] = category_agent
        if reviewed is not None:
            payload["reviewed"] = reviewed
        if note is not UNSET:
            payload["note"] = note
        if details is not None:
            if type(details) is not dict or details.keys() - {"accountId", "date", "merchant", "amount"}:
                raise StoreError("Invalid transaction detail fields.")
            payload.update(details)
        return self._local_command("edit_transaction", workspace, payload)

    def review_transactions(self, workspace, transaction_ids, reviewed, *, request_id=None):
        """Apply a local review intent, retaining exact replay while its receipt exists.

        Local callers need no revision preflight. Evicted receipts and process
        restarts permit reapplying the boolean set; remote commands still require
        their explicit original revision.
        """
        payload = {"transactionIds": transaction_ids, "reviewed": reviewed}
        if request_id is None:
            return self._local_command("review_transactions", workspace, payload)
        self._workspace(workspace)
        _identifier(request_id)
        with self._lock:
            previous = self._receipts.get(request_id)
            revision = previous[2] if previous is not None else self._revision
            return self.command(
                "review_transactions", workspace, payload,
                request_id=request_id, expected_revision=revision,
            )["data"]

    def assign(self, workspace, category_id, month, assigned):
        return self._local_command("assign", workspace, {
            "categoryId": category_id, "month": month, "assigned": assigned,
        })

    def assign_next_month(self, workspace, month, currency, assigned):
        return self._local_command("assign_next_month", workspace, {
            "month": month, "currency": currency, "assigned": assigned,
        })

    def set_rollover_mode(self, workspace, month, currency, mode):
        return self._local_command("set_rollover_mode", workspace, {
            "month": month, "currency": currency, "mode": mode,
        })
