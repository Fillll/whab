"""Explicit entry-point loading and validated hook execution for trusted plugins."""

from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import fields
from importlib import metadata
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from whab.domain.accounts import bank_website

from .contracts import CapabilityError, contract_for, resolve_plugins
from .sdk import (
    API_VERSION,
    ENTRYPOINT_GROUP,
    AccountSnapshot,
    BudgetSnapshot,
    CalendarDay,
    CashFlowChart,
    CashFlowLine,
    CategorySnapshot,
    ChartSeries,
    DailyComparisonChart,
    DailyComparisonLine,
    DailySpendingComparison,
    DailySpendingMonth,
    ExportTable,
    Insight,
    LogoImage,
    Plugin,
    PluginAction,
    PluginDescription,
    PluginInsightResult,
    PluginSettings,
    SpendingCategory,
    SpendingContributor,
    SpendingMonth,
    StackedMonthlyChart,
    TransactionCalendar,
    TransactionSnapshot,
    valid_merchant_logo_key,
    valid_plugin_name,
)


class PluginError(ValueError):
    """Authored, actionable error safe to display; never includes plugin exception text."""

    def __init__(self, message: str, *, code: str, plugin_id: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.plugin_id = plugin_id


def _copy_record(value: object, record_type: type):
    if type(value) is not record_type:
        raise ValueError("Snapshot contains an unsupported record type.")
    return record_type(**{field.name: getattr(value, field.name) for field in fields(record_type)})


def copy_snapshot(snapshot: BudgetSnapshot, *, include_spending: bool = False, include_contributors: bool = False, include_daily: bool = False, include_cash: bool = False) -> BudgetSnapshot:
    """Copy the single-month records and any opted-in monthly spending aggregates."""
    if type(snapshot) is not BudgetSnapshot:
        raise ValueError("Plugin snapshot must be a BudgetSnapshot.")
    return BudgetSnapshot(
        workspace=snapshot.workspace,
        month=snapshot.month,
        accounts=tuple(_copy_record(row, AccountSnapshot) for row in snapshot.accounts),
        categories=tuple(_copy_record(row, CategorySnapshot) for row in snapshot.categories),
        transactions=() if include_cash else tuple(_copy_record(row, TransactionSnapshot) for row in snapshot.transactions),
        cash_activity=tuple(_copy_record(row, CashFlowLine) for row in snapshot.cash_activity) if include_cash else (),
        currency=snapshot.currency,
        spending=tuple(SpendingMonth(
            row.month, row.uncategorized_cents,
            tuple(_copy_record(category, SpendingCategory) for category in row.categories),
            tuple(_copy_record(item, SpendingContributor) for item in row.contributors) if include_contributors else (),
        ) for row in snapshot.spending) if include_spending else (),
        spending_by=snapshot.spending_by if include_spending else "group",
        daily_spending=DailySpendingComparison(
            _copy_record(snapshot.daily_spending.focus, DailySpendingMonth),
            tuple(_copy_record(row, DailySpendingMonth) for row in snapshot.daily_spending.references),
            snapshot.daily_spending.label, snapshot.daily_spending.individual,
        ) if include_daily and snapshot.daily_spending is not None else None,
    )


def _copy_insight(value, *, include_chart=False, include_contributors=False, include_daily=False, include_calendar=False, include_cash=False):
    insight = _copy_record(value, Insight)
    if insight.cash_flow is not None:
        if not include_cash:
            raise ValueError("Cash flow charts require reporting.insights version 6.")
        return Insight(insight.title, insight.value, insight.detail, cash_flow=CashFlowChart(
            insight.cash_flow.currency, tuple(_copy_record(row, CashFlowLine) for row in insight.cash_flow.lines),
        ))
    if insight.calendar is not None:
        if not include_calendar:
            raise ValueError("Transaction calendars require reporting.insights version 5.")
        calendar = insight.calendar
        return Insight(insight.title, insight.value, insight.detail, calendar=TransactionCalendar(
            calendar.currency, calendar.month, tuple(_copy_record(day, CalendarDay) for day in calendar.days),
        ))
    if insight.daily_chart is not None:
        if not include_daily:
            raise ValueError("Daily charts require reporting.insights version 4.")
        daily = insight.daily_chart
        return Insight(insight.title, insight.value, insight.detail, daily_chart=DailyComparisonChart(
            daily.currency, daily.month, daily.focus, tuple(_copy_record(line, DailyComparisonLine) for line in daily.comparisons),
        ))
    chart = insight.chart
    if chart is None:
        return insight
    if not include_chart:
        raise ValueError("Visual insights require reporting.insights version 2 or later.")
    if not include_contributors and any(row.contributors for row in chart.series):
        raise ValueError("Chart contributors require reporting.insights version 3.")
    return Insight(insight.title, insight.value, insight.detail, StackedMonthlyChart(
        chart.currency, chart.months, tuple(_copy_record(row, ChartSeries) for row in chart.series),
    ))


def _validate_cash_flow(snapshot, chart):
    """A report may net and order its inputs but cannot introduce other sources or categories."""
    if chart.currency != snapshot.currency:
        raise ValueError("Cash flow currency must match the snapshot.")
    expected = {}
    for line in snapshot.cash_activity:
        key = line.kind, line.key
        expected[key] = expected.get(key, 0) + line.amount_cents
    negatives = {"refund": "expense", "reversal": "income", "excluded_refund": "excluded"}
    for line in chart.lines:
        if line.kind in ("surplus", "shortfall"):
            continue
        key = negatives.get(line.kind, line.kind), line.key
        if expected.pop(key, None) != (-line.amount_cents if line.kind in negatives else line.amount_cents):
            raise ValueError("Cash flow must match the activity in this snapshot.")
    if any(expected.values()) or {"surplus", "shortfall"} <= {row.kind for row in chart.lines}:
        raise ValueError("Cash flow must reconcile all activity.")


class PluginRegistry:
    """A resolved set of enabled plugins; host code owns rendering and CSV downloads."""

    def __init__(self, plugins: tuple[Plugin, ...] = ()) -> None:
        from .manifests import validate_dependencies

        validate_dependencies(plugin.id for plugin in plugins)
        try:
            self._plugins = resolve_plugins(plugins)
        except CapabilityError as error:
            raise PluginError(str(error), code=error.code, plugin_id=error.plugin_id) from None
        self._logo_cache = OrderedDict()
        self._logo_generations = {plugin.id: 0 for plugin in plugins}
        self._logo_lock = Lock()
        self._logo_fetch_locks = tuple(Lock() for _ in range(16))

    def descriptors(self) -> tuple[Plugin, ...]:
        """Return immutable loaded descriptors for composition without invoking hooks."""
        return self._plugins

    def bind_budget(self, context_factory):
        """Create budget-specific hook closures without sharing state across budgets."""
        bound = []
        for plugin in self._plugins:
            if plugin.bind is None:
                bound.append(plugin)
                continue
            try:
                resolved = plugin.bind(context_factory(plugin.id))
                if type(resolved) is not Plugin or resolved.id != plugin.id or resolved.api_version != plugin.api_version or resolved.bind is not None:
                    raise ValueError("Invalid bound plugin")
                if resolved.contract != plugin.contract:
                    raise ValueError("A budget binder cannot change declared capabilities")
                if plugin.contract is not None and contract_for(resolved) != contract_for(plugin):
                    raise ValueError("A budget binder cannot change effective capabilities")
                if resolved.migrate_state is not plugin.migrate_state:
                    raise ValueError("A budget binder cannot replace state migration behavior")
            except Exception:
                raise PluginError("Plugin could not open its budget settings. Check its compatibility.", code="budget_plugin_startup_failed", plugin_id=plugin.id) from None
            bound.append(resolved)
        return PluginRegistry(tuple(bound))

    def bind_branding(self, selected=None):
        """Create independent artwork hooks without granting budget authority."""
        selected = set(selected) if selected is not None else {plugin.id for plugin in self._plugins}
        bound = []
        for plugin in self._plugins:
            if plugin.id not in selected or plugin.branding_factory is None:
                bound.append(plugin)
                continue
            try:
                if any(getattr(plugin, name) is not None for name in (
                    "bind", "migrate_state", "budget_connection", "categorization", "bank", "bank_ui", "storage", "ui", "interface", "file_import", "insights", "export",
                )):
                    raise ValueError()
                resolved = plugin.branding_factory()
                if type(resolved) is not Plugin or (resolved.id, resolved.api_version, resolved.display_name) != (plugin.id, plugin.api_version, plugin.display_name) or resolved.branding_factory is not None:
                    raise ValueError()
                if any(getattr(resolved, name) is not None for name in (
                    "bind", "migrate_state", "budget_connection", "categorization", "bank", "bank_ui", "storage", "ui", "interface", "file_import", "insights", "export",
                )) or resolved.contract != plugin.contract or contract_for(resolved) != contract_for(plugin):
                    raise ValueError()
            except Exception:
                raise PluginError("Plugin artwork could not open its independent cache hooks. Reinstall or disable the plugin.",
                                  code="branding_startup_failed", plugin_id=plugin.id) from None
            bound.append(resolved)
        return PluginRegistry(tuple(bound))

    def describe(self) -> tuple[PluginDescription, ...]:
        return tuple(
            PluginDescription(
                id=plugin.id,
                display_name=plugin.display_name,
                api_version=plugin.api_version,
                has_categorization=plugin.categorization is not None,
                has_insights=plugin.insights is not None,
                has_export=plugin.export is not None,
                has_bank=plugin.bank is not None,
                has_storage=plugin.storage is not None,
                has_ui=plugin.ui is not None,
                has_bank_logos=plugin.bank_logos is not None,
                has_file_import=plugin.file_import is not None,
                has_settings=plugin.settings is not None,
                has_merchant_logos=plugin.merchant_logos is not None,
                kinds=tuple(
                    name
                    for name, enabled in (
                        ("user_interface", plugin.ui is not None or plugin.interface is not None),
                        ("storage", plugin.storage is not None),
                        ("data_ingestion", plugin.bank is not None or plugin.file_import is not None),
                        ("reporting", plugin.insights is not None or plugin.export is not None),
                        ("automation", plugin.categorization is not None),
                        ("branding", plugin.bank_logos is not None or plugin.merchant_logos is not None),
                    )
                    if enabled
                ),
                capabilities=contract.provides,
                requirements=contract.requires,
                lifecycle=contract.lifecycle,
                authority=contract.authority,
                state_version=contract.state_version,
                legacy=plugin.contract is None,
            )
            for plugin in self._plugins
            for contract in (contract_for(plugin),)
        )

    def bank_plugins(self) -> tuple[Plugin, ...]:
        """Return enabled descriptors; the host supplies scoped contexts and owns lifecycle."""
        return tuple(plugin for plugin in self._plugins if plugin.bank is not None)

    def interface_plugins(self) -> tuple[Plugin, ...]:
        """Transport interfaces may coexist with the selected visual interface."""
        return tuple(plugin for plugin in self._plugins if plugin.interface is not None)

    def file_import_plugins(self) -> tuple[Plugin, ...]:
        """Return enabled parsers without calling them or giving them ledger access."""
        return tuple(plugin for plugin in self._plugins if plugin.file_import is not None)

    def configure_logo_caches(self, home: Path) -> None:
        """Give active branding plugins their own cache path, without runtime configuration."""
        for plugin in self._plugins:
            if plugin.bank_logos is None or plugin.bank_logos.configure_cache is None:
                continue
            try:
                if not valid_plugin_name(plugin.id):
                    raise ValueError("Invalid plugin ID")
                plugin.bank_logos.configure_cache(home / "cache" / "plugins" / plugin.id)
            except Exception:
                raise PluginError(
                    "Bank logo cache could not start. Check local file permissions or disable the plugin.",
                    code="logo_cache_startup_failed",
                    plugin_id=plugin.id,
                ) from None

    def _settings_plugin(self, plugin_id: str) -> Plugin:
        if valid_plugin_name(plugin_id):
            plugin = next((p for p in self._plugins if p.id == plugin_id), None)
            if plugin is not None:
                return plugin
        raise PluginError("Plugin settings are not available.", code="unavailable")

    def settings(self, plugin_id: str) -> dict:
        """Read bounded plain-text status only for an active plugin, without ledger context."""
        plugin = self._settings_plugin(plugin_id)
        if plugin.settings is None:
            return {"insights": (), "actions": ()}
        try:
            settings = _copy_record(plugin.settings, PluginSettings)
            output = settings.read()
            if type(output) is not tuple or len(output) > 50:
                raise ValueError("Settings output must be a tuple of at most 50 records.")
            return {
                "insights": tuple(_copy_insight(row) for row in output),
                "actions": tuple(_copy_record(action, PluginAction) for action in settings.actions),
            }
        except Exception:
            raise PluginError(
                "Plugin settings could not be read. Disable the plugin or contact its author.",
                code="hook_failed",
                plugin_id=plugin.id,
            ) from None

    def settings_action(self, plugin_id: str, action_id: str) -> str:
        """Only advertised action IDs may enter a plugin's action handler."""
        plugin = self._settings_plugin(plugin_id)
        if not valid_plugin_name(action_id) or plugin.settings is None:
            raise PluginError("Plugin action is not available.", code="unavailable")
        try:
            settings = _copy_record(plugin.settings, PluginSettings)
        except Exception:
            raise PluginError(
                "Plugin settings could not be read. Disable the plugin or contact its author.",
                code="hook_failed",
                plugin_id=plugin.id,
            ) from None
        if not any(action.id == action_id for action in settings.actions):
            raise PluginError("Plugin action is not available.", code="unavailable")
        try:
            message = settings.act(action_id)
            if type(message) is not str or not 0 < len(message) <= 2000:
                raise ValueError("Plugin action message must be plain text within 2000 characters.")
        except Exception:
            raise PluginError(
                "Plugin action could not complete. Retry or contact its author.",
                code="hook_failed",
                plugin_id=plugin.id,
            ) from None
        with self._logo_lock:
            self._logo_generations[plugin_id] += 1
            for key in tuple(self._logo_cache):
                if key[0] == plugin_id:
                    del self._logo_cache[key]
        return message

    def bank_logo_provider(self, plugin_id: str | None = None):
        """Public attribution for the first enabled explicit-website artwork provider."""
        return next(({
            "id": plugin.id, "display_name": plugin.display_name,
            "provider_name": plugin.bank_logos.provider_name,
            "provider_url": plugin.bank_logos.provider_url,
        } for plugin in self._plugins
            if (plugin_id is None or plugin.id == plugin_id)
            and plugin.bank_logos is not None and plugin.bank_logos.resolve_domain is not None), None)

    def bank_logo(self, institution: str, *, website: str | None = None) -> tuple[str, str] | None:
        """Only public institution text or an explicitly supplied hostname reaches hooks."""
        if website:
            try:
                hostname = urlsplit(bank_website(website)).hostname
            except ValueError:
                return None
            for plugin in self._plugins:
                if plugin.bank_logos is None or plugin.bank_logos.resolve_domain is None:
                    continue
                try:
                    key = plugin.bank_logos.resolve_domain(hostname)
                    if valid_plugin_name(key):
                        return plugin.id, key
                except Exception:
                    pass
        if type(institution) is not str or not institution or len(institution) > 200:
            return None
        for plugin in self._plugins:
            if plugin.bank_logos is None:
                continue
            try:
                key = plugin.bank_logos.resolve(institution)
                if valid_plugin_name(key):
                    return plugin.id, key
            except Exception:
                pass  # Optional branding must never break a budget page or leak errors.
        return None

    def logo_image(self, plugin_id: str, key: str) -> LogoImage | None:
        """Bounded, single-flight icon cache; failures retry after five minutes."""
        if not valid_plugin_name(plugin_id) or not valid_plugin_name(key):
            return None
        plugin = next((p for p in self._plugins if p.id == plugin_id), None)
        if plugin is None or plugin.bank_logos is None:
            return None
        if plugin.bank_logos.configure_cache is not None:
            # Persistent cache owners enforce their own fetched-at expiry and
            # flush behavior. A second host cache would hide their invalidation.
            try:
                result = plugin.bank_logos.fetch(key)
                return _copy_record(result, LogoImage) if result is not None else None
            except Exception:
                return None
        return self._cached_logo_image((plugin_id, "bank", key), plugin.bank_logos.fetch)

    def merchant_logo_image(self, plugin_id: str, key: str) -> LogoImage | None:
        """Fetch an enabled bank provider's artwork without passing ledger context."""
        if not valid_plugin_name(plugin_id) or not valid_merchant_logo_key(key):
            return None
        plugin = next((p for p in self._plugins if p.id == plugin_id), None)
        if plugin is None or plugin.merchant_logos is None:
            return None
        return self._cached_logo_image((plugin_id, "merchant", key), plugin.merchant_logos.fetch)

    def _cached_logo_image(self, cache_key, fetch) -> LogoImage | None:
        plugin_id = cache_key[0]
        with self._logo_lock:
            cached = self._logo_cache.get(cache_key)
            if cached is not None and cached[0] > monotonic():
                self._logo_cache.move_to_end(cache_key)
                return cached[1]
        # A bounded set of fetch locks coalesces requests for one bank without
        # holding the cache lock during network I/O or delaying cached icons.
        with self._logo_fetch_locks[hash(cache_key) % len(self._logo_fetch_locks)]:
            with self._logo_lock:
                cached = self._logo_cache.get(cache_key)
                if cached is not None and cached[0] > monotonic():
                    self._logo_cache.move_to_end(cache_key)
                    return cached[1]
                generation = self._logo_generations[plugin_id]
            try:
                result = fetch(cache_key[2])
                image = _copy_record(result, LogoImage) if result is not None else None
            except Exception:
                image = None
            with self._logo_lock:
                if generation == self._logo_generations[plugin_id]:
                    self._logo_cache[cache_key] = (monotonic() + (86400 if image else 300), image)
                    self._logo_cache.move_to_end(cache_key)
                    while len(self._logo_cache) > 128:
                        self._logo_cache.popitem(last=False)
            return image

    def storage_plugin(self, plugin_id: str) -> Plugin:
        """Resolve one selected backend descriptor without constructing its storage."""
        if not valid_plugin_name(plugin_id):
            raise PluginError(
                "WHAB_STORAGE must name a lowercase storage plugin.",
                code="invalid_storage_configuration",
            )
        storage = tuple(plugin for plugin in self._plugins if plugin.storage is not None)
        if len(storage) > 1:
            raise PluginError(
                "Multiple storage plugins are enabled. Keep only WHAB_STORAGE's selected backend.",
                code="multiple_storage_plugins",
                plugin_id=plugin_id,
            )
        selected = next((plugin for plugin in self._plugins if plugin.id == plugin_id), None)
        if selected is None:
            raise PluginError(
                f"Storage plugin '{plugin_id}' is not enabled. Install it and select it with WHAB_STORAGE.",
                code="missing_storage_plugin",
                plugin_id=plugin_id,
            )
        if selected.storage is None:
            raise PluginError(
                f"Plugin '{plugin_id}' does not provide storage. Select a storage-capable plugin with WHAB_STORAGE.",
                code="invalid_storage_plugin",
                plugin_id=plugin_id,
            )
        return selected

    def ui_plugin(self, plugin_id: str) -> Plugin:
        """Resolve the selected browser interface without loading unselected UI code."""
        if not valid_plugin_name(plugin_id):
            raise PluginError(
                "WHAB_UI must name a lowercase user interface plugin, or be empty for headless mode.",
                code="invalid_ui_configuration",
            )
        interfaces = tuple(plugin for plugin in self._plugins if plugin.ui is not None)
        if len(interfaces) > 1:
            raise PluginError(
                "Multiple user interface plugins are enabled. Keep only WHAB_UI's selected interface.",
                code="multiple_ui_plugins",
                plugin_id=plugin_id,
            )
        selected = next((plugin for plugin in self._plugins if plugin.id == plugin_id), None)
        if selected is None:
            raise PluginError(
                f"User interface plugin '{plugin_id}' is not enabled. Install it and select it with WHAB_UI.",
                code="missing_ui_plugin",
                plugin_id=plugin_id,
            )
        if selected.ui is None:
            raise PluginError(
                f"Plugin '{plugin_id}' does not provide a user interface. Select a UI-capable plugin with WHAB_UI.",
                code="invalid_ui_plugin",
                plugin_id=plugin_id,
            )
        return selected

    def insights(self, snapshot: BudgetSnapshot, *, plugin_ids=None) -> tuple[PluginInsightResult, ...]:
        results = []
        for plugin in self._plugins:
            if plugin.insights is None or (plugin_ids is not None and plugin.id not in plugin_ids):
                continue
            try:
                versions = {row.version for row in contract_for(plugin).provides if row.name == "reporting.insights"}
                visual = bool(versions & {2, 3})
                contributors = 3 in versions
                daily = 4 in versions
                output = plugin.insights(copy_snapshot(snapshot, include_spending=visual, include_contributors=contributors,
                                                       include_daily=daily, include_cash=6 in versions))
                if type(output) is not tuple or len(output) > 50:
                    raise ValueError("Insight output must be a tuple of at most 50 records.")
                insights = tuple(_copy_insight(row, include_chart=visual, include_contributors=contributors, include_daily=daily, include_calendar=5 in versions,
                                               include_cash=6 in versions) for row in output)
                if sum(row.chart is not None or row.daily_chart is not None or row.calendar is not None or row.cash_flow is not None for row in insights) > 1:
                    raise ValueError("Each Insights plugin may return at most one chart.")
                for row in insights:
                    if row.cash_flow:
                        _validate_cash_flow(snapshot, row.cash_flow)
                    if row.calendar:
                        calendar = row.calendar
                        if calendar.month != snapshot.month or calendar.currency != snapshot.currency:
                            raise ValueError("The calendar must match the snapshot month and currency.")
                        dates = {t.id: t.date for t in snapshot.transactions}
                        if any(dates.get(identifier) != f"{snapshot.month}-{index:02d}"
                               for index, day in enumerate(calendar.days, 1) for identifier in day.transactions):
                            raise ValueError("Calendar entries must reference transactions on the same day.")
                    if row.daily_chart and (snapshot.daily_spending is None or row.daily_chart.currency != snapshot.currency
                                            or row.daily_chart.month != snapshot.daily_spending.focus.month
                                            or len(row.daily_chart.focus) != len(snapshot.daily_spending.focus.values)):
                        raise ValueError("The daily chart must match the requested currency and focus month.")
                chart = next((row.chart for row in insights if row.chart is not None), None)
                if chart is not None and (chart.currency != snapshot.currency or chart.months != tuple(row.month for row in snapshot.spending)):
                    raise ValueError("The chart must match the snapshot's currency and spending months.")
            except Exception as error:
                if type(error) is PluginError and error.code == "insight_range_too_large":
                    detail = "Too much transaction detail in this range. Choose fewer months or narrow the filters."
                else:
                    detail = "Plugin insights could not be generated. Disable the plugin or contact its author."
                results.append(
                    PluginInsightResult(
                        plugin_id=plugin.id,
                        display_name=plugin.display_name,
                        insights=(),
                        error=detail,
                    )
                )
            else:
                results.append(PluginInsightResult(plugin.id, plugin.display_name, insights))
        return tuple(results)

    def export(self, plugin_id: str, snapshot: BudgetSnapshot) -> ExportTable:
        if not valid_plugin_name(plugin_id):
            raise PluginError("Choose an enabled plugin export.", code="unavailable")
        plugin = next((plugin for plugin in self._plugins if plugin.id == plugin_id), None)
        if plugin is None or plugin.export is None:
            raise PluginError(
                "This plugin export is not enabled. Check WHAB_PLUGINS and restart WHAB.",
                code="unavailable",
                plugin_id=plugin_id,
            )
        try:
            output = plugin.export(copy_snapshot(snapshot))
            return _copy_record(output, ExportTable)
        except Exception:
            raise PluginError(
                "Plugin export could not be generated. Disable the plugin or contact its author.",
                code="hook_failed",
                plugin_id=plugin.id,
            ) from None


def _load_descriptors(
    enabled: tuple[str, ...],
    entrypoints: Sequence[metadata.EntryPoint] | None = None,
    *, _worker=False,
) -> tuple[Plugin, ...]:
    """Validate named descriptors without resolving an incomplete capability selection.

    Composition must call ``resolve_plugins`` or construct ``PluginRegistry``
    with the complete selection before binding budgets or invoking factories.
    An empty tuple imports no plugins.
    """
    if type(enabled) is not tuple or any(not valid_plugin_name(name) for name in enabled):
        raise PluginError(
            "WHAB_PLUGINS must contain comma-separated lowercase plugin names.",
            code="invalid_configuration",
        )
    if len(set(enabled)) != len(enabled):
        raise PluginError(
            "WHAB_PLUGINS contains a duplicate name. Keep each enabled plugin name once.",
            code="duplicate_configuration",
        )
    if not enabled:
        return ()
    if entrypoints is None:
        try:
            entrypoints = metadata.entry_points(group=ENTRYPOINT_GROUP)
        except Exception:
            raise PluginError(
                "Installed plugin metadata could not be read. Check your Python environment.",
                code="discovery_failed",
            ) from None

    selected = []
    # Resolve every configured name before importing any code: never choose an ambiguous plugin.
    for name in enabled:
        matches = [
            entry for entry in entrypoints if entry.group == ENTRYPOINT_GROUP and entry.name == name
        ]
        if not matches:
            raise PluginError(
                f"Plugin '{name}' is not installed. Install its package or remove it from WHAB_PLUGINS.",
                code="missing",
                plugin_id=name,
            )
        if len(matches) != 1:
            raise PluginError(
                f"Plugin '{name}' is registered more than once. Remove the duplicate installed package.",
                code="duplicate_entrypoint",
                plugin_id=name,
            )
        selected.append((name, matches[0]))

    plugins = []
    for name, entry in selected:
        try:
            if not _worker and isinstance(entry, metadata.EntryPoint) and entry.dist is not None:
                from .process_worker import PluginProcess

                process = PluginProcess(name)
                descriptor = process.descriptor
                from whab.hosting import current_owner
                if current_owner() is not None:
                    from .on_demand import release_stateless
                    descriptor = release_stateless(process, descriptor)
            else:
                # Explicit injected descriptors are test doubles. Real installed
                # entry points execute exclusively inside their owned worker.
                descriptor = entry.load()
        except Exception:
            for loaded in plugins:
                if loaded._process is not None:
                    loaded._process.close()
            raise PluginError(
                f"Plugin '{name}' could not be loaded. Check its installation or disable it.",
                code="load_failed",
                plugin_id=name,
            ) from None
        if type(descriptor) is not Plugin:
            raise PluginError(
                f"Plugin '{name}' must export a WHAB Plugin descriptor. Contact its author.",
                code="invalid_descriptor",
                plugin_id=name,
            )
        # Revalidate even a descriptor created by bypassing frozen-dataclass safeguards.
        try:
            descriptor = _copy_record(descriptor, Plugin)
        except Exception:
            raise PluginError(
                f"Plugin '{name}' has an invalid descriptor. Contact its author.",
                code="invalid_descriptor",
                plugin_id=name,
            ) from None
        if descriptor.id != name:
            raise PluginError(
                f"Plugin '{name}' must use the same descriptor ID and entry-point name.",
                code="id_mismatch",
                plugin_id=name,
            )
        if descriptor.api_version != API_VERSION:
            raise PluginError(
                f"Plugin '{name}' requires an unsupported API version. Install an API v1 plugin or disable it.",
                code="incompatible_api",
                plugin_id=name,
            )
        plugins.append(descriptor)
    return tuple(plugins)


def load_descriptors(enabled, entrypoints=None, *, _worker=False):
    """Discover actual installed code in owned children; injected doubles stay local."""
    if _worker:
        return _load_descriptors(enabled, entrypoints, _worker=True)
    from .process_worker import discovery_scope

    with discovery_scope():
        return _load_descriptors(enabled, entrypoints)


def load_plugins(enabled, entrypoints=None, *, _worker=False):
    if _worker:
        return _resolve_plugins(enabled, entrypoints, _worker=True)
    from .process_worker import discovery_scope

    with discovery_scope():
        return _resolve_plugins(enabled, entrypoints)


def _resolve_plugins(
    enabled: tuple[str, ...],
    entrypoints: Sequence[metadata.EntryPoint] | None = None,
    *, _worker=False,
) -> PluginRegistry:
    """Load and resolve one complete selection before hooks or factories execute."""
    descriptors = load_descriptors(enabled, entrypoints, _worker=_worker)
    if entrypoints is not None:
        from .manifests import validate_dependencies

        validate_dependencies(enabled, entrypoints)
    return PluginRegistry(descriptors)
