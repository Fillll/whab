# WHAB architecture

**Current implementation.** WHAB is a local Python application with plugins for visual presentation, persistence, bank providers and reporting. Fresh runtimes select SQLite with CLI access; Web and Plaid are opt-in. Existing homes retain their selections and historical defaults. The core app assembles descriptors through SDK protocols. Headless mode keeps APIs and storage without rendering pages. Reports use scoped read-only snapshots; bank imports use their normalized atomic ingestion contract. Portable containers carry a plugin manifest and plugin-owned payloads, while trusted interface adapters expose validated ledger operations. Local storage can carry its database; remote connection containers leave financial data on the server. The [budget and plugin model](target-architecture.md) describes feature ownership and capability families; the [Mermaid diagram](../../architecture.md) shows those boundaries around the financial core.

## Accepted decisions

These are the durable choices behind the current implementation. Change their documented contracts deliberately and update the owning regressions when a decision changes.

| Decision | Reason and contract |
| --- | --- |
| Financial rules remain in the domain core | Replacing a UI, provider or backend must preserve money, currency and budgeting rules. See [financial invariants](#financial-invariants). |
| Installed plugin implementations execute in owned child processes | Discovery, rendering, settings and feature hooks use [scoped process messages](plugin-processes.md); the host retains financial validation, access checks and recovery. |
| All plugin workers use authenticated loopback HTTPS | One core-owned private broker provides per-instance credentials and verified TLS before application startup. SDK capability scope and native financial receipts remain authoritative. See [plugin transport](plugin-processes.md#authentication-and-bootstrap). |
| Install code per environment; own saved state per budget | A plugin package can serve several budgets without sharing their models, settings, sessions or files. See [budget isolation](#budget-isolation-verification). |
| The budget host is the authority for remote operations | Clients use public commands and queries with revisions and bounded retry receipts; bank credentials and categorization execution remain at the authority. See the [remote contract](plugins.md#remote-interface-and-client). |
| Render pages in Python and keep browser JavaScript small | The selected UI owns presentation and interaction while core owns financial decisions. No Node build or React runtime is required; Node is used for browser-module tests. See [web acceptance checks](../app/plugins/interface/web/README.md#ui-acceptance-criteria). |
| Require HTTPS and explicit certificate trust | Transport encryption applies to every route; local access, bearer authorization and webhook signatures retain their separate checks. See [the web boundary](#web-boundary) and [local HTTPS](usage.md#local-https). |
| Keep AI optional and expose tools for external agents | People and external agents must be able to perform supported budgeting work without a WHAB-managed model or AI account. Built-in inference is an optional assistant to explicit, validated operations. See [optional AI and external agents](#optional-ai-and-external-agents). |

The [categorization plan](automatic-categorization-plan.md) is a historical delivery record. Current behavior belongs in the owning plugin README and public SDK guide; proposed experiments there are not additional runtime requirements.

## Optional AI and external agents

Accepted on November 1, 2026. WHAB is intended to work almost fully without AI and to serve as a budgeting tool for a larger external AI agent. That agent brings its own reasoning and provider access. It should not need a second model, AI account or credential connection inside WHAB to inspect financial data or apply a decision it has already made.

For each feature that can operate on explicit user or agent decisions, provide a path that uses no model and no AI credentials. Local machine learning is optional too: avoiding a cloud provider must not require training a Random Forest. Keep built-in AI available as an opt-in convenience for people who want it.

- **Subscriptions:** manual subscription/non-subscription labels and billing intervals must be sufficient for saved plans and cost reports. A person or external agent can supply those decisions without selecting a model, granting inference consent or enabling AI credentials. AI classification is optional; the absence or disabling of its provider must not block manual labels or reports.
- **Transaction categories:** people and agents assign existing budget categories through the ordinary validated transaction-edit operations. Neither LLM categorization nor Random Forest is required. Suggestion generation and acceptance remain separate from explicit category assignment and transaction review.
- **Agent access:** expose relevant reads and explicit mutations through documented, machine-usable interfaces. CLI tools and API adapters should call the same public services and plugin contracts as other interfaces. An agent must not need browser automation, direct database edits or changes to private plugin files to perform a supported operation. Credentials for ordinary access and authorization remain separate from AI-provider credentials.
- **Dependencies and data:** a feature's deterministic operations must not require an AI package, active provider or network inference. Put provider-specific behavior behind an optional, explicitly selected integration with declared public dependencies. Do not work around plugin dependency validation with undeclared imports. Disabling inference preserves saved user decisions and reports; paid requests require an explicit AI action or an explicitly enabled automation policy.
- **Correctness and ownership:** external agent decisions use the same budget/workspace targeting, currency checks, stale-data checks, authorization and retry guarantees as equivalent user actions. Model output is input to validation, never a substitute for financial rules. Core owns financial invariants, the host/SDK owns shared access contracts, and concrete plugins own replaceable inference and feature-specific labels/reports.

Implementation in WHAB 2.52 follows this decision through the following interfaces:

| Area | Current implementation and remaining work |
| --- | --- |
| Transaction categories | Manual assignment works with both categorizers disabled. The public ledger `edit_transaction` command accepts `categoryId`; the [remote interface](plugins.md#remote-interface-and-client) and independent [CLI Interface plugin](../app/plugins/interface/cli/README.md) expose validated ledger operations. The launch/bootstrap command remains separate. |
| Subscriptions | [Subscriptions](../app/plugins/automation/subscriptions/README.md) owns manual labels, deterministic matching and reports without AI dependencies. Its public `report` and `set_label` feature operations are available through the remote API and CLI. A separate [AI companion](../app/plugins/automation/subscriptions-ai/README.md) owns optional inference and background scans, and depends on Subscriptions and AI credentials. Existing state remains in the original namespace through the public integration API. |
| Built-in AI | [AI credentials](../app/plugins/automation/ai-credentials/README.md), [LLM categorization](../app/plugins/automation/llm-categorization/README.md) and [Random Forest](../app/plugins/automation/random-forest-categorization/README.md) remain optional integrations. Existing saved selections and model/label data must survive changes to their dependency structure. |
| Discoverability | WHAB 2.53 requires packaged [operation documentation](plugins.md#operation-documentation) for all maintained and teaching plugins and new external projects. The CLI exposes it through offline `--help` and `describe --json`; authenticated authority discovery adds current enablement and the running HTTP OpenAPI contract. Access boundaries remain explicit and unchanged. |

New features and material changes to existing features should be reviewed against this decision. Where a useful no-model operation is still missing, record that limitation in the owning contract rather than presenting AI as a necessary part of budgeting.

## Choosing the owner of a change

Before implementing a feature, answer these questions and record the conclusion in the PR:

1. Is this a financial rule that must hold with every interface, provider and storage implementation? Put the rule in the financial domain core; express outside needs through ports and immutable domain records.
2. Is this shared composition, discovery, dependency validation, installation, lifecycle, access control or compatibility? Put the generic contract in the SDK/host outside the financial core. Do not put concrete providers or presentation in the host.
3. Is the behavior replaceable or specific to an adapter? Extend the owning plugin. Choose its primary category: Interfaces, Ingestion, Insights, Storage, Automation or Extensions. A plugin can expose several capabilities while keeping one owner.
4. Does it require another plugin? Prefer a public capability requirement when interchangeable providers suffice. Declare an explicit plugin ID and compatible package-version range in `plugin.json` when the named implementation is actually required. Keep Python distribution requirements aligned. Do not invent dependencies merely because plugins cooperate.
5. Could a different interface, storage or provider replace this implementation without changing financial correctness? If not, recheck whether a domain invariant or shared port is in the wrong layer.

Plugins remain independently packaged and versioned, and may depend on other plugins. Cross-plugin work uses public SDK contracts; importing another plugin's implementation or reading its private namespace is unsupported. Installation is environment-wide, activation and saved state belong to each budget, and disabling retains saved data. A remote client talks to a server in another environment; that relationship is configuration, not an instruction to install the server locally.

The host owns marketplace dependency resolution and package preparation; the Web interface plugin owns its layout and controls. All six plugin categories stay visible, and unavailable portable-budget plugins are reported separately from installed plugins. See [plugin dependency manifests](plugins.md#plugin-dependency-manifests).

## Package map

| Package | Owns | Depends on |
| --- | --- | --- |
| `whab.domain` | Integer money, calendar validation, normalized import records, public transaction projections and envelope calculations | Python standard library and other domain modules |
| `whab.storage.bank` | Generic provider identities and scoped Item/import operations | Domain records and public storage protocols |
| `whab_plugin_sqlite` | Bundled storage descriptor, SQLite upgrades, fictional seeding, coherent reads and transactional mutations | Domain rules; plugin SDK for its descriptor/context |
| `whab_plugin_plaid` | Bundled plugin descriptor, provider mapping, token encryption, Link, synchronization, webhooks and provider UI | Domain records and public plugin contracts |
| `whab_plugin_web` | Default visual descriptor, view models, icons, templates, styles and browser controls | Domain presentation inputs and public plugin SDK |
| `whab_plugin_ynab` | Local YNAB archive parsing, import preview and controls | Domain import records and public plugin SDK |
| `whab_plugin_bank_logos` | Curated institution lookup, public icons and cache | Public branding/settings contracts |
| `whab_plugin_server` | HTTPS bearer-authorized API interface for public ledger operations | Public interface/service contracts |
| `whab_plugin_client` | Remote storage adapter and portable connection payload | Public storage/remote protocol contracts |
| `whab_plugin_random_forest_categorization` | Budget-scoped model training, data-only models and provisional category predictions | Public categorization and budget-context contracts |
| `whab_plugin_example` | Separately installed developer teaching report/export | Public immutable report snapshots |
| `whab.web` | Host ledger/page/plugin/bank routes, schemas, middleware, safe errors, CSV and scoped projections | Domain records, generic bank facade and public plugin SDK |
| `whab.plugins` | Public API v1, kinds, selectors, UI/storage/bank protocols and reporting hooks | Python standard library and domain records/errors |
| `whab.services` | Budget-scoped validated ledger commands, coherent queries, revisions and retry receipts | Domain records and storage protocols |
| `whab.budgets` | Data-only bundles, budget manifests, saved copies and active-budget lifecycle | Domain portable records and public plugin contracts |
| `whab.app` | Component construction, dependency injection, router assembly, assets and lifespan cleanup | Domain rules, host transport and public plugin contracts |
| `whab.config` / `whab.__main__` | Runtime configuration and local launch command | Environment/configuration and application composition |

Application source paths in this guide are relative to `whab/app/`. Native platform launchers live alongside it in `whab/launchers/` and manage installation and process lifecycle through the application CLI; financial rules and data access stay in the application. Core packages live under `src/whab` and ship only in the host/core `whab` wheel. Each concrete plugin lives in `plugins/<category>/<id>/src/<package>/`, with its own `pyproject.toml`, `CHANGELOG.md`, `tests/` and `README.md` alongside. Web assets are package data in the independently distributed `whab_plugin_web` plugin, bank-specific resources in `whab_plugin_plaid`, and local import controls in `whab_plugin_ynab`. The host's `bundled` extra and `scripts/install.py` install the [supported plugin set](../app/plugins/README.md#supported-plugins); they do not embed plugins in the host wheel. The teaching example is separately installed and hidden from ordinary Settings. Random Forest and LLM categorization are optional Automation plugins; enable at most one per budget. LLM inference and credential handling belong to its plugin, while eligibility, provisional suggestions and manual review remain host-owned. There are no concrete Extension or production Insight plugins yet. The public `whab.plugins` package remains the SDK and host runtime, distinct from the contributor folders. File parsers receive bytes only; guarded host routes validate results and delegate atomic migrations to the optional storage import capability. See [CONTRIBUTING.md](../app/CONTRIBUTING.md) for development and test ownership.

`domain.budget.calculate_workspace` projects a plain ledger state into a monthly view without querying a database or provider. `ensure_assignment_allowed` takes an explicit as-of month. Domain modules must stay independent of web, storage, configuration, providers and plugin runtimes.

`domain.commands` applies manual account, transaction, review and allocation rules to plain ledger state. Storage supplies identifiers and explicit time context, then commits the validated changes atomically; the financial behavior stays in the shared core.

`domain.accounts.account_balance_position`, exported through `whab.plugins`,
projects existing source conventions into owned-positive/owed-negative minor
units and current/stale/estimated/unavailable evidence. Core account summaries
reuse it and include only current positions. Web formats the same projection in
the sidebar and Accounts rows. YNAB signed estimates retain their sign and never
become verified totals because of absent legacy flags. This is a read-only
projection; stored balance conventions, transaction signs and funding rules do
not change. A shared helper is needed here so UI rows and domain totals cannot
apply different interpretations to the same imported record.

`domain.imports` defines the provider-neutral account, transaction and change records accepted by the ledger. Bank adapters normalize payloads; storage backends validate normalized records and merge current annotations inside their transaction. Domain rules import no plugin or adapter runtimes. App, host web, the generic bank facade and plugin runtime import no concrete storage, bank or visual implementation. Generic bank routes call `BankService`, public ledger operations pass through `LedgerService`, and page transport calls the selected UI's context builder. `LedgerService` validates the command vocabulary and serializes mutations over the selected `StorageBackend`; backends retain atomic persistence, referential validation and ingestion guarantees.

See [CLI-first host lifecycle](host-lifecycle.md) for temporary hosts, authenticated local control, optional persistent interfaces and scheduled bank work.

## Composition and runtime files

`app.create_app` accepts injected settings, backend, plugin registry and bank services, or constructs the selected defaults. For the original workspace and initial CLI budget creation, `WHAB_STORAGE` selects the required primary storage factory, defaulting to `sqlite`. An opened portable budget takes storage and optional selections from its manifest; Settings creates new SQLite budgets. The host loads required storage alongside the budget's available optional plugins. There is no silent fallback when a chosen backend is missing or fails. The storage factory receives `StorageContext(home, environment, config)` and returns a `StorageBackend`. Bank factories receive provider-scoped facades over that backend. Shutdown and startup-failure cleanup close created bank services before the owned backend; tests retain ownership of injected stores.

`WHAB_UI` selects an optional server-rendered visual descriptor; fresh homes default to no visual interface, while existing data homes retain the historical `web` default unless explicitly configured. `WHAB_UI=` selects headless mode: the root page and core static mount are absent, while guarded APIs remain. `UserInterface` supplies template/static directories and a `build_context` callable. The host owns Jinja transport and injects enabled plugin panels/outputs; the chosen interface owns the resulting visual layout. Trusted `Interface` factories can contribute transport routes using a scoped `InterfaceContext`; shared host access policy and cleanup still apply. The bundled `server` plugin uses this capability for the public remote command protocol. Server-rendered `UserInterface` remains independently selectable, and `WHAB_UI=` omits visual pages.

The host validates register scope, filter and sort intent and verifies each
returned page. Web owns heading controls, arrows and URL presentation. Storage
can implement [bounded register queries](plugins.md#bounded-register-queries)
to filter, count and order the complete selection before paging. The host
supplies tag ranks and receipt membership so the storage plugin needs no
access to other plugins' data. Older stores retain the complete projection
and host sort. Native register rendering can reuse compiled templates for
identical UI resources. Each request supplies fresh data and context.

By category detail can request [compact report inputs](plugins.md#category-report-reads).
The host validates dates and filters, applies the range limit, and assembles
monthly results including empty months. Storage can combine a bounded scan
with the core expense calculation before sending totals across the worker
boundary. Other reports that use individual transactions keep their existing
read paths. The UI can opt into separate metadata for the anchor month.
Only compiled visual resources can be reused across report requests.

The streamed Insights gallery sends current totals immediately. It waits 300 ms
before starting the history projection so a quick exit can cancel that work
before it takes the shared ledger lock. The wait holds no worker thread or
ledger lock. Direct report requests and ordinary page loads skip this wait.

Page composition shares each provider’s bank connection listing between its status
summary and panel within that request. The next page or status request reads again;
bank connection status stays scoped to that request. Concrete backends own
targeted reads behind the existing storage callbacks; this optimization adds no SDK API.

The optional `UserInterface.budget_months` requests 1–12 consecutive core workspace projections for budget pages; its default of 1 preserves existing interfaces. `LedgerService.workspace_periods` obtains those public projections under its shared local command lock using the unchanged storage query contract. The host selects each period's currency before supplying `data['periods']` to a multi-month interface. With `lightweight_budget`, core supplies the selected currency's envelope rows, funding and rollover flags, review count and uncategorized totals without the register. SQLite can reuse one such summary per store after checking its read identity, local changes and external commits in a snapshot. Full workspace and register reads remain independent. The web plugin requests the visible periods (three by default) and owns their layout, month labels, colors and editing controls. It does not own rollover, card reserves, available funding or assignment validation.

Monthly funding and carryover belong to core. Each currency projection reconstructs opening eligible cash less credit debt from account snapshots and dated transactions. `summary.carriedIn` is that opening funding less balances already retained in categories. Its components are `carriedInUnassigned`, `carriedInSetAside` and the existing signed `balanceCarryover`; only an incoming Overall balance boundary contributes the last component. Category balances remain in their own rows. The monthly identity is `readyToAssign = income + openingFunding + transferFunding + carriedIn - assignedNextMonth - assigned`. Saved `futureFunding` remains target-month/currency data but now represents an explicit source-month transfer independent of target category plans. The first budget month includes opening funds; old records are retained as explicit transfers. The `monthlyFundingFlow: true` capability distinguishes these semantics from older funding-floor servers.

The outgoing `rolloverMode`, incoming `incomingRolloverMode` and per-currency modes remain core projections. Separate command validation uses monthly funding and conservative cash capacity (`fundingCapacity`) to protect against overspending, unknown balances and future income funding earlier allocations. The web plugin formats the carry-in breakdown and monthly totals, preserves category Carryover columns, and does not derive financial rules from presentation values.

Configuration reads `.env` from `WHAB_HOME`, or from the process's launch directory when no home is set. Environment values override `.env` values. `WHAB_ENV` selects Sandbox or production, with the legacy `PLAID_ENV` setting as its fallback. SQLite files follow that environment:

```text
<runtime home>/
  .env
  plugins.json
  tls/
    ca.crt
    ca.key
    server.crt
    server.key
  data/
    whab-sandbox.sqlite
    whab-production.sqlite
  budgets/
    index-<environment>.json
    <budget-id>/<environment>/
      manifest.json
      plugin-data.whab
      source.json
      data/whab-<environment>.sqlite
```

The SQLite factory owns ledger selection and additive schema migrations. It reopens a single `data/*-{environment}.sqlite` file in place, validating the base schema for a noncanonical filename. It creates the canonical filename shown above only when no matching file exists. Multiple matches fail safely, even if one has the canonical filename. This preserves saved budgets and encrypted connections. Core configuration supplies a home/environment rather than choosing a concrete database file. Other storage plugins own their connection settings and migrations. Selecting a different backend does not automatically transfer the previous ledger. Runtime paths do not derive from the checkout or `site-packages`. Keep the existing home and encryption key when upgrading SQLite. The package and launch command are only `whab`.

`src/whab/__init__.py::__version__` is the host/core version source for its distribution metadata, CLI, FastAPI and About. Each concrete plugin's `pyproject.toml::project.version` and local dated `CHANGELOG.md` own its independent version history. A plugin-only material change updates that plugin alone; host/core/SDK changes update the app, and spanning changes update each affected owner. The full `.venv/bin/python scripts/check.py` gate includes isolated distribution checks for the host, the [supported plugin wheels](../app/plugins/README.md#supported-plugins) and teaching example from an unrelated temporary directory; source-checkout tests alone do not establish that the distribution includes its assets. Use `--quick` during iteration; see the [development runbook](development.md) for check selection and running-installation verification.

The launcher uses native TLS even for localhost. `WHAB_TLS_CERT_FILE` and `WHAB_TLS_KEY_FILE` are paired overrides, with relative paths resolved against the runtime home; defaults are `tls/server.crt` and `tls/server.key`. Setup provisions a private local CA and localhost certificate but never changes OS trust. Missing, invalid, expired or mismatched material fails launch. All incoming requests require HTTPS, and proxy headers are not trusted to bypass that requirement. See [local HTTPS and manual trust](usage.md#local-https).

### Offline host transfer

The host owns [offline transfer](offline-transfer.md). It requires a stopped home and operates before settings, app and worker startup. The optional runtime-only source selection uses one host policy for file inventory and lock discovery in legacy checkouts. Selection is bound into the authenticated export. Destination verification always checks the complete home. Only an authenticated transfer into an unpublished directory can mint filesystem bindings. Storage plugins retain authority over native validation. Live lock and replacement checks are unchanged. A receipt authenticates a destination before its first boot and is deliberately invalid after writes.

## Portable budgets and copies

`whab.budgets` owns a versioned `.whab` container with a required `manifest.json`. Version 2 stores plugin-owned payloads under `plugins/<id>/`, preserving files belonging to disabled or unavailable plugins. Local SQLite storage contributes a database image; the remote client contributes connection JSON and does not automatically fetch the remote ledger. A mandatory `ledger.json` is not part of version 2. Version 1 manifest/ledger JSON bundles remain readable, using `domain.portable` to validate their exact records, references, dates, money and currencies before restoration.

Containers carry data rather than executable plugin packages. Default exports omit credentials. Explicit opt-in can carry a password-encrypted remote access credential bound to its public target; bank-provider tokens and encryption keys remain local/server-only. Machine credentials are used only for an approved matching remote target. Container loading validates paths, sizes, manifest compatibility and plugin payloads before activation.

An opened budget has an isolated runtime and plugin registry. Canonical browser paths select that runtime through a readable budget-name alias. A device-local registry maps aliases to permanent budget IDs and preserves old names across renames. Legacy UUID addresses and the original local budget's `home` alias remain valid; `demo` selects one global fictional sample destination on the startup runtime. Each real budget presents one dataset; internal storage still separates demo and personal workspaces. Budget-scoped pages, APIs, assets and downloads resolve from the address independently of the HttpOnly, SameSite-strict budget cookie. The cookie remains a fallback for root startup and existing unscoped API clients. An explicit `--budget` or `WHAB_BUDGET` launch opens its readable address without requiring a cookie and starts only that selected runtime; `home` is available on ordinary original-runtime launches. The installation supplies executable packages and its visual entry point, while the selected budget supplies its optional feature configuration. Missing optional packages in a portable budget are reported without blocking opening, and their manifest entries and data remain preserved. Required storage and selected UI must be installed and compatible; missing original-workspace selections, duplicate registrations and invalid descriptors fail explicitly. Packages are never installed automatically.

Additional storage destinations save copies of the same portable budget. A failed destination is marked pending without undoing successful copies. Paths and credentials are local configuration rather than portable financial data. Ordinary SQLite runtime files remain supported without requiring existing users to convert their budgets first.

## Budget isolation verification

Every operation is owned by its permanent budget identity, workspace and environment. Models, suggestions and their provenance, training-session IDs, plugin settings/state/files, revisions and retry receipts must never leak between budgets, even when names match or another tab changes the selected-budget cookie. Bind hooks through `BudgetContext`/`Plugin.bind`; use the addressed runtime rather than a process-wide current budget. Keep the original workspace's compatible file location, and preserve disabled or unavailable plugin payloads. A blank budget or a new budget created by an ingestion import starts without the source budget's models, active selection or training session. Opening an existing portable budget preserves its own saved plugin payloads. Demo models and files remain separate from personal data.

Run this verification whenever changing budget creation/import, route or cookie resolution, plugin binding, categorization state, portable files or remote targeting:

1. Use a disposable Sandbox runtime with fictional data and two distinct budgets, A and B. Enable the same plugin where needed; give A reviewed history across several dates/categories and a saved active model, and leave B without a model.
2. Open A and B in separate tabs. Change the selected budget in B, then act through A's explicit address. Confirm A's queries, edits, downloads and plugin settings still target A. Rename a budget and confirm its old alias retains the same identity.
3. Create a blank budget and import a fictional archive as a new budget. Confirm neither can select, rename or delete A's model, advance/cancel A's training session, or generate suggestions from A's model. A must retain its original state. Retry the same import operation and confirm it opens the same new budget.
4. Save/reopen portable budgets and disable/re-enable the plugin. Verify each budget retains only its own files, settings and suggestion history, while unavailable-plugin data survives opening. Check Demo independently.

The executable regressions are [categorization isolation](../app/tests/test_categorization.py), [address and cookie isolation](../app/tests/web/test_budget_urls.py), and [import operations](../app/tests/web/test_file_import_routes.py). For a focused check from `whab/app/`:

```sh
.venv/bin/python -m pytest tests/test_categorization.py tests/web/test_budget_urls.py tests/web/test_file_import_routes.py
```

In particular, retain `test_local_context_isolates_budget_files_and_preserves_default_location`, `test_categorization_rejects_context_from_another_budget`, `test_new_import_and_blank_budget_cannot_use_source_models_or_training_history`, and `test_catalog_download_address_owns_target_and_ignores_other_tab_cookie`. The focused suite complements the full `.venv/bin/python scripts/check.py` gate and the browser recipe above.

<a id="ledger-and-money-contracts"></a>

## Financial invariants

Every backend must keep `demo` and `personal` workspaces separate and preserve environment isolation. Demo data is fictional; personal data begins with categories and no accounts. The bundled SQLite schema initialization applies additive compatibility changes and seeds only missing initial state, preserving saved annotations, cursors and the original budget start month. Storage plugins must provide those behaviors through the public protocol, without requiring core web code to know their schema or database library.

Money is integer currency minor units, with checked-in ISO currency precision in `domain.money`; existing ledgers default to USD cents. Accounts and child categories declare currency, transactions inherit their account currency, and cross-currency category references are rejected. Core computes cash, debt, envelopes, summaries and trends separately by currency without conversion. `calculate_workspace` exposes `summariesByCurrency` and `trendsByCurrency`; the legacy `summary`/`trend` describe USD. `select_currency` creates a homogeneous view for interfaces and reports. Fixed defaults are `YYYY-MM-DD` dates, `$1,234.56` USD and code-prefixed amounts for other currencies. Presentation plugins may replace formatting without changing stored values or core validation.

`domain.categories` owns exactly two levels: deterministic parent group identities and assignable child categories. Stored child IDs and legacy `group` labels remain compatible; public children add `parentId` and `currency`, and `categoryGroups` exposes parent nodes with child leaves. Parents cannot receive transactions, targets or allocations. Parent identities derive from group names; the current API has no parent rename operation.

Explicit `opening_balance` categories identify existing funds and liabilities independently of display names. Posted opening entries in eligible, known, non-stale on-budget cash accounts contribute signed `openingFunding` in their transaction month and ordinary income/spending exclude them. Opening movement is reversed when reconstructing the earlier cash boundary, then added once; later months carry the existing funds. Same-month opening credit debt remains reserved in the opening cash capacity, while future-month debt is reversed until its date. Credit/loan and tracking openings create no opening funding. Account snapshots and stored signed transactions remain unchanged; classification never verifies an imported estimate or creates money. Technical categories forbid targets and every monthly assignment row, including zero rows.

Confirmed transfers require exactly two reciprocal valid legs, never only a category
or provider hint. The financial core validates complete link graphs before review,
classification and reversal. Historical closed/cross-scope matches keep accounts
unchanged. Dated eligible on-budget transfer movement contributes `transferFunding`,
separately from income and spending; same-month budget cash-to-cash pairs net zero.
Credit movement is bounded by debt change and unverified cash cannot create funds.
Read-only audit and explicit guarded repair preserve legacy evidence without
rewriting financial history during upgrade. See the [transfer contract](plugins.md#reviewed-transfer-matching).

Transactions use positive outflows and negative inflows. Pending and transfer transactions do not contribute to cleared spending or envelope activity. Categorized inflows reduce category spending as refunds; uncategorized depository inflows contribute to income analytics.

`domain.accounts` owns classification, scope defaults and validation. Public accounts carry `onBudget: bool` and `subtype: str | None`; legacy cash/credit accounts default on budget and other types off budget. Only cash/credit types may be on budget. Off-budget activity stays visible in the transaction register but is excluded from envelope carryover, current activity, income, spending trends and funding. Account summaries expose known current assets, liabilities and net worth through `accountSummariesByCurrency` and the selected `accountSummary`, with no conversion; stale and unknown snapshots are excluded. Positive loan/credit balances are amounts owed, and manual liability inflows reduce that amount.

Classification changes use the optional backend `update_account` operation through the shared validated ledger command service, preserving revision and retry guarantees. They apply to the account's entire history without moving money. The required API v1 storage protocol remains unchanged; an older backend that lacks this capability reports an explicit error when a classification change is requested. SQLite persists the fields with additive migrations and retains classification on bank refresh. Legacy portable records lacking the fields receive compatible defaults.

An envelope's available amount is prior assignments minus prior cleared category activity, plus the selected month's assignment minus that month's activity. History before `budgetStartMonth` remains visible in analytics but does not consume a newly started budget. Assignment reductions remain possible when an account balance falls and creates a deficit.

Ready to assign uses on-budget depository balance snapshots, subtracts on-budget positive credit-card debt and positive envelope availability, and excludes stale or unknown cash. Unknown on-budget credit balances cannot create positive funding. Imported income is never added again to cash snapshots. This conservatively reserves card debt; it is not a full YNAB-style credit-card payment category model. Historical cash estimates reverse later cleared account flows and are approximate, rather than audited month-end reconciliations.

Manual transactions can be added to any existing account, including imported, connected, stale and off-budget accounts. Each entry retains manual provenance and updates that account’s balance with the core asset/liability sign convention. Account origin, connection ownership, currency and snapshot freshness are preserved. A later bank refresh keeps manual entries and supplies a fresh provider balance snapshot; automatic matching between a manual entry and a later imported entry is not implemented. Ordinary public transaction views omit internal mutation metadata. Raw store state and Item records are internal and may contain encrypted credentials; do not pass them directly to browser responses or plugins.


## Account lifecycle and CDs

A certificate of deposit is canonically `type=deposit`, `subtype=cd`,
`onBudget=false`: an asset outside envelope funding. This is the same classification
Plaid uses for provider depository/CD records. It is separate from savings or
brokerage. The public type inventory includes every domain type, including
`deposit`, `other_asset` and `other_liability`.

`closed` is a separate strict boolean, defaulting to false for existing accounts.
Every type can close/reopen, including nonzero or unknown balances. Closing does
not settle funds/debts, change currency/scope, fabricate zero or verify an imported
balance. Historical records and financial treatment retain their saved type and
budget scope; unknown/stale snapshots remain excluded under the existing rules.
Known recorded balances continue to contribute according to that scope; closure
alone cannot make a debt disappear or change envelope history.

A closed account is an archive: it stays visible in Accounts and historical
registers/reports, is omitted from active sidebar/new-entry choices, rejects new
manual transactions and incoming account moves, and receives no bank account or
transaction updates (including removals). Existing annotations/corrections remain
available. Existing mappings/history starts and the shared connection stay saved.
Open accounts on the same Item and other budgets continue syncing. An all-closed
Item is skipped before contacting the provider; mixed Items can still be fetched
for open accounts, but archived account records are not applied.

The native Item privately checkpoints each account's cursor when it closes.
Reopening rewinds this budget's cursor to that checkpoint so the next separately
requested/due sync catches up under the original mappings and inclusive start
choices. Stable provider IDs make replay of open peers idempotent. Neither action
initiates sync or changes its schedule. Provider availability still limits catch-up.
Overlapping account pauses use a full replay under the saved import cutoffs,
because opaque provider cursors cannot be ordered safely across resume points.
Changing bank setup explicitly resets the checkpoint to the reviewed beginning.
Undo/redo preserve archive state and reconcile these native checkpoints; previews
do not mutate them. Native copies/recovery retain checkpoints, while sanitized
portable exports omit bank credentials, mappings and cursors as before.

Financial/native canonical records omit the false default to preserve existing
history hashes and recovery digests. A missing `closed` means open; CLI list/show
always expose its boolean. Older storage plugins without durable lifecycle support
reject lifecycle writes before mutation; use SQLite 1.17+ or JSON 1.9+ with WHAB
2.64+. The optional SDK `AccountLifecycleStorage.supports_account_lifecycle()`
advertises durable support without changing the required storage API v1.

## Plaid synchronization and secrets

The browser obtains a short-lived Link token from the server and returns a public token after linking. The server exchanges that token, encrypts the access token and stores the Item before synchronizing. Reconnecting an existing Item uses Link update mode. Disconnecting removes its token and marks its account snapshots stale while retaining ledger history.

Access tokens use AES-GCM with the Item ID as authenticated associated data. The encoded nonce/tag/ciphertext layout remains compatible with synthetic fixtures from the original implementation. Renaming UI or package identifiers must preserve this token contract and the encryption key. New Plaid Link tokens use `whab-local-household`; existing connected Items remain unchanged. Browser OAuth continuation keys use `whab`, so users must finish in-progress Link flows before upgrading.

Synchronization starts from the stored cursor, accumulates every page and refreshes account snapshots before committing the batch. A pagination mutation restarts accumulation from the original cursor. SQLite applies accounts, added/modified/removed transactions and the new cursor in one transaction, checking the expected cursor and reading current user annotations inside that transaction. Validation or SQL failures leave the ledger and cursor unchanged. Matched pending-to-posted records preserve category edits, review state and notes; replay remains idempotent.

Webhook verification checks the ES256 signature, the exact request-body digest and timestamp freshness before queueing a sync. The queue coalesces repeated notifications and schedules another pass for a notification received during an active sync. Registered webhook paths bypass local Host/origin checks so the provider can reach them; they still require HTTPS and successful provider signature verification. TLS encrypts transport, while signature verification authenticates the provider. These controls do not add a family login system.

Sandbox is the default. Production requires explicit live enablement as well as valid credentials and provider access. A successful Sandbox test or Link flow is not proof of production institution coverage. HTTP errors and status responses use authored messages that omit provider secrets and private remote error details.

## Web boundary

The [optional household socket](household-https.md) shares the owner's runtime and scheduler. The host resolves the browser's verified WebAuthn session before dispatch. One key names one permanent budget and role. Demo is a separate view-only target. The startup address and alias confer no rights. Browser sessions and keys from the older multi-budget store cannot authorize requests. A separate listener checks TLS, Host and Origin, strips cookies and admits only that budget's authorized page, asset, report, receipt and ledger operations. Owner-only plugin selection is scoped to that budget. The local listener handles invitations and recovery. Browser setup requests use a separate random cookie and transient server state. The authenticated local operator can approve one explicit scope. The original browser must confirm that scope and verify a fresh passkey before any session exists. Web owns the sign-in, switch and Settings views. The CLI uses the running owner's authenticated local connection.

Host transport validates requests and enforces local access. Browser view paths generally use `/budgets/<budget-slug>/<page>/<month>/<currency>`; account registers add `<account-slug>/` before `transactions`. USD transaction paths omit the currency suffix. Accounts uses `/budgets/<budget-slug>/accounts` because it shows all currencies independent of month; legacy month/currency paths remain accepted and expose the short canonical URL. Accounts uses the current month and saved default currency only for outgoing navigation context. Names supply lowercase aliases, including Cyrillic transliteration and accented Latin normalization. A bounded device-local registry preserves old aliases and numeric collision suffixes across renames/restarts; permanent budget/account IDs remain the financial identities. UUID, `home` and account-ID query links remain valid. API/assets keep stable ID scope independently of visible browser aliases. `current-month` resolves at request time; an explicit `yyyy-mm` fixes the selected period. The root opens demo initially or the selected saved budget, and legacy query-style view links are unsupported. The host supplies budget-scoped links and transport context to the selected visual plugin while preserving existing unscoped API routes. Lowercase browser currency segments are normalized to uppercase ISO codes at the transport boundary; domain and storage currency contracts do not change. The selected visual plugin owns Python presentation, templates and small browser interactions, while domain rules own budgeting decisions. The bundled Web plugin's `static/client.js` supplies shared HTTP/toast helpers. Plaid's controls, template and disconnect dialog belong to its integration assets. FastAPI routers validate schemas before calling protocols. Middleware restricts Host/Origin, requires JSON for mutations and caps streamed bodies. HTML/API responses are non-cacheable; Jinja escapes user and reporting-plugin text. CSV serialization protects headings and text cells from spreadsheet formulas.

The default application binds to loopback with native TLS and applies local Host/origin checks to ordinary routes. Only explicitly enabled `/remote/v1` protocol routes and registered bank webhooks bypass those local checks. Remote protocol routes require bearer authorization for available budgets; webhooks require provider signature verification. Every route still requires HTTPS, with no plaintext fallback or redirect and no trusted forwarded-header bypass. TLS encryption is separate from user authentication. Keep private banking routes on loopback and provider credentials on the server.

## Plugin boundary

The reporting side of the public [`whab.plugins` API v1](plugins.md) provides frozen, typed snapshots scoped to one workspace and one month. `web.plugin_snapshot` constructs them from an explicit public-field allowlist. They include balances in integer currency minor units (legacy field names retain `_cents`), category figures and selected-month transactions; they omit Item records, tokens, settings, notes and arbitrary history. Each insight or export hook receives fresh immutable records.

Installed packages register descriptors in `whab.plugins`. Capabilities determine kinds: `user_interface`, `storage`, `data_ingestion`, `reporting`, `branding` and `automation`; one descriptor may advertise more than one capability. The selected storage and UI descriptors load alongside optional names. `WHAB_STORAGE` defaults to `sqlite`; fresh homes default `WHAB_UI` and `WHAB_PLUGINS` to empty. Existing data homes retain historical `web`/`plaid` defaults unless explicitly configured. A blank optional list retains selected UI/storage; a blank UI setting runs headlessly. Missing required storage/UI, missing original-workspace selections, duplicate registrations or incompatible descriptors cause an actionable startup error. An opened portable budget reports unavailable optional packages and preserves their data instead of refusing to open. Insights are bounded text, exports are validated tables, and ordinary reporting failures use sanitized messages.

Storage factories receive the resolved runtime home, environment and backend-prefixed configuration. They own all ledger persistence, schema upgrades and transactional behavior; reporting hooks never receive that context or backend. The public `StoreError` and `UNSET` sentinel keep error handling and omitted-field semantics consistent across implementations. A backend switch is a configuration change, not a migration service. Authors must implement the full storage protocol and test rollback, coherent reads, compatible reopen and resource cleanup.

A bank descriptor provides a `BankService` factory and optional `BankUI` directories. Its separate `BankContext` contains configuration, the encryption key, environment and a provider-scoped store. Those are privileged capabilities, never reporting-hook inputs. The store scopes Item operations and normalized synchronization batches to that provider, reserving existing Plaid identifiers for saved-data compatibility. A provider owns connection tokens, exchange, synchronization, disconnection, signed-webhook verification and cleanup. The host exposes `/api/banks/{id}` endpoints, validates protocol results, and preserves `/api/plaid` aliases while Plaid is enabled. Disabling a provider removes its routes and UI without deleting its saved ledger history.

Optional branding uses a `BankLogos` descriptor. Local resolution receives institution text only and produces a public logo key; the host supplies an `account_logos` map to the selected interface. A separate guarded image request invokes fetching, revalidates bounded raster bytes, and revalidates the returned bytes. Providers with the optional cache setup hook receive only their plugin-owned cache directory; they own retention and fetch coalescing. Other providers retain the bounded in-memory registry cache. The bundled `bank-logos` plugin is disabled by default, maps curated bank names to fixed public domains, and fetches from Icon Horse without bank credentials. Unknown institutions and network/content failures retain UI fallbacks. Its disk cache retains validated successful images indefinitely across restarts, with bounded in-memory entries. A Flush cache action in Plugin Settings removes saved artwork and failed requests while preserving explicitly configured bank hostnames and account settings; images download again when next requested. Settings hooks receive no ledger, banking credentials or global configuration. It does not mutate the ledger or change bank ingestion. See the SDK guide for the full capability contract.

Python plugins run with the server's privileges and are trusted code, not sandboxed code. Reports receive immutable snapshots, bank factories receive scoped persistence, storage plugins own the full ledger, and visual templates/scripts are trusted presentation code. None of these interfaces prevents malicious Python from independently accessing files or the network. API v1 has no arbitrary report/bank mutation hooks or general background-job interface. Trusted transport plugins use `InterfaceContext` with a public ledger service rather than a privileged bank store. The remote server interface owns its bearer authorization and versioned routes; it cannot read bank tokens through that context.

## Extending the application

Change domain rules with direct domain regressions, storage behavior with isolated SQLite fixtures, provider flows with mocked HTTP, and public behavior with web tests. Keep plugin compatibility tests against the exported SDK rather than private internals. Preserve installed-wheel checks whenever packaging, assets or entry points change.

Adding a bank provider requires normalization into the existing import contract and careful handling of source identity, money conversion, credentials, deduplication and atomic checkpoints. A one-time migration additionally needs a design for account matching, split transactions, transfers and budget history; it is not an insights/export hook. See the [README](../app/README.md#limits-and-data-safety) for current limitations and [contribution guide](../app/CONTRIBUTING.md#pull-requests-and-releases) for the release compatibility policy.

## Shared bank connection ownership

WHAB 2.63 separates device-local provider connections from budget consumption.
The shared host/SDK owns the encrypted registry, provider account profiles,
explicit attachment decisions and operation serialization. The provider plugin
owns HTTP, Link, webhook verification and normalization. The financial core owns
account compatibility and history selection. Each storage plugin owns atomic
ledger/cursor commits through the existing public native contract.

Each attachment retains an independent Transactions Sync cursor. This uses
[Plaid's cursor replay contract](https://plaid.com/docs/api/products/transactions/):
reading one cursor does not advance another saved cursor. It avoids a second
transaction journal, consumer offsets and retention/compaction rules. Provider
operations serialize across budgets; separate cursor reads are intentional and
never force a bank refresh or activate another product. A failed/unavailable
budget can replay its own cursor without consuming another budget's changes.

The registry lives under the private runtime's `plugin-workers/bank-connections/`
root, separated by environment and provider. Credentials are decrypted using the
old Item associated identity and reencrypted for the shared identity. Native
budget records retain their Item/account/transaction IDs, mappings, cutoffs and
cursor; their token column becomes a nonsecret device-local reference. The
registry is committed before replacing legacy ciphertext. Reopening completes
interrupted registration without changing the original owner or recreating an
Item. Attachment intent precedes the native reference save; reopening finalizes
pending attachments only after finding that matching native reference. Portable
exports still omit credentials and do not acquire shared attachments on another
device. Back up the whole runtime and keys together.

Discovery checks registered dormant budgets using maintenance lifespans and
public storage contracts, including disabled providers. It never creates bank
provider engines, runs jobs or performs bank HTTP. Missing, locked or unsupported
budgets are reported; they are preserved, and global disconnection is refused
until their attachments can be reviewed. Enabling a plugin never attaches every
available connection. Detach retains native financial history and progress;
reattach resumes that budget. Manual policies remain budget-local and suppress
webhook and scheduled imports. A verified webhook routes to the attached budgets;
unavailable destinations retain their cursor for later replay.

Named provider account profiles allow several Plaid API accounts in one runtime.
The existing configuration becomes the encrypted default profile; each connection
pins its original profile and account-identity fingerprint. Changing default
configuration to another account does not redirect old Items. Named profiles have
immutable account identities; credentials may rotate for that same account.
Connections created with a named profile use separate public and native record
namespaces, even if another account returns identical Item/account/transaction
IDs. New Link flows explicitly choose a profile; attachment reuses its bound
profile. Profile credentials never enter public inspection or portable exports.

Global disconnection checks the exact reviewed set of affected budgets while
holding the provider operation lock. It durably fences every consumer before
provider removal. The existing encrypted continuation captures the result and
native receipt. Uncertain removal is never replayed automatically; preserve its
continuation and inspect status. Reauthentication and provider connection errors
are shared status; destination failures and import progress remain budget-local.

## Explicit category parents and reparenting

WHAB 2.67 adds public `delete_category` and `delete_category_group`, with optional
`CategoryDeletion` storage support. Deletion safety belongs to core: every current
transaction reference (including deleted/pending/reviewed rows), every nonzero
assignment row in any month, and every child of a group are protected. From WHAB
2.69, zero-only assignment rows are removed atomically with the unused child and
retained exactly in permanent history. Any blocker refuses all removal, including
zero rows. Native undo/redo restores/reapplies the category metadata, parent
relationship and all zero rows. Monthly monetary results and rollover rules are
preserved. No deletion cascades to children or reassigns financial records. Removing an unused child
retains its empty parent until a separate explicit group deletion. Native adapters
commit the removal with audit history and receipts; the CLI resolves exact names
or IDs, guards the observed revision and verifies the full saved hierarchy. Existing
history previews allow compatible undo/redo without discarding prior audit entries.

Core owns the fixed two-level category hierarchy. Nonassignable parent identity
continues to derive from its normalized group label; children retain their stable
IDs and stored `group` label. WHAB 2.65 adds optional explicit parent metadata to
represent empty groups and preserve a source parent after its last child moves.
The neutral `categoryGroups` collection contains only `{id, name}`; public trees
add children. Metadata remains absent on untouched legacy ledgers, preserving
existing history hashes and native recovery digests. Undo/redo and all native and
portable copies retain explicit parents. Native SQLite stores this in an additive
nullable metadata column, while JSON uses the neutral field.

The existing public contract lacked standalone group creation and reparenting, so
`category_tree`, guarded `add_category_group`/`move_category`, and optional storage
`CategoryManagement` are necessary shared additions. CLI owns names, parsing and
presentation; native adapters own atomic persistence; financial rules stay in core.
No placeholder child or runtime sidecar stands in for a parent. Moves change only
the parent label, retain the original group, and preserve child IDs, currency,
targets, references, assignments and prior history. Invalid/deeper hierarchy changes
and duplicate destinations fail atomically. Revisions and one intent guard each
CLI change; uncertain responses never trigger automatic replay. Existing ledger
order is preserved, without introducing a manual reorder contract.
