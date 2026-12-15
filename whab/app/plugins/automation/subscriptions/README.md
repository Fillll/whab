# Subscriptions

An optional Automation plugin for manual subscription/non-subscription labels, billing intervals and cost reports, independently of budget categories and transaction review. Enable **Subscriptions**, restart when requested, then open **Insights → Subscriptions → Manage subscriptions**. For CLI access, use `whab BUDGET insights subscriptions --help`. **Manual (no model)** works without AI credentials, models or machine learning packages. It can run alongside either budget categorizer or with both disabled. Requires WHAB 2.79+ and Python 3.15.x.

To classify with a model, explicitly enable the separate [AI subscription classification](../subscriptions-ai/README.md) companion and AI credentials, then choose **AI assisted**. Existing settings and labels remain saved when AI is absent or disabled.
The view shows recent plans, estimated monthly/annual costs, the largest categories and merchants, twelve months of actual classified charges and month-to-month increases. Select the currency and month in the main workspace before opening it. Currencies are never combined. Actual charges include historical subscriptions; estimates include only plans with a recent charge. A missing recent charge is not confirmation of cancellation.

The Insights tile, drill-down and manual label screen use public ledger reads. They work without creating a portable budget export. With no saved labels the tile shows zero without scanning transactions.

The plans report includes the latest actual charge and billing frequency, monthly and annual equivalents, total classified charges, classified charges in the last 12 months and the most recent charge date. Counts include observed subscription charges through the earlier of today and the selected month's end. The last-12-month window excludes the same date one calendar year earlier, clamping February 29 to February 28; its inclusive dates are returned as `chargesSince` and `asOfDate`. Future, uncertain, pending, transfer and inflow payments do not enter plan counts. Other accounts, billing patterns and currencies retain separate series. Annual equivalents are calculated directly from actual charges, avoiding multiplication of rounded monthly amounts; unknown intervals have no displayed equivalent.

Start in **Manual (no model)**, choose **All transactions** or search for a merchant, select a subscription label and billing frequency, then choose **Save label**. Matching payments in the same account share that explicit decision, including new imports, without inference.

Optional model configuration and background scans belong to the [AI companion](../subscriptions-ai/README.md). The page does not load provider connections in manual mode.
## Classification and caching

Pending payments, transfers, nonpositive amounts and explicitly classified Opening Balance entries receive an excluded label. Opening Balance is identified by the public category kind `opening_balance`, never by a merchant or category name. Existing labels remain saved but cannot contribute to reports, match other payments or authorize new labels while the entry has this classification. The classifier distinguishes ongoing subscriptions and memberships from ordinary shopping, rent, utilities, loans and income. Recurrence alone does not prove a subscription. AI scores below 0.8 remain **Needs review** and are excluded from costs. Unknown billing intervals are shown without an invented monthly equivalent.

Labels persist in the budget's `subscriptions.json` namespace, with separate demo files. A fingerprint invalidates a label after merchant, amount, date, currency or account changes. Category/note edits do not cause another AI call. Matching merchant (case/whitespace normalized), amount, currency, account and billing day reuse positive or negative saved decisions. Dates 28–31 share a month-end anchor. The same match is classified together in the first request; recurrence dates are supplied as evidence. Changing provider/model/effort/connection invalidates AI caches; manual corrections survive. Unknown/low-score results stay visible for review rather than being repeatedly charged to AI.

Under **Review payments**, select subscription charges, uncertain payments, unchecked payments or all transactions, and search by merchant/category. Choose a label and billing interval, then **Save label**. This explicitly corrects every matching payment in the account. Manual labels outrank AI results and apply to future matching payments. Stale transactions must be refreshed before a correction. No categories, review flags, account balances or bank records change.

Monthly estimates use integer minor units, rounding half up: monthly charge, annual / 12, quarterly / 3, weekly × 52 / 12. Price changes use the latest charge rather than counting the former price as another plan. Charges for the same merchant/account/billing day are combined for reporting; distinct plans with those exact details need manual review. Duplicate charges on the latest billing date are counted together. A monthly/unknown plan is recent within 62 days, annual within 400, quarterly within 110 and weekly within 16, relative to the selected month end or today, whichever is earlier. These are estimates, not forecasts or cancellation detection. Historical payments are never removed from actual-cost charts.

## Subscriptions in Insights

Enable Subscriptions and restart WHAB. Web 1.81+ and CLI 2.31+ use the
`subscriptions.insight` capability in Subscriptions 1.5+. The report reads the
same budget labels as the management workspace. It never starts a scan.

The gallery shows the full-month equivalent of active plans, charges posted
in the selected month and the active plan count. With Subscriptions 1.9+ and
Web 1.93+, it also charts six months of posted charges through the selected
month. Past bills count even after a plan lapses. The detail adds an annual
estimate, actual charges for the 12 calendar months ending in the selected
month, and totals by category and payee. A yearly bill of $120 contributes
$10 to the full-month estimate, with the $120 charge shown in its billing
month. Unknown frequencies contribute to actual charges and plan counts only.

The local HTTPS settings action `insight` accepts the existing workspace, month
and currency scope. Pass `preview: true` for the unfiltered totals and the
last six `months` entries, each with only `month` and `amount`. Otherwise
use optional `filters` arrays keyed by `account`, `payee`, `category` and `cadence`.
Use exact labels from `data.choices`. Multiple values within a field combine.
All specified fields must match. Omitting a field includes all values and an
empty array matches none. Determine recency and the latest bill before filtering
so a historical price cannot become a new active plan. Same-day bills contribute
to their own categories. Actual charges keep their original dates and labels.

The response includes budget ID, revision and one currency in integer minor
units. It omits individual payments, fingerprints and provider configuration.
See [CLI examples](../../interface/cli/README.md#insights-for-agents).

## Data and ownership

AI receives bounded payee names, amounts, currencies, billing days, occurrence counts and up to 24 observed months, with request-local transaction numbers. Account IDs, full transaction dates, notes, categories, balances, receipts and bank credentials are excluded. Model responses are strictly validated before a batch is saved. Each result is revalidated against the current transaction fingerprint before saving. Materially edited, deleted, pending, newly transferred or explicitly Opening Balance transactions are skipped; note/category changes do not discard valid results. New imports wait for the next explicit scan. Successful earlier batches survive a later provider or persistence error. The plugin uses sanitized coherent portable ledger snapshots and its own namespaced files through public SDK contracts. The base plugin imports no AI package. Its optional companion uses declared public APIs; no private cross-plugin imports or state access.

The plugin owns classification, caching, corrections and report arithmetic. Web owns the sidebar button, review dialog and display. The host supplies scoped ledger access and delegates the report and manual decisions to this plugin. This local transport keeps existing HTTPS/Host/origin guards; it introduces no remote protocol operation or new financial fields. Disabling the plugin retains its saved state.

Run `.venv/bin/python -m pytest plugins/automation/subscriptions/tests` from `whab/app/`. Tests use fictional records and mocked providers.

## Household reports

WHAB 2.106+ and Web 1.87+ can show **Insights → Subscriptions** for the
selected household budget. The scoped adapter method `subscription_insight`
returns the same aggregate preview and filtered report as the local view.
Payment review and corrections use the existing public `report` and
`set_label` operations. They preserve saved configuration and classifications,
require no AI companion, and never request provider settings or a scan. A
running classification job still prevents concurrent corrections.

## Background jobs

From version 1.1, the local settings transport also accepts `start` with a UUID `operationId` and optional configuration, `job` for lightweight progress reads, and `stop` with the observed `jobId`. Existing status/configure/override and the legacy single-batch `classify` action remain compatible. Status includes the current `job`. Starting an active job again attaches to it; repeating the same completed operation ID returns its original receipt. A stale Stop cannot cancel a newer job. Settings, label corrections and legacy batch requests are refused while background work is active; ordinary ledger reads/edits remain available.

Progress metadata lives in `classification-job.json`, separately for personal/demo and each budget. It contains only a job UUID, state, counters, timestamps, configuration digest and authored errors. It contains no transactions or credentials. The queue is fixed at Start, and valid cached peers may supply evidence. Only the server advances batches; browser polling cannot duplicate inference.

WHAB shutdown requests a stop after the current batch, waiting at most 50 seconds. A result arriving after retirement cannot access the budget or write labels. Unfinished saved jobs reopen as **Interrupted**, without automatically retrying a provider request. Choose **Classify unchecked transactions** to continue deliberately; completed labels are reused. The progress receipt may lag a completed label save after an interrupted write, so the next scan derives its remaining work from the labels themselves. No automatic retries, paid page reads or bank-import inference are introduced.

## Public label/report API

The enabled plugin registers feature `subscriptions` with query `report` and command `set_label`. These are callable through the [CLI](../../interface/cli/README.md) and authenticated remote interface, with no AI dependency. `report` takes exactly `{month, currency}` and returns the report and transaction labels/fingerprints without local provider settings. `set_label` takes exactly `{transactionId, fingerprint, isSubscription, cadence}`. Cadence is `monthly`, `annual`, `quarterly`, `weekly` or `unknown`. No model score is accepted or required. Pending payments, transfers, inflows and Opening Balance entries cannot be labeled.

A label command applies to matching merchant/amount/currency/account/billing-day patterns and returns scope `matching-payments-in-account`. Use the current fingerprint and the report's enclosing revision. The host requires `request_id` and `expected_revision`, rejects stale edits and returns the original response for an exact retained retry. Reads do not write files, call providers or start jobs. Transaction category/review/balance fields are unaffected.

`whab_plugin_subscriptions.api` is the public local v1 contract for the optional companion: `LabelStore`, pattern/fingerprint/decision helpers, and `install_ai(service, factory)`. From WHAB 2.54, this collaboration uses scoped plugin IPC and the implementation objects stay in their owning processes. Installation deliberately supplies the base plugin's namespace to the selected companion so old settings, labels and progress stay in place. The companion must declare both package and named-plugin dependencies. The collaboration adapter is never exposed to remote clients.

## Operation documentation

The packaged [operations.json](src/whab_plugin_subscriptions/operations.json) documents this plugin's public operations, input/output schemas, fictional examples, effects, access, scope, errors and retries. Read it offline with `whab-cli describe --plugin subscriptions`, add `--json` for structured metadata, or use operation-specific `--help` for public CLI commands. Local-only settings and SDK callbacks are explicitly labeled and are not made remotely callable by documentation. Delegated ledger operations are described by `whab-cli describe --plugin core`.

## Subscription tag

The register reads classifications from this plugin. No separate membership list is maintained for Subscription. The local adapter restricts edits to eligible posted expenses, saves explicit positive or negative decisions, and can retain an existing cadence. Manual labels stay attached by payment ID. Explicit decisions take precedence over inference. Tag edits target the selected payments. The plan editor applies a correction to matching payments and its existing pattern rules govern reuse. Optional `tagHistory` in the version 1 labels file records actual membership changes going forward. Existing files need no rewrite or invented history. Detailed Insights can narrow charges by tag after plan recency is determined. The gallery always uses all plans.

## Transaction history

The plugin records changes to classification and billing cadence with its
portable labels. Manual corrections can include the editing agent and session.
Automated decisions identify the plugin. The budget history inspector reads
these events while Subscriptions is enabled. Legacy membership records remain
available without inferred dates, billing decisions or session labels.
