"""Public plugin API v1: immutable, scoped data and structured text outputs."""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Protocol, TypeAlias
from urllib.parse import urlsplit

from whab.domain.accounts import is_on_budget
from whab.domain.categories import category_group_id, validate_child_category
from whab.domain.file_imports import WorkspaceImport
from whab.domain.imports import ImportedAccount, SyncChanges
from whab.domain.money import MAX_SAFE_INTEGER, currency_code
from whab.domain.transactions import UNSET

from .bank_adapter import BankAdapter as BankAdapter
from .bank_adapter import BankContinuationService as BankContinuationService
from .bank_adapter import BankContinuationStatus as BankContinuationStatus
from .bank_adapter import BankLinkReady as BankLinkReady
from .bank_adapter import BankProvider as BankProvider
from .bank_adapter import BankProviderContext as BankProviderContext
from .bank_adapter import ProviderFailure as ProviderFailure
from .bank_adapter import ProviderWebhook as ProviderWebhook
from .contracts import Capability, PluginContract, Requirement
from .interface_adapter import RemoteLedgerInterface
from .remote_client_adapter import RemoteLedgerClient, client_record
from .storage_replica import (
    ReplicaWatermark as ReplicaWatermark,
)
from .storage_replica import (
    StorageReplica as StorageReplica,
)
from .storage_transfer import (
    CommitEvidence as CommitEvidence,
)
from .storage_transfer import (
    LocalTransferSnapshot as LocalTransferSnapshot,
)
from .storage_transfer import (
    LocalTransferStorage as LocalTransferStorage,
)
from .storage_transfer import (
    OperationReceipt as OperationReceipt,
)
from .storage_transfer import (
    OperationResult as OperationResult,
)
from .storage_transfer import (
    StorageAuthority as StorageAuthority,
)
from .storage_transfer import (
    StorageCommands as StorageCommands,
)
from .storage_transfer import (
    StorageOperation as StorageOperation,
)
from .storage_transfer import (
    TransferPreview as TransferPreview,
)

API_VERSION = 1
ENTRYPOINT_GROUP = "whab.plugins"
_PLUGIN_NAME = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*\Z")


def _text(value: object, label: str, *, limit: int = 2000, empty: bool = True) -> None:
    # Exact primitives reject HTML-aware subclasses and mutable/custom payload objects.
    if type(value) is not str or len(value) > limit or (not empty and not value):
        raise ValueError(f"{label} must be plain text within the documented length limit.")


def _integer(value: object, label: str) -> None:
    if type(value) is not int:
        raise ValueError(f"{label} must be integer currency minor units.")


def _boolean(value: object, label: str) -> None:
    if type(value) is not bool:
        raise ValueError(f"{label} must be a boolean.")


def _identifier(value: object, label: str) -> None:
    _text(value, label, limit=200, empty=False)


def valid_plugin_name(value: object) -> bool:
    return type(value) is str and len(value) <= 64 and _PLUGIN_NAME.fullmatch(value) is not None


def valid_merchant_logo_key(value: object) -> bool:
    return (
        type(value) is str
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,199}", value) is not None
    )


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    id: str
    name: str
    type: str
    subtype: str
    balance_cents: int
    balance_unknown: bool = False
    stale: bool = False
    on_budget: bool | None = None
    closed: bool = False

    def __post_init__(self) -> None:
        _identifier(self.id, "Account ID")
        _text(self.name, "Account name")
        _text(self.type, "Account type", limit=100)
        _text(self.subtype, "Account subtype", limit=100)
        _integer(self.balance_cents, "Account balance")
        _boolean(self.balance_unknown, "Unknown balance")
        _boolean(self.stale, "Stale balance")
        _boolean(self.closed, "Account lifecycle")
        if self.on_budget is None:
            object.__setattr__(self, "on_budget", is_on_budget({"type": self.type}))
        _boolean(self.on_budget, "Account budget scope")


@dataclass(frozen=True, slots=True)
class CategorySnapshot:
    id: str
    name: str
    group: str
    assigned_cents: int
    activity_cents: int
    available_cents: int
    kind: str = "expense"

    @property
    def parent_id(self) -> str:
        return category_group_id(self.group)

    def __post_init__(self) -> None:
        _identifier(self.id, "Category ID")
        _text(self.name, "Category name")
        _text(self.group, "Category group")
        _integer(self.assigned_cents, "Category assignment")
        _integer(self.activity_cents, "Category activity")
        _integer(self.available_cents, "Category availability")
        validate_child_category({"id": self.id, "name": self.name, "group": self.group, "target": 0, "kind": self.kind})


@dataclass(frozen=True, slots=True)
class TransactionSnapshot:
    id: str
    date: str
    payee: str
    amount_cents: int
    account_id: str
    category_id: str | None
    pending: bool = False
    is_transfer: bool = False
    reviewed: bool = False

    def __post_init__(self) -> None:
        _identifier(self.id, "Transaction ID")
        _identifier(self.account_id, "Transaction account ID")
        if self.category_id is not None:
            _identifier(self.category_id, "Transaction category ID")
        _text(self.date, "Transaction date", limit=10, empty=False)
        try:
            parsed = date.fromisoformat(self.date)
        except ValueError:
            raise ValueError("Transaction date must be a valid YYYY-MM-DD date.") from None
        if parsed.isoformat() != self.date:
            raise ValueError("Transaction date must use YYYY-MM-DD.")
        _text(self.payee, "Transaction payee")
        _integer(self.amount_cents, "Transaction amount")
        _boolean(self.pending, "Pending transaction")
        _boolean(self.is_transfer, "Transfer transaction")
        _boolean(self.reviewed, "Reviewed transaction")


def _records(value: object, record_type: type, label: str) -> None:
    if type(value) is not tuple or any(type(row) is not record_type for row in value):
        raise ValueError(f"{label} must be a tuple of the documented snapshot records.")
    ids = [row.id for row in value]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{label} must have unique IDs.")


MAX_INSIGHT_MONTHS = 24
MAX_CHART_SERIES = 100
MAX_INSIGHT_CONTRIBUTORS = 5
MAX_CONTRIBUTOR_PAYEE = 200


def _insight_month(value: str) -> int:
    _text(value, "Insight month", limit=7, empty=False)
    if re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", value) is None or not "1900-01" <= value <= "2200-12":
        raise ValueError("Insight months must use YYYY-MM from 1900-01 through 2200-12.")
    return int(value[:4]) * 12 + int(value[5:])


def _consecutive_months(months: tuple[str, ...], *, empty: bool = False) -> None:
    if type(months) is not tuple or len(months) > MAX_INSIGHT_MONTHS or not empty and not months:
        raise ValueError(f"Provide between {0 if empty else 1} and {MAX_INSIGHT_MONTHS} insight months.")
    indices = tuple(_insight_month(month) for month in months)
    if any(following != previous + 1 for previous, following in zip(indices, indices[1:])):
        raise ValueError("Insight months must be consecutive and in increasing order.")


def _insight_amount(value: int) -> None:
    _integer(value, "Insight amount")
    if abs(value) > MAX_SAFE_INTEGER:
        raise ValueError("Insight amounts exceed the supported integer range.")


@dataclass(frozen=True, slots=True)
class SpendingCategory:
    category_id: str
    amount_cents: int

    def __post_init__(self) -> None:
        _identifier(self.category_id, "Spending category ID")
        _insight_amount(self.amount_cents)


@dataclass(frozen=True, slots=True)
class SpendingContributor:
    category_id: str | None
    account_id: str
    payee: str
    amount_cents: int

    def __post_init__(self) -> None:
        if self.category_id is not None:
            _identifier(self.category_id, "Spending contributor category ID")
        _identifier(self.account_id, "Spending contributor account ID")
        _text(self.payee, "Spending contributor payee", limit=MAX_CONTRIBUTOR_PAYEE)
        _insight_amount(self.amount_cents)
        if not self.amount_cents:
            raise ValueError("Spending contributors must change the bucket amount.")


@dataclass(frozen=True, slots=True)
class SpendingMonth:
    month: str
    uncategorized_cents: int
    categories: tuple[SpendingCategory, ...]
    contributors: tuple[SpendingContributor, ...] = ()

    def __post_init__(self) -> None:
        _insight_month(self.month)
        _insight_amount(self.uncategorized_cents)
        if self.uncategorized_cents < 0:
            raise ValueError("Uncategorized spending cannot be negative.")
        if type(self.categories) is not tuple or len(self.categories) > 10000 or any(type(row) is not SpendingCategory for row in self.categories):
            raise ValueError("Provide a tuple of at most 10,000 spending category records.")
        if len({row.category_id for row in self.categories}) != len(self.categories):
            raise ValueError("Spending category IDs must be unique within each month.")
        for row in self.categories:
            row.__post_init__()
        if type(self.contributors) is not tuple or len(self.contributors) > 30000:
            raise ValueError("Provide a bounded tuple of spending contributors.")
        counts = {}
        for row in self.contributors:
            if type(row) is not SpendingContributor:
                raise ValueError("Use the documented spending contributor record.")
            row.__post_init__()
            counts[row.category_id] = counts.get(row.category_id, 0) + 1
            if counts[row.category_id] > MAX_INSIGHT_CONTRIBUTORS:
                raise ValueError("A spending category can have at most five monthly contributors.")


@dataclass(frozen=True, slots=True)
class ChartSeries:
    id: str
    label: str
    values: tuple[int, ...]
    contributors: tuple[tuple[SpendingContributor, ...], ...] = ()

    def __post_init__(self) -> None:
        _identifier(self.id, "Chart series ID")
        _text(self.label, "Chart series label", limit=403, empty=False)
        if type(self.values) is not tuple or not 1 <= len(self.values) <= MAX_INSIGHT_MONTHS:
            raise ValueError(f"Chart values must be a tuple of 1 to {MAX_INSIGHT_MONTHS} amounts.")
        for amount in self.values:
            _insight_amount(amount)
        if type(self.contributors) is not tuple or (self.contributors and len(self.contributors) != len(self.values)):
            raise ValueError("Chart contributors must align with the series months.")
        for amount, rows in zip(self.values, self.contributors):
            if type(rows) is not tuple or len(rows) > MAX_INSIGHT_CONTRIBUTORS or (not amount and rows):
                raise ValueError("Only nonzero chart segments can have up to five contributors.")
            for row in rows:
                if type(row) is not SpendingContributor:
                    raise ValueError("Use the documented spending contributor record.")
                row.__post_init__()


@dataclass(frozen=True, slots=True)
class StackedMonthlyChart:
    currency: str
    months: tuple[str, ...]
    series: tuple[ChartSeries, ...]

    def __post_init__(self) -> None:
        currency_code(self.currency)
        _consecutive_months(self.months)
        if type(self.series) is not tuple or len(self.series) > MAX_CHART_SERIES:
            raise ValueError(f"A chart needs a tuple of at most {MAX_CHART_SERIES} series.")
        _records(self.series, ChartSeries, "Chart series")
        for row in self.series:
            row.__post_init__()
            if len(row.values) != len(self.months):
                raise ValueError("Each series must contain an amount for every chart month.")
        for values in zip(*(row.values for row in self.series)):
            _insight_amount(sum(max(0, value) for value in values))
            _insight_amount(sum(min(0, value) for value in values))


def _daily_amounts(values, maximum):
    if type(values) is not tuple or not 1 <= len(values) <= maximum:
        raise ValueError("Daily values must cover consecutive observed days starting on day one.")
    for amount in values:
        _insight_amount(amount)


@dataclass(frozen=True, slots=True)
class DailySpendingMonth:
    month: str
    values: tuple[int, ...]

    def __post_init__(self):
        _insight_month(self.month)
        _daily_amounts(self.values, monthrange(int(self.month[:4]), int(self.month[5:]))[1])


@dataclass(frozen=True, slots=True)
class DailySpendingComparison:
    focus: DailySpendingMonth
    references: tuple[DailySpendingMonth, ...]
    label: str
    individual: bool = False

    def __post_init__(self):
        if type(self.focus) is not DailySpendingMonth or type(self.references) is not tuple or not 1 <= len(self.references) <= MAX_INSIGHT_MONTHS:
            raise ValueError("Choose a focus month and one to 24 comparison months.")
        if any(type(row) is not DailySpendingMonth for row in self.references) or len({row.month for row in self.references}) != len(self.references):
            raise ValueError("Choose distinct comparison months.")
        _text(self.label, "Comparison label", limit=120, empty=False)
        _boolean(self.individual, "Separate comparison lines")
        if self.individual and len(self.references) > 6:
            raise ValueError("Choose up to six separate comparison lines.")


@dataclass(frozen=True, slots=True)
class DailyComparisonLine:
    label: str
    values: tuple[int, ...]

    def __post_init__(self):
        _text(self.label, "Comparison label", limit=120, empty=False)
        _daily_amounts(self.values, 31)


@dataclass(frozen=True, slots=True)
class DailyComparisonChart:
    currency: str
    month: str
    focus: tuple[int, ...]
    comparisons: tuple[DailyComparisonLine, ...]

    def __post_init__(self):
        currency_code(self.currency)
        DailySpendingMonth(self.month, self.focus)
        if type(self.comparisons) is not tuple or not 1 <= len(self.comparisons) <= 6:
            raise ValueError("A daily chart needs one to six comparison lines.")
        maximum = monthrange(int(self.month[:4]), int(self.month[5:]))[1]
        if any(type(line) is not DailyComparisonLine or len(line.values) > maximum for line in self.comparisons):
            raise ValueError("Comparison lines must fit the focus calendar month.")


@dataclass(frozen=True, slots=True)
class CalendarDay:
    inflow: int
    outflow: int
    transactions: tuple[str, ...]

    def __post_init__(self):
        for amount in (self.inflow, self.outflow):
            _insight_amount(amount)
            if amount < 0:
                raise ValueError("Calendar flow totals must be nonnegative.")
        if type(self.transactions) is not tuple:
            raise ValueError("Calendar transactions must be a tuple of IDs.")
        for identifier in self.transactions:
            _identifier(identifier, "Calendar transaction ID")


@dataclass(frozen=True, slots=True)
class TransactionCalendar:
    currency: str
    month: str
    days: tuple[CalendarDay, ...]

    def __post_init__(self):
        currency_code(self.currency)
        _insight_month(self.month)
        length = monthrange(int(self.month[:4]), int(self.month[5:]))[1]
        if type(self.days) is not tuple or len(self.days) != length or any(type(day) is not CalendarDay for day in self.days):
            raise ValueError("Supply one calendar record per day of the month.")
        ids = [identifier for day in self.days for identifier in day.transactions]
        if len(set(ids)) != len(ids):
            raise ValueError("A transaction can appear only once in a calendar.")


@dataclass(frozen=True, slots=True)
class CashFlowLine:
    """Signed activity on input. Directed, positive flows on chart output."""

    kind: str
    key: str | None
    amount_cents: int

    def __post_init__(self):
        _insight_amount(self.amount_cents)
        _text(self.kind, "Flow kind", limit=20)
        if self.kind in {"income", "reversal"}:
            _text(self.key, "Income source")
        elif self.kind in {"expense", "refund"}:
            if self.key is not None:
                _identifier(self.key, "Expense category")
        elif self.kind not in {"excluded", "excluded_refund", "surplus", "shortfall"} or self.key is not None:
            raise ValueError("Invalid cash flow kind or key.")


@dataclass(frozen=True, slots=True)
class CashFlowChart:
    currency: str
    lines: tuple[CashFlowLine, ...]

    def __post_init__(self):
        currency_code(self.currency)
        if type(self.lines) is not tuple or len(self.lines) > 30001:
            raise ValueError("Supply a bounded tuple of cash flows.")
        seen = set()
        incoming = outgoing = 0
        for row in self.lines:
            if type(row) is not CashFlowLine:
                raise ValueError("Supply documented cash flow lines.")
            row.__post_init__()
            if row.amount_cents <= 0 or (row.kind, row.key) in seen:
                raise ValueError("Cash flows must be positive and distinct.")
            seen.add((row.kind, row.key))
            if row.kind in {"income", "refund", "excluded_refund", "shortfall"}:
                incoming += row.amount_cents
            else:
                outgoing += row.amount_cents
        _insight_amount(incoming)
        if incoming != outgoing:
            raise ValueError("Cash flows must balance.")


@dataclass(frozen=True, slots=True)
class BudgetSnapshot:
    workspace: str
    month: str
    accounts: tuple[AccountSnapshot, ...]
    categories: tuple[CategorySnapshot, ...]
    transactions: tuple[TransactionSnapshot, ...]
    currency: str = "USD"
    spending: tuple[SpendingMonth, ...] = ()
    spending_by: str = "group"
    daily_spending: DailySpendingComparison | None = None
    cash_activity: tuple[CashFlowLine, ...] = ()

    def __post_init__(self) -> None:
        if type(self.workspace) is not str or self.workspace not in {"demo", "personal"}:
            raise ValueError("Snapshot workspace must be demo or personal.")
        _text(self.month, "Snapshot month", limit=7, empty=False)
        try:
            parsed = date.fromisoformat(self.month + "-01")
        except ValueError:
            raise ValueError("Snapshot month must be a valid YYYY-MM month.") from None
        if parsed.isoformat()[:7] != self.month:
            raise ValueError("Snapshot month must use YYYY-MM.")
        currency_code(self.currency)
        _records(self.accounts, AccountSnapshot, "Accounts")
        _records(self.categories, CategorySnapshot, "Categories")
        _records(self.transactions, TransactionSnapshot, "Transactions")
        account_ids = {row.id for row in self.accounts}
        category_ids = {row.id for row in self.categories}
        for transaction in self.transactions:
            if transaction.date[:7] != self.month:
                raise ValueError("Snapshot transactions must belong to its selected month.")
            if transaction.account_id not in account_ids:
                raise ValueError("Snapshot transaction account must belong to its workspace.")
            if transaction.category_id is not None and transaction.category_id not in category_ids:
                raise ValueError("Snapshot transaction category must belong to its workspace.")
        if type(self.cash_activity) is not tuple or len(self.cash_activity) > 30000:
            raise ValueError("Supply a bounded tuple of cash activity.")
        if self.cash_activity:
            expenses = {row.id for row in self.categories if row.kind == "expense"}
            for line in self.cash_activity:
                if type(line) is not CashFlowLine or line.kind not in {"income", "expense", "excluded"}:
                    raise ValueError("Use the documented cash activity lines.")
                line.__post_init__()
                if line.kind == "expense" and line.key is not None and line.key not in expenses:
                    raise ValueError("Cash activity must reference this budget's expense categories.")
        if self.daily_spending is not None and type(self.daily_spending) is not DailySpendingComparison:
            raise ValueError("Use the documented daily spending comparison record.")
        if type(self.spending_by) is not str or self.spending_by not in {"category", "group"}:
            raise ValueError("Spending breakdown must be by category or group.")
        if type(self.spending) is not tuple or len(self.spending) > MAX_INSIGHT_MONTHS or any(type(row) is not SpendingMonth for row in self.spending):
            raise ValueError("Spending must contain bounded monthly spending records.")
        _consecutive_months(tuple(row.month for row in self.spending), empty=True)
        if self.spending:
            expenses = {row.id for row in self.categories if row.kind == "expense"}
            for month in self.spending:
                month.__post_init__()
                if any(row.category_id not in expenses for row in month.categories):
                    raise ValueError("Spending must reference expense categories in its snapshot.")
                if any(row.account_id not in account_ids or
                       (row.category_id is not None and row.category_id not in expenses)
                       for row in month.contributors):
                    raise ValueError("Spending contributors must reference accounts and expense categories in the snapshot.")


@dataclass(frozen=True, slots=True)
class Insight:
    title: str
    value: str
    detail: str = ""
    chart: StackedMonthlyChart | None = None
    daily_chart: DailyComparisonChart | None = None
    calendar: TransactionCalendar | None = None
    cash_flow: CashFlowChart | None = None

    def __post_init__(self) -> None:
        _text(self.title, "Insight title", limit=120, empty=False)
        _text(self.value, "Insight value", limit=160)
        _text(self.detail, "Insight detail", limit=2000)
        if self.cash_flow is not None:
            if type(self.cash_flow) is not CashFlowChart or any(item is not None for item in (self.chart, self.daily_chart, self.calendar)):
                raise ValueError("Supply one documented cash flow chart per insight.")
            self.cash_flow.__post_init__()
        if self.calendar is not None:
            if type(self.calendar) is not TransactionCalendar or self.chart is not None or self.daily_chart is not None:
                raise ValueError("Supply one documented chart per insight.")
            self.calendar.__post_init__()
        if self.daily_chart is not None:
            if type(self.daily_chart) is not DailyComparisonChart or self.chart is not None:
                raise ValueError("Supply one documented chart per insight.")
            self.daily_chart.__post_init__()
        if self.chart is not None:
            if type(self.chart) is not StackedMonthlyChart:
                raise ValueError("Insight chart must use the documented chart record.")
            self.chart.__post_init__()


ExportCell: TypeAlias = str | int | bool | None


@dataclass(frozen=True, slots=True)
class ExportTable:
    columns: tuple[str, ...]
    rows: tuple[tuple[ExportCell, ...], ...]

    def __post_init__(self) -> None:
        if type(self.columns) is not tuple or not 1 <= len(self.columns) <= 50:
            raise ValueError("Export columns must be a tuple of 1 to 50 text headings.")
        for heading in self.columns:
            _text(heading, "Export heading", limit=200, empty=False)
        if type(self.rows) is not tuple or len(self.rows) > 100000:
            raise ValueError("Export rows must be a tuple of at most 100000 rows.")
        for row in self.rows:
            if type(row) is not tuple or len(row) != len(self.columns):
                raise ValueError("Each export row must be a tuple matching the column count.")
            for cell in row:
                if type(cell) is str:
                    _text(cell, "Export cell", limit=10000)
                elif cell is not None and type(cell) not in {int, bool}:
                    raise ValueError(
                        "Export cells must be plain text, integers, booleans, or None."
                    )


InsightsHook: TypeAlias = Callable[[BudgetSnapshot], tuple[Insight, ...]]
ExportHook: TypeAlias = Callable[[BudgetSnapshot], ExportTable]


class AuditHistory(Protocol):
    """Optional paginated read over permanent entries and local annotation decisions."""

    def history_search(self, workspace: str, parameters: dict, annotations: list) -> dict: ...


class BudgetHistoryStorage(Protocol):
    """Optional atomic permanent financial history and guarded replay."""

    def budget_history(self, workspace: str, limit: int = 50, before: str | None = None, target: str | None = None, snapshot: bool = False) -> dict: ...

    def history_preview(self, workspace: str, action: str, target: str | None = None) -> dict: ...

    def history_apply(self, workspace: str, action: str, target: str | None, fingerprint: str) -> dict: ...


class CategoryManagement(Protocol):
    """Optional durable empty parents and identity-preserving child reparenting."""

    def category_tree(self, workspace: str) -> list[dict]: ...
    def add_category_group(self, workspace: str, name: str) -> str: ...
    def move_category(self, workspace: str, category_id: str, parent_id: str) -> None: ...


class TransactionVoiding(Protocol):
    """Optional native reversible user voids with exact preview and durable receipts."""

    def supports_transaction_voiding(self) -> bool: ...
    def preview_transaction_void(self, workspace: str, transaction_ids: list[str], action: str) -> dict: ...
    def apply_transaction_void(self, workspace: str, transaction_ids: list[str], action: str, fingerprint: str) -> dict: ...


class TransferMatching(Protocol):
    """Optional native, audited confirmation of two already existing transactions."""

    def supports_transfer_matching(self) -> bool: ...
    def transfer_candidates(self, workspace: str, parameters: dict) -> dict: ...
    def preview_transfer_match(self, workspace: str, transaction_ids: list[str], action: str) -> dict: ...
    def apply_transfer_match(self, workspace: str, transaction_ids: list[str], action: str, fingerprint: str) -> dict: ...


class TransferIntegrity(Protocol):
    """Strict reciprocal pairs, native bulk confirmation and explicit legacy repair."""

    def supports_transfer_integrity(self) -> bool: ...
    def supports_bulk_transfer_matching(self) -> bool: ...
    def preview_transfer_matches(self, workspace: str, pairs: list[dict], reviewed: bool = False) -> dict: ...
    def apply_transfer_matches(self, workspace: str, pairs: list[dict], reviewed: bool = False, fingerprint: str | None = None) -> dict: ...
    def transfer_audit(self, workspace: str, parameters: dict) -> dict: ...
    def preview_transfer_repair(self, workspace: str, transaction_ids: list[str]) -> dict: ...
    def repair_transfers(self, workspace: str, transaction_ids: list[str], fingerprint: str) -> dict: ...


class ClassifiedReview(Protocol):
    """Optional native enforcement of classification before explicit review."""

    def supports_classified_review(self) -> bool: ...


class PreflightInspection(Protocol):
    """Optional read-only inspection that preserves an observed write revision.

    Remote facades serialize inspection with commands and restore the original
    revision even on failure. Capability checks and host preflight reads must
    not silently refresh the compare-and-swap revision for a later mutation.
    Never execute a mutation inside this scope; native stores may omit it.
    """

    def inspection_scope(self) -> AbstractContextManager[None]: ...


class OpeningBalanceClassification(Protocol):
    """Optional explicit opening funding with native history and saved-file fencing.

    Advertise only when the adapter preserves opening_balance categories in all
    snapshots, receipts and reversals and uses the host financial/review rules.
    """

    def supports_opening_balances(self) -> bool: ...


class CategoryClassification(Protocol):
    """Optional explicit Expense/Income/Transfer treatment; core owns financial rules.

    Preview is read-only; classify preserves references and commits through the
    existing native history/receipt transaction. Missing kind means expense.
    """

    def supports_category_classification(self) -> bool: ...
    def preview_category_classification(self, workspace: str, category_id: str, kind: str) -> dict: ...
    def classify_category(self, workspace: str, category_id: str, kind: str) -> None: ...


class CategoryRenaming(Protocol):
    """Optional identity-preserving child rename with native audit/receipt support."""

    def supports_category_renaming(self) -> bool: ...
    def rename_category(self, workspace: str, category_id: str, name: str) -> None: ...


class CategoryDeletionInspection(Protocol):
    """Optional read-only counts/months for one child's deletion blockers."""

    def category_deletion_status(self, workspace: str, category_id: str) -> dict: ...


class CategoryDeletion(Protocol):
    """Optional atomic, audited deletion of unreferenced children/empty parents."""

    def supports_category_deletion(self) -> bool: ...
    def delete_category(self, workspace: str, category_id: str) -> None: ...
    def delete_category_group(self, workspace: str, parent_id: str) -> None: ...


class ManualAccountCreationStorage(Protocol):
    """Optional unknown-balance creation with an atomic workspace name guard.

    add_account accepts balanceUnknown and uniqueName booleans. Unknown balance
    requires initial balance zero; later activity must never verify that balance.
    Reject duplicate stripped, casefolded names atomically when uniqueName is true.
    Preserve the flag and creation history through durable retries and restoration.
    accounts() projects recordedActivity for unknown manual rows as the signed
    sum of -amount over all nondeleted transactions, including pending records.
    This read-only field must not enter saved state, exports or audit hashes.
    """

    def supports_manual_account_creation(self) -> bool: ...


class AccountLifecycleStorage(Protocol):
    """Optional durable archive state, including paused account synchronization."""

    def supports_account_lifecycle(self) -> bool: ...


class AgentCategoryStorage(Protocol):
    """Optional explicit category-agent annotations, persisted atomically with edits."""

    def supports_category_agent(self) -> bool: ...

    def edit_transaction_details(self, workspace: str, transaction_id: str, changes: dict) -> None: ...


class BulkReviewStorage(Protocol):
    """Optional atomic review flags for one to 100 distinct transaction IDs.

    Use the core review rules for every target. Commit all flags or leave every
    target unchanged on failure; preserve all other transaction and ledger data.
    """

    def review_transactions(self, workspace: str, transaction_ids: tuple[str, ...], reviewed: bool) -> None: ...


class ReceiptStorage(Protocol):
    """Optional private image and PDF attachments, isolated and portable with their ledger."""

    def receipt_ids(self, workspace: str) -> list[str]: ...

    def get_receipt(self, workspace: str, transaction_id: str) -> bytes | None: ...

    def save_receipt(self, workspace: str, transaction_id: str, raw: bytes) -> None: ...

    def delete_receipt(self, workspace: str, transaction_id: str) -> None: ...


class ReceiptSelectionIndex(Protocol):
    """Optional receipt markers for one to 100 distinct selected transaction IDs.

    Return sorted distinct IDs only from the requested active transactions in
    the workspace. Pending rows remain eligible. Read no image payloads and
    preserve the full receipt index's workspace and missing-metadata semantics.
    """

    def receipt_ids_for(self, workspace: str, transaction_ids: tuple[str, ...]) -> list[str]: ...


class ReceiptTransactionLookup(Protocol):
    """Optional scoped existence check before private receipt operations.

    Validate the workspace and return a strict bool for an active transaction
    in that workspace. Deleted rows are absent; pending rows remain eligible.
    Receipt reads and writes must still enforce their own active-row checks.
    """

    def receipt_transaction_exists(self, workspace: str, transaction_id: str) -> bool: ...


class StorageBackend(Protocol):
    """Synchronous application ledger contract, independent of any database driver.

    Implementations preserve currency minor units, isolation, annotations, and atomic imports.
    Internal state, database connections, schema operations, and migrations are not
    host-facing methods. ``items`` is sanitized; ``get_item`` is server-private.
    """

    def close(self) -> None: ...

    def accounts(self, workspace: str) -> list[dict]: ...

    def categories(self, workspace: str) -> list[dict]: ...

    def transactions(self, workspace: str, month: str | None = None) -> list[dict]: ...

    def workspace(self, workspace: str, month: str | None = None) -> dict: ...

    def add_account(self, workspace: str, account: dict) -> str: ...

    def add_category(self, workspace: str, category: dict) -> str: ...

    def add_transaction(self, workspace: str, transaction: dict, source: str = "manual") -> str: ...

    def edit_transaction(
        self,
        workspace: str,
        transaction_id: str,
        category_id: object = UNSET,
        reviewed: bool | None = None,
        note: object = UNSET,
    ) -> None: ...

    def assign(self, workspace: str, category_id: str, month: str, assigned: int) -> None: ...

    def items(self) -> list[dict]: ...

    def get_item(self, item_id: str) -> dict | None: ...

    def save_item(
        self,
        item_id: str,
        encrypted_token: str,
        institution_name: str,
        *,
        provider_id: str = "plaid",
    ) -> None: ...

    def set_item_status(self, item_id: str, status: str, error: str | None) -> None: ...

    def disconnect_item(self, item_id: str) -> None: ...

    def apply_sync(
        self,
        item_id: str,
        changes: SyncChanges,
        cursor: str | None,
        accounts: list[ImportedAccount] | None = None,
        historical_complete: bool = True,
        *,
        expected_cursor: object = UNSET,
    ) -> dict: ...


@dataclass(frozen=True, slots=True)
class StorageContext:
    """Factory-only storage setup. Host supplies no bank credentials or token key."""

    home: Path
    environment: str
    config: Mapping[str, str] = field(repr=False)
    budget: BudgetContext | None = None
    initial_role: str = "primary"
    read_only: bool = False
    expected_instance_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.home, Path):
            raise ValueError("Storage home must be a pathlib.Path directory.")
        if type(self.environment) is not str or self.environment not in {"sandbox", "production"}:
            raise ValueError("Storage environment must be sandbox or production.")
        if type(self.initial_role) is not str or self.initial_role not in {"primary", "staged", "copy"}:
            raise ValueError("New storage instances must start as primary, staged, or copy.")
        if type(self.read_only) is not bool:
            raise ValueError("Storage read-only mode must be a plain boolean.")
        if self.expected_instance_id is not None:
            from uuid import UUID
            if type(self.expected_instance_id) is not str or str(UUID(self.expected_instance_id)) != self.expected_instance_id:
                raise ValueError("An existing storage instance requires its canonical UUID identity.")
        if not isinstance(self.config, Mapping) or any(
            type(key) is not str or type(value) is not str for key, value in self.config.items()
        ):
            raise ValueError("Storage configuration must be a mapping of plain strings.")
        object.__setattr__(self, "config", MappingProxyType(dict(self.config)))


StorageFactory: TypeAlias = Callable[[StorageContext], StorageBackend]


@dataclass(frozen=True, slots=True)
class BudgetContext:
    """One plugin's portable settings, state and data files, scoped to its budget."""

    budget_id: str
    settings: Mapping[str, object]
    state: Mapping[str, object]
    save_state: Callable[[dict], None] = field(repr=False)
    read_file: Callable[[str], bytes | None] | None = field(default=None, repr=False)
    write_file: Callable[[str, bytes], None] | None = field(default=None, repr=False)
    delete_file: Callable[[str], None] | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class InterfaceContext:
    """A scoped command service and plugin configuration; never a banking store."""

    service: object
    config: Mapping[str, str] = field(repr=False)
    environment: str
    budget_id: str
    budget: BudgetContext | None = None


@dataclass(frozen=True, slots=True)
class Interface:
    """Trusted transport factory. The host owns shared access guards and lifecycle.

    local_settings factories own only /api/plugin-settings/{plugin-id} routes and
    coexist with the selected remote ledger interface. Ordinary TLS/local guards
    still apply; these routes do not advertise or implement the remote protocol.
    """

    factory: Callable[[InterfaceContext], object] | None = None
    adapter: RemoteLedgerInterface | None = None
    local_settings: bool = False

    def __post_init__(self):
        if type(self.local_settings) is not bool or self.local_settings and self.factory is None:
            raise ValueError("Local settings interfaces require an explicit factory.")
        if self.factory is None and self.adapter is None:
            raise ValueError("Interface factory must be callable or use a supported host adapter.")
        if self.factory is not None and self.adapter is not None:
            raise ValueError("Choose one interface factory or host adapter.")
        if self.factory is not None and not callable(self.factory):
            raise ValueError("Interface factory must be callable.")
        if self.adapter is not None and type(self.adapter) is not RemoteLedgerInterface:
            raise ValueError("Use a supported data-only interface adapter.")


class UIContextBuilder(Protocol):
    """Presentation data for the host's server-rendered browser pages."""

    def __call__(
        self,
        data: dict,
        status: dict,
        items: list[dict],
        *,
        workspace: str,
        page: str,
        month: str,
        selected: str | None = None,
    ) -> dict: ...


@dataclass(frozen=True, slots=True)
class UserInterface:
    """Trusted visual resources and view-model builder; never an HTTP router factory.

    A budget_months value above one requests a data["periods"] list of consecutive
    core projections on budget pages. The default retains the single-month shape.
    lightweight_transactions opts into register metadata/rows without envelope
    summaries on transaction pages; the default retains full workspace inputs.
    lightweight_accounts requests account metadata/totals without envelopes.
    lightweight_category_report accepts the selected month, account and
    category metadata and a scoped review count for By category detail.
    lightweight_budget requests envelope totals, uncategorized spending and the
    review count without sending transaction records to the budget planner.
    Only visible periods are included (months parameter, default three, capped
    by budget_months). Shared accounts and categories stay at the top level.
    A positive transaction_page_size requests a bounded register projection;
    zero keeps the complete register input for existing visual plugins.
    """

    templates: Path | None
    static: Path | None
    build_context: UIContextBuilder
    budget_months: int = 1
    lightweight_transactions: bool = False
    lightweight_accounts: bool = False
    transaction_page_size: int = 0
    resources: PluginResources | None = field(default=None, repr=False)
    render: Callable[[dict], bytes] | None = field(default=None, repr=False)
    view_protocol: int = 0
    workspace_pages: tuple[str, ...] = ()
    lightweight_budget: bool = False
    lightweight_category_report: bool = False

    def __post_init__(self) -> None:
        if (type(self.workspace_pages) not in (tuple, list) or len(self.workspace_pages) > 16
                or any((type(name) is not str or len(name) > 200 or re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) is None) or name in {"budget", "transactions", "insights", "accounts", "api", "static", "ui", "banks", "imports"} for name in self.workspace_pages)
                or len(set(self.workspace_pages)) != len(self.workspace_pages)):
            raise ValueError("Choose unique safe additional workspace page names.")
        object.__setattr__(self, "workspace_pages", tuple(self.workspace_pages))
        if self.resources is None:
            if not isinstance(self.templates, Path) or not isinstance(self.static, Path):
                raise ValueError("User interface resources must be pathlib.Path directories.")
        elif (type(self.resources) is not PluginResources or self.templates is not None or self.static is not None
              or "templates/base.html" not in self.resources.files):
            raise ValueError("Use one complete immutable visual resource bundle instead of resource paths.")
        if self.render is not None and not callable(self.render):
            raise ValueError("User interface rendering must be callable.")
        if type(self.view_protocol) is not int or self.view_protocol not in {0, 1}:
            raise ValueError("Choose a supported browser participation protocol, or zero for restart-only views.")
        if not callable(self.build_context):
            raise ValueError("User interface context builder must be callable.")
        if type(self.budget_months) is not int or not 1 <= self.budget_months <= 12:
            raise ValueError("User interface budget months must be an integer between 1 and 12.")
        if type(self.lightweight_transactions) is not bool:
            raise ValueError("User interface lightweight transactions must be a boolean.")
        if type(self.lightweight_budget) is not bool:
            raise ValueError("User interface lightweight budget selection must be boolean.")
        if type(self.lightweight_category_report) is not bool:
            raise ValueError("User interface lightweight category report selection must be boolean.")
        if type(self.lightweight_accounts) is not bool:
            raise ValueError("User interface lightweight accounts must be a boolean.")
        if type(self.transaction_page_size) is not int or not 0 <= self.transaction_page_size <= 1000:
            raise ValueError("User interface transaction page size must be an integer between 0 and 1000.")


class BankStore(Protocol):
    """Provider-scoped ledger persistence; supplied by the host to a trusted bank factory."""

    def items(self) -> list[dict]: ...

    def get_item(self, item_id: str) -> dict | None: ...

    def save_item(self, item_id: str, encrypted_token: str, institution_name: str) -> None: ...

    def set_item_status(self, item_id: str, status: str, error: str | None) -> None: ...

    def disconnect_item(self, item_id: str) -> None: ...

    def item_identity(self, item_id: str) -> str: ...

    def apply_sync(
        self,
        item_id: str,
        changes: SyncChanges,
        cursor: str | None,
        accounts: list[ImportedAccount] | None = None,
        historical_complete: bool = True,
        *,
        expected_cursor: object = UNSET,
    ) -> dict: ...


class BankError(ValueError):
    """An authored bank error safe to display; never include credentials or provider payloads."""


@dataclass(frozen=True, slots=True)
class BankContext:
    """Privileged factory-only capabilities. Never pass this context to report hooks."""

    store: BankStore = field(repr=False)
    config: Mapping[str, str] = field(repr=False)
    environment: str
    encryption_key: str = field(repr=False)
    budget: BudgetContext | None = None
    background_scope: Callable[[], object] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if type(self.environment) is not str or self.environment not in {"sandbox", "production"}:
            raise ValueError("Bank plugin environment must be sandbox or production.")
        if not isinstance(self.config, Mapping) or any(
            type(key) is not str or type(value) is not str for key, value in self.config.items()
        ):
            raise ValueError("Bank plugin configuration must be a mapping of plain strings.")
        if type(self.encryption_key) is not str:
            raise ValueError("Bank plugin encryption key must be a plain string.")
        if self.background_scope is not None and not callable(self.background_scope):
            raise ValueError("Bank background scope must be an asynchronous context factory.")
        object.__setattr__(self, "config", MappingProxyType(dict(self.config)))


@dataclass(frozen=True, slots=True)
class WebhookResult:
    ok: bool
    status_code: int = 200
    error: str | None = None

    def __post_init__(self) -> None:
        _boolean(self.ok, "Webhook success")
        if type(self.status_code) is not int or not 200 <= self.status_code <= 599:
            raise ValueError("Webhook status must be an HTTP response code from 200 to 599.")
        if self.ok and not 200 <= self.status_code <= 299:
            raise ValueError("A successful webhook must use a 2xx response code.")
        if not self.ok and not 400 <= self.status_code <= 599:
            raise ValueError("A failed webhook must use a 4xx or 5xx response code.")
        if self.error is not None:
            _text(self.error, "Webhook error", limit=200)
        if self.ok and self.error is not None:
            raise ValueError("A successful webhook must not contain an error.")


class BankService(Protocol):
    """Connection/sync lifecycle implemented by explicitly enabled privileged providers."""

    config: Mapping[str, object]

    async def link_token(self, item_id: str | None = None) -> str: ...

    async def exchange(self, public_token: str, institution_name: str | None = None) -> None: ...

    async def sync(self, item_id: str | None = None) -> dict[str, object]: ...

    async def disconnect(self, item_id: str) -> None: ...

    async def webhook(self, raw: bytes, headers: Mapping[str, str]) -> WebhookResult: ...

    async def close(self) -> None: ...


BankFactory: TypeAlias = Callable[[BankContext], BankService] | BankAdapter


@dataclass(frozen=True, slots=True)
class BankUI:
    """Trusted provider UI resources. The host owns mounting and validates directories."""

    templates: Path | None = None
    static: Path | None = None
    resources: PluginResources | None = None

    def __post_init__(self) -> None:
        if self.resources is not None:
            if type(self.resources) is not PluginResources or self.templates is not None or self.static is not None:
                raise ValueError("Bank UI resources require one coherent path or byte bundle.")
            if 'templates/accounts.html' not in self.resources.files or 'static/connect.js' not in self.resources.files:
                raise ValueError("Bank UI resources require accounts.html and connect.js.")
        elif not isinstance(self.templates, Path) or not isinstance(self.static, Path):
            raise ValueError("Bank UI resources must be pathlib.Path directories.")


@dataclass(frozen=True, slots=True)
class LogoImage:
    """Small raster image, served by the host without exposing external URLs."""

    data: bytes = field(repr=False)
    media_type: str

    def __post_init__(self) -> None:
        if type(self.data) is not bytes or not 0 < len(self.data) <= 128 * 1024:
            raise ValueError("Logo images must contain at most 128 KiB of bytes.")
        if type(self.media_type) is not str:
            raise ValueError("Logo images must use a supported raster media type.")
        signatures = {
            "image/png": self.data.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/jpeg": self.data.startswith(b"\xff\xd8\xff"),
            "image/gif": self.data.startswith((b"GIF87a", b"GIF89a")),
            "image/webp": self.data.startswith(b"RIFF") and self.data[8:12] == b"WEBP",
        }
        if not signatures.get(self.media_type, False):
            raise ValueError("Logo images must match a supported raster media type.")


@dataclass(frozen=True, slots=True)
class BankLogos:
    """Resolve institution text locally; fetch public icons only on image requests.

    Keys are lowercase slugs of at most 64 characters. Hooks receive no ledger,
    configuration or bank-service context. Unknown/unavailable logos return None.
    """

    resolve: Callable[[str], str | None]
    fetch: Callable[[str], LogoImage | None]
    configure_cache: Callable[[Path], None] | None = None
    resolve_domain: Callable[[str], str | None] | None = None
    provider_name: str = ""
    provider_url: str = ""

    def __post_init__(self) -> None:
        if not callable(self.resolve) or not callable(self.fetch):
            raise ValueError("Bank logo resolution and fetching must be callable.")
        if self.configure_cache is not None and not callable(self.configure_cache):
            raise ValueError("Bank logo cache configuration must be callable or None.")
        if self.resolve_domain is not None and not callable(self.resolve_domain):
            raise ValueError("Bank logo domain resolution must be callable or None.")
        _text(self.provider_name, "Bank logo provider name", limit=200)
        _text(self.provider_url, "Bank logo provider URL", limit=2048)
        if self.provider_url:
            try:
                url = urlsplit(self.provider_url)
                if url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None:
                    raise ValueError()
            except ValueError:
                raise ValueError("Bank logo providers must use a public HTTPS URL.") from None


@dataclass(frozen=True, slots=True)
class MerchantLogos:
    """Fetch public artwork by an imported opaque key, without bank authority.

    Keys contain 1–200 ASCII letters, digits, underscores or hyphens and begin
    with a letter or digit. Hooks receive no transaction or banking context.
    The provider must allowlist destinations; missing artwork returns None.
    """

    fetch: Callable[[str], LogoImage | None]

    def __post_init__(self) -> None:
        if not callable(self.fetch):
            raise ValueError("Merchant logo fetching must be callable.")


@dataclass(frozen=True, slots=True)
class PluginAction:
    """An explicit local settings operation, executed only after a user request."""

    id: str
    label: str
    description: str = ""

    def __post_init__(self) -> None:
        if not valid_plugin_name(self.id):
            raise ValueError("Plugin action ID must be a lowercase slug of at most 64 characters.")
        _text(self.label, "Plugin action label", limit=120, empty=False)
        _text(self.description, "Plugin action description", limit=2000)


@dataclass(frozen=True, slots=True)
class PluginSettings:
    """Plain local settings information and actions, without host or ledger context."""

    read: Callable[[], tuple[Insight, ...]]
    actions: tuple[PluginAction, ...] = ()
    act: Callable[[str], str] | None = None

    def __post_init__(self) -> None:
        if not callable(self.read):
            raise ValueError("Plugin settings reader must be callable.")
        if type(self.actions) is not tuple or len(self.actions) > 50:
            raise ValueError("Plugin settings actions must be a tuple of at most 50 actions.")
        for action in self.actions:
            if type(action) is not PluginAction:
                raise ValueError("Plugin settings actions must use PluginAction records.")
            PluginAction(action.id, action.label, action.description)
        if len({action.id for action in self.actions}) != len(self.actions):
            raise ValueError("Plugin settings actions must have unique IDs.")
        if self.act is not None and not callable(self.act):
            raise ValueError("Plugin settings action handler must be callable or None.")
        if self.actions and self.act is None:
            raise ValueError("Plugin settings actions require an action handler.")


@dataclass(frozen=True, slots=True)
class PluginResources:
    """Detached UI files for one plugin version, without filesystem authority.

    Files use ``templates/`` or ``static/`` relative names. At most 256 files,
    2 MiB per file and 4 MiB total are accepted; templates must be UTF-8.
    """

    files: Mapping[str, bytes] = field(repr=False)

    def __post_init__(self):
        if type(self.files) not in {dict, MappingProxyType} or not 1 <= len(self.files) <= 256:
            raise ValueError("Plugin resources must be a bounded file mapping.")
        copied, total = {}, 0
        for name, raw in self.files.items():
            if type(name) is not str or not 1 <= len(name) <= 200 or "\\" in name or ":" in name or any(ord(character) < 32 or ord(character) == 127 for character in name):
                raise ValueError("Import resource names must be safe relative paths.")
            parts = name.split("/")
            if not 2 <= len(parts) <= 16 or parts[0] not in {"templates", "static"} or any(part in {"", ".", ".."} for part in parts):
                raise ValueError("Import resource names must be safe relative paths.")
            name.encode("utf-8")
            if type(raw) is not bytes or len(raw) > 2 * 1024 * 1024:
                raise ValueError("Import resource files must contain at most 2 MiB of bytes.")
            total += len(raw)
            if total > 4 * 1024 * 1024:
                raise ValueError("Import resources exceed their 4 MiB total bound.")
            if parts[0] == "templates":
                raw.decode("utf-8")
            copied[name] = raw
        object.__setattr__(self, "files", MappingProxyType(copied))


@dataclass(frozen=True, slots=True)
class FileImport:
    """Parse a bounded local file without ledger access; the host owns persistence."""

    parse: Callable[[bytes], WorkspaceImport]
    templates: Path | None = None
    static: Path | None = None
    resources: PluginResources | None = None

    def __post_init__(self) -> None:
        if not callable(self.parse):
            raise ValueError("File import parser must be callable.")
        if self.resources is not None:
            if type(self.resources) is not PluginResources or self.templates is not None or self.static is not None:
                raise ValueError("Import resources must use a detached SDK resource record, without paths.")
            PluginResources(self.resources.files)
            if not {"templates/accounts.html", "static/import.js"} <= self.resources.files.keys():
                raise ValueError("Import resources require accounts.html and import.js.")
        if (self.templates is None) != (self.static is None):
            raise ValueError("File import UI requires both template and static directories.")
        if self.templates is not None and (
            not isinstance(self.templates, Path) or not isinstance(self.static, Path)
        ):
            raise ValueError("File import resources must be pathlib.Path directories.")


class NextMonthFunding(Protocol):
    """Optional saved funding capability; month identifies the source month.

    Backends supporting this command advertise nextMonthFundingEditable in
    their workspace projections. Core 2.9 also advertises monthlyFundingFlow
    for independent source-month set-asides and assignable carry-in.
    Existing storage backends remain valid.
    """

    def assign_next_month(
        self, workspace: str, month: str, currency: str, assigned: int,
    ) -> None: ...


class TransactionRegister(Protocol):
    """Optional scoped public-row read, without calculating envelope projections.

    Month None reads all dates; account_id None reads every account of currency.
    Return accounts/categories metadata plus scoped transactions in one snapshot.
    Preserve transactions() public fields and deterministic date/id order. Unknown
    or other-currency account IDs mean all accounts of the addressed currency.
    Do not expose deleted rows or provider state. Existing storage remains valid.
    """

    def transaction_register(
        self, workspace: str, month: str | None, currency: str, account_id: str | None,
    ) -> dict: ...


class TransactionRegisterFiltered(Protocol):
    """Optional indexed register read for inclusive dates and multiple accounts.

    None bounds are open; account_ids None means all accounts of currency, while
    an empty tuple selects no transactions. Preserve public transaction fields,
    deterministic date/id ordering and a coherent account/category/row snapshot.
    Existing TransactionRegister and StorageBackend implementations remain valid.
    """

    def transaction_register_filtered(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None,
    ) -> dict: ...


class TransactionRegisterPage(Protocol):
    """Optional atomic bounded register query; existing register reads stay valid.

    Scope dates, currency and accounts before counting or paging. Search is a
    literal substring of casefolded merchant + space + note, with surrounding
    query whitespace removed. Review is all, needs-review or reviewed. Preserve
    date/id descending order and public row fields. Return accounts/categories,
    transactions and transactionPage metadata (total/count/page/pages/start/end/
    toReview). total and toReview describe the account/date selection before
    search/review; toReview excludes pending rows. Clamp positive pages to the
    available range. Empty account_ids selects nothing; None selects currency.
    """

    def transaction_register_page(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None, search: str,
        review: str, page: int, page_size: int,
    ) -> dict: ...


class CategoryReportMetadata(Protocol):
    """Optional account overview with tag-scoped review count, currencies and empty groups."""

    def category_report_metadata(
        self, workspace: str, month: str, currency: str, tag_selection: dict | None,
    ) -> dict: ...


class CategorySpendingTotals(Protocol):
    """Optional bounded monthly expense totals for an exact date and account scope.

    Count all scoped register rows before tags or financial eligibility. Over
    limit, report only limit + 1. Otherwise return the scope metadata and
    ordered net amounts described in the storage guide. None requests the
    ordinary register projection when compact representation is unsuitable.
    """

    def category_spending_totals(
        self, workspace: str, start_date: str, end_date: str, currency: str,
        account_ids: tuple[str, ...] | None, tag_selection: dict | None, limit: int,
    ) -> dict | None: ...


class TransactionRegisterQuery(Protocol):
    """Optional extension of bounded paging, counting matches before LIMIT.

    Use TransactionRegisterPage scope, metadata and public fields. options carries
    validated sort pairs, column predicates, an optional tag selection and sparse
    tag ranks. All ties use descending date then ID. See the register SDK guide.
    """

    def transaction_register_query(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None, search: str,
        review: str, page: int, page_size: int, options: dict,
    ) -> dict: ...


class TransactionPayees(Protocol):
    """Distinct exact merchant names for the same currency, dates and accounts."""

    def transaction_payees(
        self, workspace: str, start_date: str | None, end_date: str | None,
        currency: str, account_ids: tuple[str, ...] | None,
    ) -> list[str]: ...


class AccountOverview(Protocol):
    """Optional account/category metadata and selected month/currency review count.

    Return accounts, categories and toReview atomically without envelope history.
    toReview counts nondeleted, nonpending, unreviewed rows. The service owns
    currency filtering and core account totals. Existing storage remains valid.
    """

    def account_overview(self, workspace: str, month: str, currency: str) -> dict: ...


class AccountSettings(Protocol):
    """Optional atomic public account plus currencyEditable history proof.

    Every transaction, including deleted and historical rows, locks currency.
    Never include provider state or credentials. Legacy export fallback remains.
    """

    def account_settings(self, workspace: str, account_id: str) -> dict: ...


class BudgetPlanner(Protocol):
    """Optional compact rendering projection for backends providing WorkspacePeriods."""

    def budget_planner(self, workspace: str, month: str, count: int, currency: str) -> dict: ...


class WorkspacePeriods(Protocol):
    """Optional batch of ordinary workspace projections from one ledger snapshot."""

    def workspace_periods(self, workspace: str, month: str, count: int) -> list[dict]: ...


class MonthlyRollover(Protocol):
    """Optional per-currency closing rule, saved on the outgoing source month.

    Supporting projections advertise rolloverModeEditable and rolloverMode.
    Existing storage backends remain valid without this capability.
    """

    def set_rollover_mode(
        self, workspace: str, month: str, currency: str, mode: str,
    ) -> None: ...


class WorkspaceImporter(Protocol):
    """Optional storage capability; existing StorageBackend implementations stay valid."""

    def preview_workspace_import(
        self, workspace: str, plugin_id: str, fingerprint: str,
    ) -> dict: ...

    def import_workspace(
        self, workspace: str, plugin_id: str, fingerprint: str, data: WorkspaceImport,
    ) -> dict: ...


@dataclass(frozen=True, slots=True)
class Categorization:
    """A budget-scoped engine with train iterator, saved models and prediction hooks.

    Engines receive only their namespaced file context. Host-owned selectors supply
    reviewed training rows and eligible prediction rows; no backend is supplied.
    Engines may additionally expose preview(rows) for explicitly requested
    below-cutoff guesses. Automatic imports continue to use predict(rows).
    Predictions can include a boolean belowCutoff marker for manual previews.
    Factories and engine methods are synchronous. Engines expose a defaults
    mapping and index/select/delete/rename/train/save/predict methods; optional
    close() releases owned resources. Live candidate factories receive detached
    read-only namespace callbacks until the host commits activation. Callbacks
    expire on retirement. Unfinished training defers replacement until the user
    finishes or cancels it; unchanged engines retain their continuations.
    """

    factory: Callable[[BudgetContext], object]

    def __post_init__(self):
        if not callable(self.factory):
            raise ValueError("Categorization factory must be callable.")


@dataclass(frozen=True, slots=True)
class Plugin:
    id: str
    display_name: str
    api_version: int = API_VERSION
    categorization: Categorization | None = None
    insights: InsightsHook | None = None
    export: ExportHook | None = None
    bank: BankFactory | None = None
    bank_ui: BankUI | None = None
    storage: StorageFactory | RemoteLedgerClient | None = None
    ui: UserInterface | None = None
    bank_logos: BankLogos | None = None
    file_import: FileImport | None = None
    settings: PluginSettings | None = None
    merchant_logos: MerchantLogos | None = None
    interface: Interface | None = None
    bind: Callable[[BudgetContext], Plugin] | None = None
    budget_connection: Callable[[Mapping[str, bytes]], Mapping[str, str]] | None = None
    contract: PluginContract | None = None
    # The host invokes one declared edge with detached staged namespace access.
    # Callbacks must use that namespace only; active state is published by the host.
    migrate_state: Callable[[BudgetContext, int, int], None] | None = None
    storage_payload_paths: tuple[str, ...] = ()
    # A zero-authority factory creates independent optional artwork cache/hooks.
    # It receives no configuration, budget namespace, backend or credentials.
    branding_factory: Callable[[], Plugin] | None = None
    # Host-private lifetime owner. Plugin implementations never supply this.
    _process: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (type(self.storage_payload_paths) is not tuple or len(self.storage_payload_paths) > 32
                or (self.storage_payload_paths and self.storage is None)):
            raise ValueError("Storage payload paths require a storage factory and a bounded tuple.")
        for name in self.storage_payload_paths:
            if (type(name) is not str or not 1 <= len(name) <= 200 or "\\" in name or ":" in name
                    or any(ord(character) < 32 or ord(character) == 127 for character in name)
                    or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts
                    or str(PurePosixPath(name)) != name or name == "."):
                raise ValueError("Storage payload paths must be exact relative file names.")
            try:
                name.encode("utf-8")
            except UnicodeError:
                raise ValueError("Storage payload paths must be exact relative file names.") from None
        if len(set(self.storage_payload_paths)) != len(self.storage_payload_paths):
            raise ValueError("Storage payload paths must be unique.")
        if self.contract is not None:
            if type(self.contract) is not PluginContract:
                raise ValueError("Plugin contract must use the public PluginContract record.")
            self.contract.__post_init__()
        if self.migrate_state is not None:
            if not callable(self.migrate_state) or self.contract is None:
                raise ValueError("Plugin state migration requires a callable and an explicit contract.")
        if not valid_plugin_name(self.id):
            raise ValueError("Plugin ID must be a lowercase slug of at most 64 characters.")
        _text(self.display_name, "Plugin display name", limit=120, empty=False)
        if self.categorization is not None and type(self.categorization) is not Categorization:
            raise ValueError("Categorization must use a Categorization descriptor.")
        if self.interface is not None and type(self.interface) is not Interface:
            raise ValueError("Plugin interface must be an Interface descriptor or None.")
        if self.bind is not None and not callable(self.bind):
            raise ValueError("Plugin budget binder must be callable or None.")
        if self.branding_factory is not None and not callable(self.branding_factory):
            raise ValueError("Plugin branding factory must be callable or None.")
        if self.budget_connection is not None and not callable(self.budget_connection):
            raise ValueError("Plugin budget connection reader must be callable or None.")
        if type(self.api_version) is not int:
            raise ValueError("Plugin API version must be an integer.")
        if self.insights is not None and not callable(self.insights):
            raise ValueError("Plugin insights must be callable or None.")
        if self.export is not None and not callable(self.export):
            raise ValueError("Plugin export must be callable or None.")
        if self.bank is not None and not callable(self.bank):
            raise ValueError("Plugin bank factory must be callable or None.")
        if self.bank_ui is not None and type(self.bank_ui) is not BankUI:
            raise ValueError("Plugin bank UI must be a BankUI descriptor or None.")
        if self.bank_ui is not None and self.bank is None:
            raise ValueError("Plugin bank UI requires a bank factory.")
        if type(self.storage) is RemoteLedgerClient:
            client_record(self.storage)
            prefix = self.id.upper().replace("-", "_") + "_"
            if any(not getattr(self.storage, name).startswith(prefix)
                   for name in ("url_setting", "token_setting", "budget_setting")):
                raise ValueError("Remote client settings must belong to the declaring plugin.")
            if self.contract is None or self.contract.authority != "remote":
                raise ValueError("Remote client adapters require an explicit remote authority contract.")
            if self.budget_connection is not None or self.storage_payload_paths:
                raise ValueError("Remote client adapters use the host's fixed connection-file contract.")
        elif self.storage is not None and not callable(self.storage):
            raise ValueError("Plugin storage must use a factory or a supported remote client adapter.")
        if self.ui is not None and type(self.ui) is not UserInterface:
            raise ValueError("Plugin user interface must be a UserInterface descriptor or None.")
        if self.bank_logos is not None:
            if type(self.bank_logos) is not BankLogos:
                raise ValueError("Plugin bank logos must be a BankLogos descriptor or None.")
            BankLogos(
                self.bank_logos.resolve, self.bank_logos.fetch, self.bank_logos.configure_cache,
                self.bank_logos.resolve_domain, self.bank_logos.provider_name, self.bank_logos.provider_url,
            )
        if self.file_import is not None:
            if type(self.file_import) is not FileImport:
                raise ValueError("Plugin file import must be a FileImport descriptor or None.")
            FileImport(self.file_import.parse, self.file_import.templates, self.file_import.static, self.file_import.resources)
        if self.settings is not None:
            if type(self.settings) is not PluginSettings:
                raise ValueError("Plugin settings must be a PluginSettings descriptor or None.")
            PluginSettings(self.settings.read, self.settings.actions, self.settings.act)
        if self.merchant_logos is not None:
            if type(self.merchant_logos) is not MerchantLogos:
                raise ValueError("Plugin merchant logos must be a MerchantLogos descriptor or None.")
            MerchantLogos(self.merchant_logos.fetch)
        if (
            self.categorization is None
            and self.insights is None
            and self.export is None
            and self.bank is None
            and self.storage is None
            and self.ui is None
            and self.bank_logos is None
            and self.merchant_logos is None
            and self.file_import is None
            and self.interface is None
            and self.bind is None
        ):
            raise ValueError(
                "Plugin must provide a reporting, bank, file import, storage, visual interface, "
                "transport interface, branding capability, or budget binder."
            )


@dataclass(frozen=True, slots=True)
class PluginDescription:
    id: str
    display_name: str
    api_version: int
    has_insights: bool
    has_export: bool
    has_bank: bool
    has_storage: bool
    has_ui: bool
    kinds: tuple[str, ...]
    has_bank_logos: bool = False
    has_file_import: bool = False
    has_settings: bool = False
    has_merchant_logos: bool = False
    has_categorization: bool = False
    capabilities: tuple[Capability, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    lifecycle: str = "restart"
    authority: str = "unknown"
    state_version: int = 1
    legacy: bool = True


@dataclass(frozen=True, slots=True)
class PluginInsightResult:
    plugin_id: str
    display_name: str
    insights: tuple[Insight, ...]
    error: str | None = None


class AtomicBulkEdits(Protocol):
    """Optional bounded edits with one audited native commit and durable receipt."""

    def supports_atomic_bulk_edits(self) -> bool: ...
    def preview_bulk_edits(self, workspace: str, operation: str, edits: list[dict]) -> dict: ...
    def edit_transactions(self, workspace: str, edits: list[dict]) -> dict: ...
    def classify_accounts(self, workspace: str, edits: list[dict]) -> dict: ...


class AtomicTransactionChanges(Protocol):
    """Optional general edits/creations in one audited, durable native operation."""

    def supports_atomic_transaction_changes(self) -> bool: ...
    def preview_transaction_changes(self, workspace: str, edits: list[dict], creates: list[dict], *, preserve_balances: bool = False) -> dict: ...
    def change_transactions(self, workspace: str, edits: list[dict], creates: list[dict], *, preserve_balances: bool = False) -> dict: ...
