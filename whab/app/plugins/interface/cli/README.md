# Command line interface

## Agent workflow

Start with `whab --help`, then `whab budget list`. `whab` is the preferred
name-addressed local console; `whab api` exposes the supported advanced commands
using the same local connection. `whab-cli` also supports remote JSON profiles.
These are CLI commands: an agent does not need to construct HTTP requests, read
private runtime files or edit SQLite. Built-in AI plugins are optional.

Check the runtime home and environment before working. Production is the default;
use `--environment sandbox` for experiments. The local console uses the personal
workspace. Advanced queries support an explicit `--workspace`; never mix demo and
personal results. Discover permanent budget IDs with `budget list`; browser slugs
and account names are not advanced `--budget` identifiers. `default` means the
runtime's original default budget, not whichever budget is open in a browser.

```sh
whab --help
whab budget list
whab "My budget" --help
whab "My budget" trnx list --since 2026-08-01 --merchant "Fictional Village" --format table
whab "My budget" trnx uncategorized --month 2026-11 --format table
whab "My budget" trnx categories
whab "My budget" trnx categorize TRANSACTION_ID --category "Food / Groceries" --agent Codex --needs-review --batch UNIQUE_RUN_ID
whab "My budget" history list
```

Replace fictional names, IDs and values with observed results. Read transactions
and category definitions before deciding. Unclear payees should stay uncategorized;
uncategorized reads can include transfers, pending entries, inflows and off-budget
accounts unless filtered. Include an explicit `--agent LABEL` for agent category
changes; the CLI never assumes every caller is an agent. `--needs-review` leaves
the result visible for review. Each CLI edit commits atomically; `--batch` groups
history entries and does not turn separate invocations into one transaction.
Verify the returned budget identity and saved transactions after editing.

Enter money in individual planning, category and transaction commands with a decimal point, such as `250.00`. Ledger API and batch JSON amounts use integer minor units of each currency. Never sum unlike currencies. Liability balances use a positive amount owed.
Account `type` and `onBudget` scope are separate; use account-classification help
before changing either. Investment reports preserve missing values as null; reported
cost basis and unrealized gain do not establish realized or total returns.

For advanced writes, the revision is an opaque concurrency guard from the read
used to make the decision, not a history version number. Generate a unique request
ID for each new intent. After a stale-state conflict, read and reconsider. After
an uncertain write, inspect the saved result and retain **all** original parameters,
revision, request ID and actor/batch metadata for an exact retry. Do not automatically
retry with a fresh revision or new request ID. Request receipts have a bounded
lifetime; permanent history has a separate retention contract.

Discover capabilities before using them:

```sh
whab api command edit_transaction --help
whab api describe --offline --json
whab api describe --plugin core --operation history --help
whab api --budget BUDGET_ID query describe
whab api --budget BUDGET_ID query features
```

Help and offline discovery need no credentials, profile or running server. They
describe installed packages; plugin enablement can be unknown. `query describe`
and `query features` read the running addressed budget. `describe` without a remote
URL remains offline even when `whab api` supplies a local home. `local` and `sdk`
documentation entries describe their own access boundaries; they are not arbitrary
names accepted by `command`. Delegated `categorization.ACTION` entries use
`command categorization`, while feature operations use `feature-query` or
`feature-command`. If no documented command supports a task, report the gap.

Success uses stdout, usually a JSON envelope with `budgetId`, `revision` and `data`;
discovery and management responses have their documented shapes. Human tables may
shorten text; use JSON for decisions. A preview also exits 0 and has not committed.
Operational failures print JSON to stderr and exit 1; argument usage errors exit 2.
Keep access tokens in the named environment variable, and preserve HTTPS certificate
verification. Read the sections below for profile precedence and remote access.

## Properties

Use `whab BUDGET property --help` to discover home records, purchase details,
occupancy history and manual valuation commands. Enable `property` for the
selected local budget. Start with `property list` and `property get HOME_ID`.
Every write supports `--dry-run` and requires the observed revision and a
unique request ID. See the [fictional walkthrough and recovery guidance](../../extension/property/README.md).
Run `whab plugin list` for the full offline JSON schemas.
Properties 1.1 adds `candidates`, `activity`, `payment`, `project`,
`mortgage`, `disbursement` and `document`. Preview allocations before
confirming the returned code. Use `document attach --file` for a PDF
or `--file -` for binary stdin. Download to a new file with `--output`.
For a caller-managed transfer, `--output -` writes only the verified PDF to
noninteractive stdout. Keep stderr separate, disable capture and logging,
and redirect to a private, new file with overwrite protection. Check the exit
status and discard incomplete output.
The [payment walkthrough](../../extension/property/README.md#payments-and-evidence)
covers IDs, reconciliation and retries.

Properties 1.2 adds `report`, `portfolio`, `worksheet set`, `worksheet remove`,
`sale` and `export`. Use `whab Practice property report --help` or
`whab BUDGET Practice property export --help`. Read the [annual walkthrough](../../extension/property/README.md#annual-reports-and-sale-scenarios)
for reviewed inputs, basis points, partial information and safe export.
Exports return private JSON on stdout. Sale scenarios do not post entries.

## Manage plugins and Settings from the CLI

Run `whab plugin list` for offline documentation about installed packages. The marketplace uses the running local host and lists available versions, dependencies, compatibility and installation status.

```sh
whab plugin catalog
whab plugin review bank-logos
whab plugin install --token REVIEW_TOKEN
whab "My budget" plugin enable bank-logos
whab "My budget" plugin status
whab "My budget" plugin settings bank-logos
whab "My budget" plugin run bank-logos flush-cache
whab "My budget" plugin disable bank-logos
```

Replace `REVIEW_TOKEN` with the token returned after reviewing the exact packages. It expires after 15 minutes and can be used once on that host. Installation makes packages available to every budget in the environment. Enablement and plugin settings belong to the addressed budget. Disabling preserves saved state. Check `restart_required` in the returned status. After an interrupted installation, read the catalog before reviewing again.

**Discover and change a plugin setting.** `plugin settings PLUGIN` returns the active plugin’s settings, buttons and callable operations. Add an operation ID to inspect its fields, examples, side effects and permissions. For example, `plugin settings ai-credentials save-key` describes the provider credential form. Run it with `plugin run ai-credentials save-key --input -` and pipe a JSON object from a private credential source. A private JSON file also works. Omit the workspace, plugin ID and action fields, which the CLI supplies. Interactive provider sign-in still requires the account owner to complete the provider’s consent screen. Use `whab api describe --offline --plugin PLUGIN --json` for the packaged documentation.

```sh
whab "My budget" plugin run random-forest-categorization categorization.status
whab "My budget" plugin settings subscriptions set-mode
whab "My budget" plugin run subscriptions set-mode --input mode.json
```

For a fictional reporting period, `mode.json` can contain `{"mode":"manual","currency":"USD","month":"2026-11"}`. Read back the change with `plugin run subscriptions status` and an input file containing the month and currency. The host advertises the installed plugin’s contract. Each action uses its owner’s validation and access rules.

| Setting | Command |
| --- | --- |
| Budget currency and shared theme | `settings list`, `settings currency EUR`, `settings theme dark` |
| Browser appearance | `settings theme browser` follows each browser’s saved light/dark choice or system preference. Refresh Web to see a CLI change. |
| Sidebar account visibility | `settings sidebar`, `settings sidebar ACCOUNT_ID --hide` or `--show` |
| Portable budget copies | `settings copies`, `settings add-copy NAME /absolute/path/backup.whab`, `settings save-copies` |
| Storage roles | `plugin storage status`, `preview PLUGIN`, `attach PREVIEW_ID`, then poll `status`. Use `promote COPY_ID`, `retry COPY_ID` or `disable COPY_ID` for an existing copy. |
| Bank connection settings, imports and history | `bank --help`, `import --help`, `history --help` |

For bank provider credentials, use `bank profile-save PROVIDER --provider-profile NAME --credentials-file -`. Use global `--profile FILE` to select a WHAB connection profile.

Prefix the table commands with `whab "My budget"`. For storage roles, prefix each action with `plugin storage`. Promoting changes the authoritative copy. The previous primary is retained. The Settings → Appearance budget theme takes effect on all devices that open that budget. The **Use browser appearance** option restores the existing browser-specific behavior.

## Monthly budget planning

The current month's plan opens in the budget's saved currency. New budgets use USD.
Set the default under **Settings → Budgets → Default currency** or from the CLI.
An explicit `--currency EUR` applies to one command. These examples use a fictional funded budget.

```sh
whab "My budget" settings currency
whab "My budget" settings currency USD
whab "My budget" category group create Projects
whab "My budget" category create Supplies --parent Projects --target 250.00
whab "My budget" plan show --month 2026-12 --format table
whab "My budget" plan assign "Projects / Supplies" --month 2026-12 --amount 250.00 --agent Codex
whab "My budget" plan show --month 2026-12 --group Projects
whab "My budget" plan show --month 2026-12 --status overspent
whab "My budget" plan fund-next --month 2026-12 --amount 100.00 --agent Codex
whab "My budget" plan rollover balance --month 2026-12 --agent Codex
whab "My budget" plan show --month 2027-01 --category "Projects / Supplies"
```

Read `summaryAmounts.readyToAssign` and `summaryAmounts.fundingCapacity` before allocating money.
Use `--amount 250.00` to assign 250 units in any supported currency. Use `0.00` to release the assignment.
JPY accepts whole yen, KWD accepts values like `250.125`, and CLF accepts `250.1234`.
Extra nonzero digits are rejected. Older scripts that pass bare integers continue to use minor units.
Plan JSON includes exact decimal strings in `summaryAmounts` and each envelope’s `amounts`.
The original integer fields remain available for ledger arithmetic. A category target is a planning
goal. Each monthly assignment funds that envelope. Income, Transfer and Opening
Balance categories have separate accounting treatment and cannot receive assignments.

`spent` is posted on-budget expense activity net of refunds. `assignedMinusSpent`
compares spending to this month's assignment alone. `available` includes signed
carryover. With `--status underspent` the envelope has money left, `balanced`
means zero, and `overspent` means the balance is negative. Category and group
names or IDs filter the envelope rows. The summary always covers the whole month
in one currency, including uncategorized spending. Allocations start in the budget's start month.

Rollover applies to a single outgoing month and currency. `category` carries each
envelope's surplus or deficit to the next month. `balance` pools the balances
into next month's funding. `fund-next` independently reserves an amount for the
following month. Inspect that month to see the incoming policy and funds.

JSON is the default. For a decision based on an earlier read, pass its `revision`
using `--revision`. A stale decision is refused. Each write returns its request ID
and saved revision after readback. If the response is interrupted, inspect
`plan show` and `history list`. For an exact retry keep the original budget, month,
currency, category ID, amount or mode, revision, request ID and audit metadata.

## Recover a stopped runtime after reboot

If startup reports `effect_identity_recovery_required`, stop WHAB and its CLI jobs,
then inspect the legacy journal identities through the ordinary offline console:

```sh
whab runtime --help
whab runtime recover-journal-locks --help
whab runtime recover-journal-locks --home /private/fictional-runtime --environment sandbox
whab runtime recover-journal-locks --home /private/fictional-runtime --environment sandbox --format table
# Review every path and the fingerprint, then apply that exact plan:
whab runtime recover-journal-locks --home /private/fictional-runtime --environment sandbox --apply FINGERPRINT
```

Both `--home` and `--environment` are required explicitly. Neither profile defaults
nor environment variables supply them. Global options work before or after the
command; `--profile` and `--ca` are unused because recovery opens no connection.
It runs before settings, plugin discovery and host startup, so a broken startup
does not prevent recovery. `runtime` is reserved; address a budget named runtime
using the explicit form `whab BUDGET runtime account list`.

Without `--apply`, the JSON response reports `status: "preview"`, a fingerprint,
the complete count and every relative journal path, kind and proposed action.
`--format table` retains all those entries. Preview never changes saved journals;
it may create the private host ownership lock to exclude concurrent startup.
Responses contain no journal payloads, financial records, credentials or keys.

Apply uses the public SDK `recover_journal_locks`, validates every selected journal,
and durably saves the before/after plan in the private runtime directory
`plugin-workers/journal-recovery/FINGERPRINT` before rebinding legacy macOS lock
identities to a stable volume identity. It returns `status: "complete"`, `repaired`
and the relative `backup` path. `count` is the full plan size; `repaired` counts
journal rewrites in this invocation. A new empty plan has `repaired: 0` and `backup: null`.
Existing lock tokens and inodes must match; invalid contents, an active owner,
unsupported platforms and changed previews are refused with actionable errors.

Saved payloads, budget/environment scopes, revisions, pending/uncertain operations
and receipts remain intact. This is identity recovery, not a ledger repair or a
retry of financial operations. Never reset or delete journals to regain access.
If interrupted, retain the private backup and retry the **same** `--apply`
fingerprint. A completed exact retry keeps the same fingerprint, count, paths and
backup with `repaired: 0`, proving no journal was rewritten. Then start WHAB
normally and verify `whab budget list` and a read in the
addressed budget. Requires CLI 2.25 / WHAB 2.85; no storage plugin change is needed.

## Rename categories and append memos

```sh
whab "My budget" category rename "House / Rent" --name "Main Residence"
whab "My budget" trnx note TRANSACTION_ID --append "Bicycle for Alex"
whab "My budget" category rename --help
whab "My budget" trnx note --help
```

Rename accepts an exact stable child ID, unique case-insensitive name, or
`Group / Category`; ambiguous names include candidates and never select a fuzzy
match. It changes only the existing child's name, keeping its ID, parent, currency,
target, transaction references, monthly assignments and permanent history. New
names are trimmed and duplicate siblings are refused by the shared domain rule.
Use the returned stable ID for recovery after the old name/path stops identifying it.

Memo append accepts a stable nondeleted transaction ID and nonempty text. It keeps
the existing memo exactly, adds one newline when that memo is nonempty, then adds
the supplied text verbatim. An existing trailing newline stays in place, so this
can produce consecutive newlines. Imported YNAB information, merchant whitespace,
amount/date/account/category, review state and existing category-agent attribution
remain unchanged. The final memo must fit the existing 1000-character limit;
overflow is refused without mutation. There is no content-based deduplication.

Both commands read the current revision, create one request ID, use public guarded
commands and verify the saved record. `--format json` (default) retains complete
fields; `--format table` is readable. `--agent LABEL` labels audit history only;
`--batch ID` groups related entries without combining separate writes into one
transaction. Unlabelled commands retain manual User attribution. Neither command
starts bank sync or installs a future categorization rule.

They never retry automatically. The result includes `requestId`, `expectedRevision`,
`savedRevision` and `replayed`. For an exact retry use the same stable record ID,
original name/text, `--revision`, `--request-id`, agent and batch. A successful
append request replay cannot add the text twice, including after a host restart.
Receipts are bounded; an unknown/expired request with its stale original revision
is refused safely. A new request is a new user intent and can deliberately append
the same text again. After an uncertain response inspect `trnx list`/`category list`
and `history list`; retain the complete reported intent rather than using new IDs.

Requires CLI 2.16 / WHAB 2.71; native rename support is SQLite 1.22 or JSON 1.14.
Existing public note-only edits supply memo persistence; no new note storage API
or migration is introduced. Unsupported storage reports an update requirement.

## Void and restore erroneous transactions

```sh
whab "My budget" trnx void TX1 TX2 --dry-run --format table
whab "My budget" trnx void TX1 TX2 --revision REV --fingerprint HASH --agent Codex
whab "My budget" trnx unvoid TX1 TX2 --dry-run
whab "My budget" trnx unvoid TX1 TX2 --agent Codex --batch correction
whab "My budget" trnx void --help
whab "My budget" trnx unvoid --help
```

Use `void` for user-confirmed erroneous records, including imported placeholders.
It excludes records from ordinary transaction reads and financial activity while
retaining their identity, source evidence and reversible tombstone. It does not
change an amount to zero, delete the record physically or fabricate a reversal.
`unvoid` restores explicitly voided records; provider-only deletions and later
`providerDeleted` evidence cannot be overridden. Both operations leave affected
transactions unreviewed. Unvoid retains `voided: false` as an explicit restoration
decision, preventing a later posted refresh from inheriting an old pending
tombstone. Existing category, category-agent label, notes, exact
merchant whitespace, account/date/amount and reciprocal transfer links remain
unchanged. Refresh/reimport must not silently resurrect an explicit void.

Each command accepts **1–100 distinct stable transaction IDs**, from `trnx list`
or a previous exact receipt/history entry. Names/payees are not transaction
identities. Include both reciprocal transfer legs explicitly when voiding or
restoring a pair. No counterpart or link is inferred. Empty, oversized, missing,
duplicate, already-in-the-requested-state or unsafe selections reject the entire
batch. A batch is never split. One public operation uses one revision, request
ID, native atomic commit, revision advancement, synchronous durable save and
permanent before/after audit entry. `--batch` still groups history only.

`--dry-run` is read-only and shows every exact before/after transaction and
`balanceChanges`, with each account's ID, currency, type, and before/after integer
minor-unit balance. Imported corrections preserve imported/provider balance
snapshots. Manual/demo entries reverse their original balance effect when voided
and reapply it when restored: assets reverse an outflow by adding its amount;
liabilities reverse the amount owed. Unknown/null snapshots remain unknown when
no balance adjustment is required; a nonzero manual adjustment requires a known
balance and otherwise rejects the entire batch. Monthly assignments remain unchanged even
when excluding false income reveals a funding deficit. No envelope reallocation,
bank synchronization or future rule is created. Zero-value entries are supported.

Inspect both records and balances, then bind the preview with `--revision` and
`--fingerprint`; omitting them previews current state internally. Execution remains
noninteractive. JSON is complete; `--format table` shows all before/after records
and balance changes. The result includes the addressed budget, saved revision,
original request/revision/fingerprint and complete intent. Verify it with
`history list`/`history show`. Voided rows are absent from ordinary `trnx list`;
retain their IDs and use `trnx unvoid IDS --dry-run` to inspect them. Guarded
history undo/redo and explicit unvoid must satisfy current financial/transfer rules.

Stale revisions, changed fingerprints and conflicting request-ID reuse fail safely.
After uncertainty retain the **complete original intent**: ordered IDs, action,
revision, fingerprint, request ID, agent and batch. An exact retry uses all those
same values and returns the original durable receipt, including after restart,
without duplicated changes, history or saves. Never automatically replay with a
fresh revision/request ID. An HTTP error after submission, including 400 or 409,
does not prove that nothing was saved; inspect state using the original intent.
`--agent` records audit attribution without changing
existing category attribution. Unsupported backends fail before mutation.

Requires CLI 2.24 / WHAB 2.82 and native SQLite 1.30 or JSON 1.22. Current SQLite
journal saves require WHAB 2.83 with SQLite 1.31 or newer; older readers refuse
them. Root, budget,
transaction group, both command help pages and packaged operation documentation
are available offline. Public financial rules and persistence stay in the shared
ledger contracts; the CLI owns parsing, guarded intent handling and presentation.

## Atomic bulk edits

CLI 2.17 with WHAB 2.72 adds true atomic native bulk operations.
Discover them through root, transaction/account group, `trnx categorize`,
`trnx edit-many` and `account classify` help, all available offline.

```text
Atomic bulk changes (1–100 explicit, distinct targets; never split):
  whab "My budget" trnx categorize TX1 TX2 --category "Food / Groceries" --agent Codex --dry-run
  whab "My budget" trnx categorize TX1 TX2 --category "Food / Groceries" --agent Codex
  whab "My budget" trnx edit-many --file changes.json --dry-run
  whab "My budget" trnx edit-many --file changes.json --agent Codex --batch cleanup
  cat changes.json | whab "My budget" trnx edit-many --file -
  whab "My budget" account classify "🍏Example Card" "旅行カード" --type credit --on-budget --dry-run

Use a single edit for one decision, multiple IDs for the same values, or edit-many
for different annotations or financial edits. Use trnx create for a manual entry,
and edit-many with creates for an atomic edit-plus-create split (see below).
One bulk operation uses ONE revision, request ID,
atomic native commit, revision advancement and synchronous durable save. --batch
still groups history entries; it does not combine separate commands into a commit.
Every item is validated first. Invalid/missing/deleted/duplicate/ambiguous targets
or disallowed currency/classification combinations reject ALL items. No fuzzy
matching, model inference, bank synchronization or future categorization rule.

Complete changes.json example (fictional; replace IDs with observed identities):
{"edits": [
  {"transactionId": "TX1", "category": "Food / Groceries", "categoryAgent": "Codex", "reviewed": false},
  {"transactionId": "TX2", "categoryId": null, "categoryAgent": null, "note": ""},
  {"transactionId": "TX3", "appendNote": "Exact user wording", "reviewed": true}
]}

Annotation file/stdin uses {"edits": [...]} (max 2 MiB). General batches may
include creates and preserveBalances, as documented below. Transaction IDs
are stable IDs only. category accepts an exact ID, unique name or Group / Name;
categoryId accepts an ID or null to clear. Never supply both. Omitted fields stay
unchanged. note replaces the memo verbatim; "" clears it; null is invalid.
appendNote preserves existing text and adds one newline if nonempty; it cannot
accompany note. Final memos are limited to 1000 characters. reviewed is boolean.
categoryAgent needs a category change; null clears the label. A manual category
change clears its previous label. --agent supplies audit attribution and a default
categoryAgent for category edits; per-item categoryAgent overrides that default.
Agent labels are self-declared, not authenticated. Review/note-only edits preserve
category attribution. General financial changes and creations use the newer
change_transactions contract; annotation-only files retain their existing behavior.

--dry-run performs the same core validation and returns full proposed before/after
records and the observed revision, without mutation, history or save. A preview
does not reserve that revision: use --revision PREVIEW_REVISION to guard a later
execution. JSON is complete; --format table escapes text and shows every diff.

Normal execution is noninteractive. Revisions/request IDs are automatic and are
returned with the complete original intent. Optional --revision/--request-id are
for an observed decision or EXACT recovery. Exact successful retries return the
original receipt without another change/history/save, including after restart.
Keep identical resolved IDs, payload, original revision, request ID and actor/batch
metadata. Conflicting request-ID reuse and stale/expired receipts fail safely.
An uncertain response may have committed: inspect records/history and retain the
reported original intent. Never retry automatically with a new revision/ID.
Unsupported backends/authorities fail before mutation. SQLite/JSON are supported.
```

A single `trnx categorize ID` and single `account classify ACCOUNT` retain their
existing output and operation. `trnx edit-many` always selects the atomic batch
contract, including one item. A successful execution returns complete `data.changes`
with every public before/after record, `count`, `changed`, budget/revision identity
and the exact original intent. The commit result must equal the validated preview.
An exact replay returns the original receipt, which may describe an earlier revision
than the current ledger; `replayed` makes that distinction explicit. No-op targets
are included in results; history captures only actual financial changes. A successful
new intent still commits/saves once. Missing native support never falls back to a loop.

## General transaction editing and creation

CLI 2.21 / WHAB 2.78 adds general edits, manual creation and atomic edit-plus-create
changes. The CLI resolves names and presents results; core and native storage own
financial validation, balance preservation, audit and recovery.

```text
General transaction changes (fictional examples):
  whab "My budget" trnx edit TX1 --amount -800.00 --agent Codex --dry-run
  whab "My budget" trnx edit TX1 --payee "Fictional employer" --date 2025-04-12 --note "Exact replacement memo" --agent Codex
  whab "My budget" trnx create --account "Fictional checking" --date 2025-04-12 --amount -200.00 --currency USD --payee "Fictional lender" --agent Codex --dry-run
  whab "My budget" trnx edit-many --file split.json --agent Codex --dry-run
  cat split.json | whab "My budget" trnx edit-many --file - --agent Codex --revision PREVIEW_REVISION --request-id PREVIEW_REQUEST_ID

Use signed decimal amounts such as `-200.00` for an inflow or `250.00` for spending.
The selected currency must match the account. Zero amounts are refused.
Bare integers and batch JSON amounts retain their original minor-unit meaning. Dates are YYYY-MM-DD, from 1900-01-01 through 2200-12-31.
Accounts/categories accept stable IDs or unique exact names (account names ignore
case and outer whitespace); categories also accept Group / Category. No fuzzy match.

Complete split.json (fictional; TX1 is an existing USD 1,000 inflow in the same
account, split into USD 800 and USD 200; substitute observed IDs/names):
{"preserveBalances": true,
 "edits": [{"transactionId": "TX1", "amount": -80000}],
 "creates": [{"account": "Fictional checking", "date": "2025-04-12",
              "merchant": "Fictional lender", "amount": -20000, "currency": "USD",
              "note": "Preserved fictional provenance"}]}

This edits the existing record and creates an ordinary manual transaction in ONE
native commit, revision advancement, durable save and reversible audit entry.
1–100 total edits plus creates; never split. Invalid, missing, deleted, duplicate,
ambiguous or disallowed items reject the ENTIRE batch. Matched-transfer protections
apply. No automatic transfer pairing, reconciliation, bank sync or future rule.

edit preserves every omitted field, including exact existing merchant whitespace,
notes and imported/provider identity. Financial corrections retain source evidence
in original/audit metadata and leave affected transactions unreviewed. New records
are manual and unreviewed. Category assignment alone does not review a transaction.
Imported account balances remain provider/import snapshots. Normal imported
corrections retain those snapshots; ordinary manual creates update account balances.
For a split, use preserveBalances:true or --preserve-balances: the entire plan must
have exactly zero net signed amount change PER ACCOUNT/CURRENCY, and its saved
account balance snapshots stay byte-for-byte unchanged. A nonconserving plan is
refused; the preview includes balanceChanges even when before and after are equal.
Future provider refreshes retain corrected fields and original source evidence;
manual creations are separate records, not duplicate bank imports or transfer peers.
A new ordinary record cannot have Transfer classification without a valid pair.
Leave it unclassified, inspect both real legs, then explicitly match their IDs.

create requires account, date, amount, currency and payee; category and note are
optional. --payee and --merchant are aliases; --note and --memo are aliases.
--clear-category explicitly clears an edit's category. In JSON, account resolves a
name/ID; accountId accepts an ID, and category resolves a name/path/ID; categoryId
accepts an ID or null to clear. Never provide both forms. Omitted edit fields stay
unchanged; note replaces exactly, "" clears and null is invalid. appendNote adds
one newline to a nonempty existing memo; it cannot accompany note. Memos have a
1000-character limit. --agent records audit attribution and defaults categoryAgent
only on explicit category choices. --batch groups history; it does not merge saves.

--dry-run is read-only and returns every before/after record, proposed creation ID,
observed revision and complete intent. Use BOTH returned --revision and --request-id
to commit that exact preview. Creation IDs are derived from request ID and position;
an optional creationId UUID in JSON fixes identity explicitly. Preserve array order.
Exact retry after restart uses the same resolved payload, revision, request ID and
agent/batch metadata; it returns the original receipt without duplicate creation,
history or save. Conflicting request reuse and stale revisions fail safely. Never
replay an uncertain result as a new intent. No automatic retries are performed.

JSON is complete; --format table shows every changed field and full new records.
Success returns the saved records and stable createdIds. Existing annotation-only
edit-many/categorize/note syntax and output remain compatible. SQLite and JSON
support atomic changes; unsupported storage/remote authorities fail before mutation.
Normal execution is noninteractive. Inspect trnx list and history list after saving;
use guarded history preview/apply undo or redo for the entire atomic change.

```

## Simple console

See [Insights for agents](#insights-for-agents) for chart series, filters and daily drill-downs.

`whab` provides name-addressed local commands. **Production is the default** for
both `whab` and `whab-cli` from CLI 2.0; use `--environment sandbox` for tests, or
keep an explicit sandbox environment in a profile. Existing profiles and explicit
options retain their selections. The host SDK and developer fixtures keep their
existing sandbox defaults.

```sh
whab --help
whab budget --help
whab budget create --help
whab budget create empty-budget --path "~/budgets"
whab budget list
whab plugin --help
whab empty-budget plugin enable ynab-zip-importer
whab empty-budget plugin status
whab empty-budget insights summary
whab empty-budget trnx non-reviewed
whab empty-budget trnx uncategorized --limit 10 --format table
```

Every level has `--help`, including reports and plugin controls. `transactions`
and `trnx` are aliases; `non-reviewed` and `unreviewed` are aliases. Quotes around
`~` are supported: the CLI expands them itself. `--path` accepts a directory or
an explicit `.whab` file. Without it, creation uses the runtime-managed budget
location. Names containing spaces can be quoted. Names are resolved without
changing the default browser budget; use a permanent ID from `budget list` if
legacy names are ambiguous. New duplicate names and reserved command/workspace
names are refused. The CLI never substitutes another ledger after a failed lookup.

Set a local default profile at `~/.config/whab/default.budget` once:

```json
{"home": "/absolute/path/to/private/runtime"}
```

Home precedence is `--home`, `WHAB_HOME`, the profile's `home`, then `~/.whab`.
Use `--profile FILE` to choose another local JSON profile; its relative home/CA
paths resolve beside that profile. Environment precedence is `--environment`, an
explicit profile environment, then production. `--ca` overrides the profile CA;
otherwise the runtime's verified CA is used. Global options work before or after
subcommands. Help and offline plugin discovery do not load the profile or open a
connection. Remote profiles remain available through `whab-cli`.

Creation uses the authenticated local host, starts an empty SQLite budget without
inheriting optional plugin selections or financial data, and registers its saved
path. Default category templates remain. Existing files are never replaced. The
original host, other budgets, credentials and active browser selection stay owned
by their current runtimes. Unknown, ambiguous, busy or failed operations never
silently target another budget or automatically replay a mutation. After an
uncertain result, inspect `whab budget list` and plugin status before trying again.

`insights summary` reads the shared core's monthly projection (budget default currency,
`--currency` selects another ISO currency). Money remains in integer minor units;
no unlike currencies are combined. No AI or bank sync is started. `trnx
non-reviewed` reads unreviewed, non-deleted public transactions, optionally limited
by `--month YYYY-MM`; it never changes review status.

CLI 2.4 adds `whab BUDGET trnx uncategorized` (`transactions` and British-spelled
`uncategorised` are aliases). It reads the full available history by default and
selects rows whose category ID is null, independently of review status. Deleted
rows are excluded. Pending transactions, explicit/inferred transfers, inflows,
zero amounts and off-budget accounts remain included unless explicitly filtered.

```sh
# All uncategorized transactions, counts and account names in JSON.
whab "My budget" trnx uncategorized
# Ten examples without jq; newest dates first.
whab "My budget" trnx uncategorized --limit 10 --format table
# Posted transactions excluding both explicit and inferred transfers.
whab "My budget" trnx uncategorized --posted --exclude-transfers --format table
# One calendar month.
whab "My budget" trnx uncategorized --month 2026-11
```

JSON includes `total` (all filtered matches), `returned` (rows actually shown),
`pending`, `transferFlagged`, `postedNonTransfer`, `bySource`, `byCurrency` and
the complete `data` rows with `accountName`. Pending and transfer counts can
overlap. Filters apply before counts and `--limit`; omitting the limit returns
every match. Dates descend, with IDs breaking ties without claiming an intraday
chronology. JSON retains integer currency minor units and full field text; table
output uses each currency's precision, escapes terminal controls and shortens long
text. No amounts of different currencies are summed.

Only authenticated local public queries are used. The budget name resolves once;
transaction and account-name reads must match its permanent ID and ledger revision
or fail without partial output. No categories, review flags or sync state change.
The response bound is 16 MiB; `--limit` limits output, not the initial history
read, so choose `--month` if a larger budget exceeds that bound.

The existing detailed JSON vocabulary remains discoverable through:

```sh
whab api --help
whab api command edit_transaction --help
whab api describe --plugin ynab-zip-importer --help
```

## Complete transaction search

CLI 2.12 adds `whab BUDGET trnx list` (`transactions list` is an alias). Unlike
the specialized unreviewed/uncategorized reads, it includes **all** nondeleted
transactions: reviewed and unreviewed, categorized and uncategorized, pending and
posted, transfers, refunds, zero amounts, and on/off-budget or archived accounts.

```sh
whab "My budget" trnx list --help
whab "My budget" trnx list --since 2026-08-01 --merchant "Fictional Village" --format table
whab "My budget" trnx list --since 2026-08-01 --until 2026-08-31 --merchant "Fictional Mortgage"
# Repeated merchant options match ANY supplied text (OR).
whab "My budget" trnx list --since 2026-08-01 --merchant "Fictional Village" --merchant "Fictional Mortgage"
```

Date bounds are inclusive and accept real dates in strict `YYYY-MM-DD` form;
omitting either leaves that side unbounded. Merchant matching is a Unicode
case-insensitive **literal substring of the merchant only**. Spaces are preserved;
quote names with spaces/emoji/non-Latin text. There is no regex, wildcard, fuzzy,
synonym or lender inference: another mortgage lender is not Fictional Mortgage.
Omit `--merchant` to include all merchants. Optional `--month YYYY-MM` restricts
the initial public read and intersects the date bounds.

JSON returns `budgetId`, `revision`, effective `filters`, `complete: true`, `total`,
`returned` and `data`. Success means `total == returned == len(data)`; every match
is included, with no limit or hidden pagination. Rows retain all public fields,
including stable IDs, dates, merchant, account ID, amount/currency, category ID,
notes, agent annotation and pending/review status. `accountName`, `categoryName`
and `categoryGroup` come from the same budget and revision. Unavailable account
names fall back to the ID; unavailable/no category names are null, retaining any
category ID. Results sort by descending date then ID, without inventing intraday
times. Tables include full transaction IDs, category, currency and separate review
and posting status; they escape terminal controls and may shorten names. JSON
retains full text and integer currency minor units. Negative amounts are inflows
or refunds; currencies are never combined.

All queries are read-only and revision-checked. An oversized response (16 MiB per
public query), changed revision, foreign budget or transport/storage error fails
explicitly without partial output. SQLite performs coherent storage-side selection through the public bounded read
contract. Other backends retain the complete transactions/accounts/categories
query fallback; use `--month` and inspect every relevant month separately if that
fallback history exceeds the response bound. The initial CLI 2.12 workflow
composed those reads; the integrated performance contract adds native selection.

Inspect **all** results and category definitions before applying a confirmed choice:

```sh
whab "My budget" trnx categories
whab "My budget" trnx categorize TRANSACTION_ID --category "Housing / Fictional home" --agent Codex
whab "My budget" trnx list --since 2026-08-01 --merchant "Fictional Village" --merchant "Fictional Mortgage"
```

A single-ID categorization uses the existing guarded edit; multiple explicit IDs
use the atomic batch described above. Categorization preserves review
unless `--needs-review` is explicit. Re-run the identical list, compare the complete
stable ID set/count and inspect category IDs to verify saved results. Retain the
original revision/request ID/arguments after uncertain edits and inspect before
retrying; never replay with a new intent automatically. Listing never edits,
reviews or syncs, and creates no persistent future categorization rule.

## Simple category edits

CLI 2.6 adds category editing directly under `whab BUDGET trnx` (`transactions`
and British-spelled `categorise` are aliases). No JSON, advanced command syntax,
revision or request ID is needed for an ordinary edit:

```sh
whab "My budget" trnx categories
whab "My budget" trnx categorize TRANSACTION_ID --category "Food / Groceries" --agent Codex --needs-review
whab "My budget" trnx categorize TRANSACTION_ID --category CATEGORY_ID
whab "My budget" trnx categorize TRANSACTION_ID --clear
```

`--category` accepts an exact stable ID, a unique category name or `Group / Name`.
Name matching ignores case and outer whitespace. Ambiguous or missing names fail
before writing. Use the categories list to disambiguate; IDs take precedence.
Core still validates the transaction, currency and category on the addressed budget.

A single-ID invocation resolves the budget once, reads categories and their revision,
and submits one guarded category edit. Multiple explicit IDs submit one atomic bulk
operation; `--dry-run` previews its exact record changes without saving. Success returns `requestId` and
`expectedRevision` with the public result. Agents that already observed a decision
revision may pass `--revision`; `--request-id` retains an explicit intent identity.
There is no automatic write retry or revision refresh. After an uncertain result,
inspect the transaction and keep the original arguments and reported revision and
request ID; only an exact intent can be retried while its receipt remains available.
The existing 16 MiB response bound and verified local HTTPS connection apply.

Review status stays unchanged unless `--needs-review` is supplied. `--agent LABEL`
is explicit opt-in; normal manual category edits/clears remove a previous agent
marker. No bank synchronization or model categorization is started.

## Account archives and certificates of deposit

CLI 2.10 with WHAB 2.64 adds `account close` and `account reopen` for every account
type, independent of classification and budget scope. A CD is `deposit` / `cd`:

```sh
whab "My budget" account classify "Example CD" --type deposit --subtype cd --off-budget
whab "My budget" account close "Example CD"
whab "My budget" account show "Example CD"
whab "My budget" account list --closed --format table
whab "My budget" account list --active
whab "My budget" account reopen "Example CD"
whab "My budget" account close --help
```

Names/IDs use the same exact resolution as classification. List defaults to all
accounts; `--active` and `--closed` are exclusive, and combine with `--unclassified`.
JSON always includes `closed`; tables show State. Classification preserves it.
Each lifecycle command reads the account/revision, submits one guarded
`update_account`, generates one request ID and verifies the saved classification
and lifecycle. No JSON, revisions, request IDs or terminal wizard are needed.
After an uncertain result, inspect show/history and retain the complete reported
intent; do not rerun close/reopen blindly. Older storage without durable lifecycle
support is refused before mutation; SQLite 1.17+ and JSON 1.9+ support it.

Closed accounts are archives: no new manual entries, incoming transaction moves
or bank updates. Historical records, annotations, currency, imported balance
uncertainty, bank mappings and schedule choices remain. Closing neither zeroes nor
verifies a balance, settles debt nor changes budget scope/historical financial
treatment. Known balances still follow that scope in totals/funding; off-budget
CDs never fund envelopes. Other open accounts/shared attachments keep working.
Reopening resumes the saved bank cursor/history choices on the next normal sync,
with stable-ID replay rather than duplicated provider rows; neither command
initiates sync. See [the full lifecycle contract](../../../../docs/architecture.md#account-lifecycle-and-cds).

## Agent category labels

CLI 2.5 with WHAB 2.61 adds an explicit `--agent LABEL` option to
`command edit_transaction`, available through both `whab api` and `whab-cli`.
Normal CLI category changes do not claim an agent. Read the transactions and
categories first, then use their observed revision and a unique request ID:

```sh
whab api --budget BUDGET_ID query transactions
whab api --budget BUDGET_ID query categories
whab api --budget BUDGET_ID command edit_transaction --agent Codex --parameters '{"transactionId":"PAYMENT_ID","categoryId":"CATEGORY_ID","reviewed":false}' --revision OBSERVED_REVISION --request-id UNIQUE_INTENT_ID
# Equivalent detailed interface:
whab-cli --budget BUDGET_ID command edit_transaction --agent Codex --parameters '{"transactionId":"PAYMENT_ID","categoryId":"CATEGORY_ID"}' --revision OBSERVED_REVISION --request-id UNIQUE_INTENT_ID
```

`--agent` requires `categoryId` in the same edit. It saves the optional public
`categoryAgent` field atomically with that category. The same field can be
provided directly in JSON; conflicting labels are rejected. Labels contain
1–80 printable characters without surrounding whitespace. They are self-declared
provenance, not authenticated identities. The transaction's import `source`
(Plaid, YNAB or manual) remains separate.

The Web register shows **Agent · Codex** beside the category. Review, memo and
financial-detail-only edits retain the label; a category change without an agent
label clears it, including selecting the same category manually. Existing review
status is preserved unless explicitly set; include `"reviewed":false` to put an
already-reviewed transaction back in the review queue. Refreshes, posted matches,
reopening and portable saves retain the marker. Older transactions stay unlabelled.
A storage adapter must explicitly advertise durable support; an unsupported
adapter rejects the labelled write instead of silently discarding the marker.

## Empty manual accounts with unknown opening balances

CLI 2.26 / WHAB 2.86 adds `account create`. It creates one empty manual register
through the public guarded `add_account` operation, with shared financial
validation. Budget names/IDs follow the ordinary resolution rules. No bank
connection, synchronization or opening transaction is created.

```sh
whab "My budget" account create --help
whab "My budget" account create "Épargne 旅行" --type depository --subtype savings --off-budget --currency USD --agent Codex --dry-run
whab "My budget" account create "Épargne 旅行" --type depository --subtype savings --off-budget --currency USD --agent Codex
whab "My budget" account show "Épargne 旅行" --format table
whab "My budget" account list --format table
```

`--type` and exactly one of `--on-budget`/`--off-budget` are required. Use `--currency` to override the budget default.
Currency is a supported **uppercase** ISO code. Subtype is optional and uses the
existing public classification contract. Ordinary savings is
`--type depository --subtype savings`; `deposit` means a fixed-term deposit/CD
(`--type deposit --subtype cd --off-budget`). `deposit/savings` is invalid.
Only depository and credit support on-budget scope. Names support Unicode and
are trimmed; duplicate names, ignoring case and outer whitespace, are refused
with the conflicting stable IDs, including closed accounts. There is no fuzzy
matching, merge, bank linking, initial-balance argument or inferred zero balance.

The new account has `source: "manual"`, `balanceUnknown: true`, and `balance: 0`.
That zero is an **activity accumulator**, not evidence of a zero opening/current
balance. JSON create/show/list adds `balanceStatus: "unknown"` and
`recordedActivity` for unknown manual accounts: signed integer currency minor
units with inflows positive and outflows negative, summed from all nondeleted
transactions (including pending) independently of account classification. It is
an authoritative public account projection, not inferred from the raw balance;
older backends without that projection show `null`/unavailable. Table output
labels this activity separately from the unknown
opening/current balance. Unknown balances remain excluded from known account
assets/debts and balance-derived Ready to Assign; creation itself adds no monthly
funding. Existing transaction rules still control historical spending/funding.

Enter historical debits/credits using existing commands. Transaction input uses
WHAB's spending-positive convention: USD `2500` is a 25-dollar outflow and USD
`-2500` is an inflow. Do not confuse it with the owned-positive `recordedActivity`
projection. The following fictional workflow assumes the named categories exist:

```sh
whab "My budget" trnx create --account "Épargne 旅行" --date 2026-08-01 --amount -2500 --currency USD --payee "Fictional contribution" --category "Income / Other" --agent Codex --dry-run
whab "My budget" trnx create --account "Épargne 旅行" --date 2026-08-01 --amount -2500 --currency USD --payee "Fictional contribution" --category "Income / Other" --agent Codex
whab "My budget" trnx create --account "Épargne 旅行" --date 2026-08-02 --amount 500 --currency USD --payee "Fictional fee" --category "Finance / Fees" --agent Codex
whab "My budget" trnx list --account "Épargne 旅行" --format table
whab "My budget" account show "Épargne 旅行" --format table
whab "My budget" trnx match-transfer OUT_ID IN_ID --dry-run
whab "My budget" trnx match-transfer OUT_ID IN_ID --agent Codex
whab "My budget" trnx categorize OUT_ID IN_ID --category "Finance / Transfers" --agent Codex
whab "My budget" trnx review OUT_ID IN_ID --reviewed --dry-run --agent Codex
whab "My budget" trnx review OUT_ID IN_ID --reviewed --agent Codex
```

Replace IDs with the inspected saved transaction IDs. Matching requires explicit
valid reciprocal legs and confirmation; creation never infers a transfer or
marks entries reviewed. An off-budget manual register stays off-budget. Adding
history updates recorded activity and retains the unknown balance marker; this
command does not verify or reconcile an opening/current balance.

`--dry-run` reads the current accounts/revision and runs the shared pure validator.
It returns the proposed account (`id: null`) and exact `intent`, `requestId` and
`expectedRevision` without mutation, history or durable save. It reserves neither
name nor ID. Remove `--dry-run` for a fresh normal save, or use its original guards
to submit that precise observed intent:

```sh
whab "My budget" account create "Épargne 旅行" --type depository --subtype savings --off-budget --currency USD --agent Codex --revision ORIGINAL_REVISION --request-id ORIGINAL_REQUEST_ID
whab api describe --offline --plugin cli --operation account.create --json
```

`--revision` and `--request-id` must be supplied together or both omitted. Ordinary
execution obtains a revision and generates a UUID automatically. One native
atomic operation, revision advance and durable checkpoint save the new identity
and permanent audit history. Optional `--agent` and `--batch` label that history;
`--batch` does not combine separate commands. Duplicate names are checked again
inside the atomic write. Stale revisions and conflicting request-ID reuse reject
the whole operation. Unknown/unique creation requires a supporting storage
adapter (SQLite and JSON implement the public capability); older adapters fail
before mutation.

After an uncertain response, inspect account list/show and history, and retain
the complete original intent printed in the error. **Never retry with a new
request ID or refreshed revision.** An exact retry uses the same guards and all
original name/classification/currency/agent/batch values. While its durable receipt
exists, it returns the original stable account ID without another creation, audit
entry, revision or save, including after a restart of the same runtime. Revision
and receipt records belong to that runtime. A portable budget restored into a new
runtime preserves the saved account and audit history, but rejects the old
runtime's revision/request retry as stale; inspect the restored account by ID.
Successful output verifies the
saved identity by reading accounts again. For an exact replay, `savedRevision`
identifies the original creation, while `revision` and `data` show the verified
current account (including later recorded activity); `replayed` is true. An old
request whose receipt has expired fails the stale-revision guard. Help and
packaged schemas/examples work offline.

## Simple account classification

CLI 2.9 adds `account list`, `account show` and `account classify` under the
existing name/ID-addressed budget. Every level has detailed offline `--help`.
These commands are noninteractive and use the existing public `accounts` query
and guarded `update_account` operation. No shared API was added.

```sh
whab "My budget" account --help
whab "My budget" account list --unclassified --format table
whab "My budget" account show "🍏Example Card"
whab "My budget" account classify "🍏Example Card" --type credit --subtype credit_card --on-budget
whab "My budget" account classify ACCOUNT_ID --type investment --off-budget
whab "My budget" account classify --help
```

Account IDs take precedence. Names match exactly after ignoring case and outer
whitespace; spaces, emoji and non-Latin characters are supported. Missing or
ambiguous names fail with up to 20 candidate names/IDs; use `account list` and an
exact ID to disambiguate. No fuzzy match is ever selected. Budget resolution uses
the existing catalog name/ID mechanism; it never changes the browser selection.

JSON is the default. List returns the public `budgetId`, `revision` and `data`
array; show/classify return one public account in `data`. Results also include the
addressed `budget` argument and an `unclassified` boolean (type equals `other`).
`--unclassified` filters only by that type, independently of balance verification.
`--format table` shows names, IDs, types, subtypes, scope and unclassified status;
long text is shortened and terminal controls escaped. JSON keeps full public fields.

`--type` uses the existing public update contract: `depository`, `credit`,
`investment`, `retirement`, `property`, `loan` or `other`. `credit` means a card or
line of credit; `other` means unclassified. `--subtype` accepts the domain's
subtype for that type (see classify help). Omitted subtype stays unchanged when
the type stays the same, and clears when the type changes.

`--on-budget` and `--off-budget` are mutually exclusive. **Omitting scope preserves
the existing account's scope**, including an imported off-budget account changed
to credit. Only depository and credit may be on budget. An incompatible preserved
scope is rejected; pass `--off-budget` explicitly when moving an on-budget account
to a tracking type. The public SDK's domain validator rejects invalid combinations
before writing; the host validates them again. Results clearly show saved scope.

Each classification reads the account and revision, generates one unique request
ID, then submits exactly one guarded write. Users supply no JSON, revision or
request ID. A second public account read verifies the saved result and revision
before success is reported. A stale write fails; a failed/mismatched verification
reports an unconfirmed result, which may already have been saved. There are no
automatic write retries or revision refreshes. After an uncertain response, inspect
`account show` and `history list`; **do not rerun classify as a retry**, because that
would create a new intent. Keep the original budget ID and complete intent printed
in the error for reconciliation or an exact advanced retry while its receipt is
available. Advanced operation help documents that contract:

```sh
whab api query accounts --help
whab api command update_account --help
whab api describe --offline --plugin cli --operation account.classify --json
```

Classification preserves account identity, transactions, notes, categories,
reviews, earlier history and bank mappings. It adds the normal classification
history entry and changes financial treatment across the account's full history.
Imported balance estimates remain unverified; no bank sync is requested.

For a conversational review, list unclassified accounts, show one account, ask the
user to confirm its type/subtype/scope, classify only that confirmed choice, verify
with show, then continue. Separate invocations are separate decisions; already
classified accounts are excluded by `--unclassified` and are never bulk modified.
Develop and test with fictional isolated Sandbox budgets, never family data.

## Plugin controls

CLI is an installed management tool, available to all local budgets without
per-budget activation. Plugin status and documentation identify it as a management
tool with `enabled: null`; enabling or disabling it for a budget is rejected.
Primary storage is required: attempts to disable it fail with a nonzero exit code
and a clear explanation, without changing the selection. Use storage settings to
change the primary backend. Web is optional; enabling/disabling it uses the durable
visual-interface transition and preserves ledger access and saved data. An
already-applied optional choice succeeds without starting another transition.

## Household operator terminal

In a private, unrecorded interactive terminal as the installation user, first check
the active household host. This example uses a fictional Sandbox home.

```sh
whab --home /private/fictional-runtime --environment sandbox runtime household-access check
```

Use **invite-owner** instead of **check** to select one numbered budget and
issue a ten-minute code. Repeat for another budget. **invite-member** grants
view or edit access to one budget. Demo requires a view-only key. Use
**recover-owner** or **recover-member** to replace one key after verification.
**remove-key** revokes the selected key and sessions immediately after confirmation.
Use **check** for a non-issuing terminal readiness check. Profiles and
environment defaults cannot supply scope. The host must already be running.
Keep codes out of command lines, recordings, URLs and logs. The terminal
operation has no JSON output. See [first setup and recovery](../../../../docs/household-https.md#private-access-with-passkeys).

### Approve a browser setup request

Only the installation owner or their authorized agent may use these actions
on the installation's protected local operator account. Require a specific
owner request for each approval. Always confirm the reference came directly
from the intended person's own browser. Never accept a forwarded reference.
Check the [full operator instructions](../../../../docs/household-https.md#local-approval)
before issuing anything. A fictional, non-issuing check follows.

```sh
whab --home /private/fictional-runtime --environment sandbox runtime household-access check-approval
```

Expect `ready`. For an authorized decision, change the final action to
`approve-request` and supply one JSON object on standard input followed by EOF.
Use `reference`, `name`, `role` (view, edit or owner), and `target` (startup,
demo or named). Only the named target takes `budgetName`, an exact unique
name. Demo requires view. Success prints `approved`. No code or list of
budgets is returned. Never retry approval automatically. Private terminal
actions still require a TTY.

## Local operation

A fresh runtime needs only the host, CLI and storage packages. No AI account, Web
UI, remote API plugin or manually configured bearer token is required. Use a JSON
`default.budget` profile:

```json
{
  "home": "/absolute/path/to/private/runtime",
  "budget": "default",
  "environment": "sandbox"
}
```

```sh
whab-cli default.budget query accounts
whab-cli default.budget plugins list
whab-cli default.budget plugins enable web
whab-cli default.budget plugins disable web
whab-cli default.budget plugins enable plaid
whab-cli default.budget sync plaid
whab-cli default.budget jobs status
whab-cli default.budget jobs enable
whab-cli default.budget jobs run
whab-cli default.budget jobs disable
```

Relative `home` and `ca` paths resolve against the profile directory. Choose
`home` for local operation or `url` for a remote connection. `--home DIRECTORY`
and `--environment sandbox|production` provide the same explicit configuration.
For a saved portable budget, use its permanent UUID from the runtime catalog as
`budget`. Production requires an explicit environment and existing authorized
provider configuration; plugin enablement never creates a bank connection.

The CLI acquires a private authenticated HTTPS lease on the existing host or
starts a temporary one. Startup is serialized per runtime home/environment;
commands retain their original revision/request ID and are never replayed after
transport failure. The host exits shortly after the last lease ends, unless an
enabled visual/API interface or an explicit server launch (`python -m whab`, optionally `--serve`) needs it.
Closing browser tabs does not disable Web. Stateful engines and active operations
retain their owners; pure rendering/import/report/artwork hooks and installed
bank provider clients release their child after each operation. Existing budget
selections and encrypted connections remain intact.

`plugins status` and successful plugin changes return `host_url`, including the
chosen temporary port, so enabling Web also tells you where to open it. Browser
access still requires explicitly trusting that runtime's CA; CLI trust does not
change OS/browser trust.

Plaid declares a 3,600-second incremental sync interval. `jobs enable` installs a
private macOS LaunchAgent that runs due jobs hourly, including without Web UI.
The running host also checks due work; saved due times prevent duplicate runs and
coalesce missed intervals after sleep. `jobs run` runs only due jobs; `sync plaid`
is an explicit immediate sync. Job status records the last attempt/success and a
sanitized failure code. `jobs disable` removes OS wakeups; a running host still
honors enabled providers' intervals. Other operating systems can schedule
`python -m whab --home DIRECTORY --environment sandbox --run-jobs` with their OS
scheduler; automatic registration currently supports macOS. No public webhook
receiver is needed for polling.

Plugin enable/disable applies supported changes live. If preflight reports that a
plugin requires restart, the host validates and saves the requested selection
without replacing the running plugins; the response has `restart_required: true`.
Restart WHAB to apply it. Busy, invalid and failed live transitions remain errors
and never trigger a fallback write.

Local management is personal-workspace only. Commands return JSON and errors are
sanitized. Plugin changes use existing live transitions, including browser edit
draining for visual changes; unsupported live changes report their limitation.
Neither the CLI nor the scheduler reads or writes a database directly.

## File imports

CLI 2.1 adds preview and commit commands for enabled file importers. Start with
`whab BUDGET import --help` and `whab BUDGET import ynab-zip-importer preview --help`.
For the complete ordered YNAB migration, including classification, optional shared
Plaid setup and six-hour updates, use
`whab BUDGET import ynab-zip-importer --help` or
`whab api describe --plugin ynab-zip-importer --operation import.workflow --help`.
Importer/preview/commit help renders the same importer-owned packaged workflow;
other importers may supply their own `local import.workflow` topic. The topic is
documentation, not an executable operation; SDK parser callbacks stay SDK-only.
See the [owning guide](../../ingestion/ynab/README.md#ordered-cli-migration-guide).
For a new empty budget:

```sh
whab budget create empty-budget
whab empty-budget plugin enable ynab-zip-importer
whab empty-budget import ynab-zip-importer preview '~/Downloads/export.zip' --currency USD
whab empty-budget import ynab-zip-importer commit '~/Downloads/export.zip' --currency USD --fingerprint SHA256_FROM_PREVIEW
```

Review the preview's counts, warnings, `canImport`, `reason` and SHA-256
`fingerprint` before committing. Currency confirmation is required; the bundled
YNAB parser accepts USD. ZIP files must be nonempty and at most 10 MiB. Quoted
`~` expands. Use the fingerprint returned by the reviewed preview verbatim.

Commit checks that fingerprint before connecting, obtains a fresh preview and
echoes its parser identity and fingerprint with the identical archive bytes in
the same host lease. A parser change between that preview and commit is refused.
This works even if a temporary headless host exited after the earlier preview.
Names resolve once to a permanent budget identity; other budgets are unchanged.
The CLI uses the existing host import routes and never writes a database directly.

This imports into the addressed pristine personal budget, replacing only untouched
seed categories. Nonempty budgets are refused; financial data is never merged or
overwritten. Preview saves no financial records. Commit atomically saves the
import and its receipt. Neither step creates a second budget or switches the
browser's selected budget. The importer must already be enabled in the target.

No command is automatically retried. After an uncertain commit, preview the same
file in the same budget and inspect `alreadyImported`; an exact same-file commit
retry returns the receipt without duplicating records or overwriting later edits.
A different subsequent archive is refused. See the [YNAB migration limits](../../ingestion/ynab/README.md#migration-limits):
imported accounts need classification and exported balances remain unverified
estimates.

Import validation failures retain the host's bounded authored explanation for
HTTP 400, 409 and 413. Invalid JSON, unexpected response shapes, server crashes
and transport errors remain sanitized. No failed request is automatically replayed.

## Remote operation

The `cli` Interface plugin installs `whab-cli`, a noninteractive JSON terminal interface for people and external agents. It needs no Web interface or AI plugins. Run it against a budget explicitly enabled with the [server interface](../server/README.md). The terminal executable is available after installing this package; enabling its optional server-side registration adds package information only. `python -m whab --serve` explicitly starts a persistent headless service.

Supply an HTTPS origin, stable budget ID, and access token through an environment variable. Use `--ca` for an explicitly selected CA certificate; certificate verification is always enabled. The default token variable is `WHAB_CLI_TOKEN`; `--token-env` selects another. This is ordinary server access, separate from AI credentials.

Save repeated connection options as a UTF-8 JSON object in a file named, for example, `default.budget`:

```json
{
  "url": "https://localhost:5173",
  "budget": "default",
  "ca": "/absolute/path/ca.crt"
}
```

Pass that file before options and the command:

```sh
whab-cli default.budget --help
whab-cli default.budget command edit_transaction --help
whab-cli default.budget describe --offline --json
whab-cli default.budget query transactions
whab-cli default.budget --budget ANOTHER_BUDGET query accounts
```

A remote profile accepts `url`, `budget`, `ca`, `workspace` and `token_env`; a local profile also supports `home` and `environment`. Values are all nonempty strings with the same values as their command-line options. For example, `"workspace": "demo"` selects the demo workspace and `"token_env": "MY_WHAB_TOKEN"` selects the environment variable containing the access token. Unknown or duplicate keys, invalid JSON and incorrect value types are rejected before a request. Explicit command-line options override file defaults. Relative CA paths use the config file's directory; `~` expands to the user's home for the config and CA paths. Files are limited to 64 KiB and are read as data: shell commands and environment substitutions are never executed. Keep the file with private runtime configuration, outside Git. Store tokens in the named environment variable. Configured help and offline discovery need no server or token.

Existing flag-based connection files remain readable for compatibility. New files and help examples use JSON; the `.budget` filename extension is unchanged.

The equivalent explicit connection options remain supported:

```sh
whab-cli --url https://localhost:5173 --budget BUDGET_ID --ca /absolute/path/ca.crt query transactions
whab-cli --url https://localhost:5173 --budget BUDGET_ID --ca /absolute/path/ca.crt query categories
whab-cli --url https://localhost:5173 --budget BUDGET_ID --ca /absolute/path/ca.crt query features
whab-cli --url https://localhost:5173 --budget BUDGET_ID --ca /absolute/path/ca.crt feature-query subscriptions report --parameters '{"month":"2026-11","currency":"USD"}'
```

All responses are JSON envelopes containing `budgetId`, `revision` and `data`. Queries accept `--workspace demo` on the root command (personal is the default). Use `query transactions --month YYYY-MM` to limit the read. `query features` lists the enabled feature query and command names. `feature-query PLUGIN ACTION --parameters JSON` calls their public reads.

Writes require the exact revision used to make the decision and a caller-generated unique request ID:

```sh
whab-cli --url https://localhost:5173 --budget BUDGET_ID command edit_transaction --parameters '{"transactionId":"PAYMENT_ID","categoryId":"CATEGORY_ID"}' --revision OBSERVED_REVISION --request-id UNIQUE_INTENT_ID
whab-cli --url https://localhost:5173 --budget BUDGET_ID feature-command subscriptions set_label --parameters '{"transactionId":"PAYMENT_ID","fingerprint":"OBSERVED_FINGERPRINT","isSubscription":true,"cadence":"monthly"}' --revision OBSERVED_REVISION --request-id ANOTHER_UNIQUE_INTENT_ID
```

Subscription labels apply to matching payments in the same account; see [Subscriptions](../../automation/subscriptions/README.md). Setting a transaction category does not mark it reviewed unless `reviewed: true` is explicitly included. `command OPERATION --parameters JSON` supports the documented public ledger command vocabulary. `feature-command` supports the commands returned by discovery. Use `--parameters -` to read up to 1 MiB from standard input.

The CLI makes one request, never retries a write or refreshes its revision automatically, rejects redirects/proxies and validates response budget identity. Success prints JSON to stdout and exits 0; failure prints a sanitized JSON error to stderr and exits 1. After an uncertain write, retain the original target, parameters, revision and request ID. Inspect the budget and retry only that exact intent; a restart or stale revision requires reconciliation rather than a new write. Request receipts have the host's documented lifetime; the CLI does not claim durable receipt storage.

Install only the host, this plugin, and needed storage/server/feature packages for a model-free environment. The `bundled` extra also installs optional AI packages but does not enable them. Python 3.15.x and WHAB 2.62+ are required.

## Operation documentation

Top-level help lists each plugin ID with its packaged purpose and documented operations.
The YNAB importer uses the CLI identifier **`ynab-zip-importer`** and display name
**YNAB ZIP importer**. For example:

```sh
whab-cli --home /absolute/runtime --budget BUDGET_ID plugins enable ynab-zip-importer
whab-cli describe --plugin ynab-zip-importer --help
```

Help, JSON discovery and plugin listings use this explicit CLI identifier. The CLI
translates it to the existing host identifier `ynab`, preserving saved budgets and
compatibility with existing hosts. The old spelling is still accepted in scripts.
A conflicting installed plugin with the reserved CLI identifier is rejected before
submitting an operation.

Help and packaged documentation work without a server, token, AI account or source checkout:

```sh
whab-cli --help
whab-cli command edit_transaction --help
whab-cli feature-command subscriptions set_label --help
whab-cli describe --plugin subscriptions
whab-cli describe --plugin ai-credentials --kind local --operation save-key --help
whab-cli describe --json
```

Operation help lists input fields, required values, defaults/choices, output fields, examples, scope, access, side effects, errors and retry rules. `describe --json` returns complete JSON Schemas; filter with `--plugin core`, `--kind command` or `--operation edit_transaction`. Offline listings identify installed plugins and explicitly leave their enablement unknown.

To inspect the running authority instead, supply the usual connection arguments:

```sh
whab-cli --url https://localhost:5173 --budget BUDGET_ID --ca /absolute/path/ca.crt describe --json
```

Authenticated online discovery adds current plugin enablement and the running HTTP OpenAPI paths, request parameters/bodies and response schemas. Human-readable `describe` lists HTTP methods and paths. Access rules still apply: local settings and SDK callbacks are described with their actual boundaries. Discovering a local credential action does not make it remotely executable. Add `--offline` to use installed package metadata even with a configured URL. `query describe` returns the same online metadata in the normal revision envelope; `describe` prints only the catalog.

The packaged [operations.json](src/whab_plugin_cli/operations.json) documents this plugin's public operations, input/output schemas, fictional examples, effects, access, scope, errors and retries. Read it offline with `whab-cli describe --plugin cli`, add `--json` for structured metadata, or use operation-specific `--help` for public CLI commands. Local-only settings and SDK callbacks are explicitly labeled and are not made remotely callable by documentation. Delegated ledger operations are described by `whab-cli describe --plugin core`.


## Bank account setup and update policies

CLI 2.3 with WHAB 2.60 also supports `bank investments PROVIDER --item ID`
through both `whab BUDGET` and `whab-cli PROFILE`. Optional `--bank-account`
selects a provider account ID from preview/the report, not a WHAB destination ID.
`--since YYYY-MM-DD` and `--until YYYY-MM-DD` filter inclusive activity history;
defaults are the last two years through today. Positions remain current snapshots.
JSON includes each position's quantity, price/date, value, reported cost basis,
unrealized gain and percentage, and earliest recorded addition when supported.
Money is integer currency minor units, quantities/prices/percentages are decimal
strings, and unknown dates/basis/realized returns are null. Currency totals stay
separate and describe basis coverage. This reads an already active/consented
Investments product without importing trades or changing transaction sync.
`describe --plugin plaid --json` documents `bank.investments` and its limits.

CLI 2.2 with WHAB 2.59 supports `whab BUDGET bank` and `whab-cli PROFILE bank`. Use `connections PROVIDER` to read connection IDs and saved destinations, `preview PROVIDER --item ID` to review bank accounts without importing, and `configure PROVIDER --item ID --accounts JSON` to save account destinations and explicit history choices. The JSON array contains `bankAccountId`, `accountId` (existing same-currency account or explicit null for a new account), and `since` (inclusive YYYY-MM-DD or explicit null for all available history). No history start is inferred. Omitted accounts are not imported. Configuration and synchronization are separate operations: run `bank sync PROVIDER [--item ID]` after reviewing/saving.

Use `bank schedule plaid --every-hours 1`, `--every-hours 3`, `--every-hours 6`, or `--manual`. Omit those flags to read the saved policy and due status. Manual mode disables periodic and webhook-triggered imports while retaining explicit sync. `bank background plaid --enable` / `--disable` controls macOS device/environment wakeups, which check the per-budget policies. Existing `jobs enable`, `jobs disable`, `jobs run` and `sync plaid` remain supported. An hourly cron entry invoking `python -m whab --home /absolute/runtime --environment production --run-jobs` provides the same due-job filtering on other platforms. Bank controls require the local personal budget and preserve HTTPS/authentication; no remote credential or built-in AI is required. See [Plaid setup and limitations](../../ingestion/plaid/README.md#account-destinations-and-transaction-history).

## Financial history

See the [budget history workflow](../../../../docs/usage.md#budget-history).
This version requires WHAB 2.62+. History is saved atomically with financial
changes and retained across reopen and exports. Earlier changes are not backfilled.

```sh
whab "My budget" history --help
whab "My budget" history list --limit 50
whab "My budget" history list --before NEXT_CURSOR
whab "My budget" history show ENTRY_OR_BATCH_ID
whab "My budget" history export baseline
whab "My budget" history snapshot --agent Codex
whab "My budget" history undo ENTRY_OR_BATCH_ID
whab "My budget" history undo ENTRY_OR_BATCH_ID --apply REVIEWED_FINGERPRINT --agent Codex
```

List page sizes are 1–100 (default 50); pass the exact preceding `data.next` cursor
to `--before` until it is null. `show` accepts an entry or batch ID. `export`
returns the historical financial state in JSON `data.snapshot`; it is not a `.whab`
backup and excludes credentials, provider cursors and attachment bytes. `baseline`
is accepted by export and restore. `snapshot` writes a checkpoint immediately.

Undo, redo and restore preview by default. Inspect `data.changes`, then repeat the
same action and target with `--apply` set to the exact `data.fingerprint`. Stale
previews, conflicting later edits and provider/import/attachment barriers fail
without partially applying the action. Later financial dependencies can block
reversal; annotation-only reversal can preserve disjoint later edits. External bank
operations are never replayed. Restore reverses to a financial snapshot as a new
recorded event, rather than deleting history.

After an uncertain apply, inspect history before retrying. Use the reported
`expectedRevision`, `requestId` and `fingerprint` as `--revision`, `--request-id`
and `--apply`, retaining the same action, target and agent label. This also applies
to retrying a snapshot. The advanced equivalent accepts query parameters:

```sh
whab api --budget BUDGET_ID query history --parameters '{"limit":10}'
whab api --budget BUDGET_ID query history_preview --parameters '{"action":"undo","target":"ENTRY_OR_BATCH_ID"}'
```

`--parameters` accepts a JSON object or `-` for stdin, at most 1 MiB. Do not combine
it with `--month`; put an operation's supported fields in the JSON object.

## Shared bank connections and provider account profiles

CLI 2.8 with WHAB 2.63 adds `bank shared PROVIDER` (device connections, safe account
metadata, owning/profile IDs and all budget attachments), `bank attach PROVIDER
--item ID` and `bank detach PROVIDER --item ID`. Attachment makes no provider
request, creates no Item and imports no transactions. Configure destinations and
explicit dates separately, then sync. Detach retains this budget's financial
history and cursor; other attached budgets remain connected. `bank connections`
continues to list only this budget's attachments.

`bank profiles PROVIDER` lists account profile names. `bank profile-save PROVIDER
--profile NAME --credentials-file PRIVATE_JSON_FILE` stores a named provider
account encrypted with the host key. Use `-` for stdin; credentials never belong
in command arguments. Different Plaid accounts use different profiles. Existing
connections retain their original profile; enabling a provider attaches nothing.
See [Plaid profiles and complete examples](../../ingestion/plaid/README.md#shared-connections-and-several-plaid-accounts).

`bank disconnect PROVIDER --item ID --affected-budgets '["budget-a","budget-b"]'`
revokes the Item for every attached budget. Review `bank shared` first and supply
the exact sorted affected IDs. This differs from detaching one budget. Missing or
unavailable budgets and changed attachment sets refuse revocation. The same
commands work through `whab-cli PROFILE bank ...`; `describe --plugin plaid
--operation bank.attach` and operation-specific help document inputs, effects and
recovery. Profiles/attachments are device-local and environment-isolated; bank
consent and reauthentication remain interactive Web operations.

All bank actions support provider-specific offline help, for example:

```sh
whab BUDGET bank attach plaid --help
whab BUDGET bank profile-save plaid --help
whab-cli bank disconnect plaid --help
whab api describe --plugin plaid --help
whab api describe --plugin plaid --operation bank.configure --help
```

Selected-action help includes Plaid's packaged inputs/outputs, runnable commands
for both entry points, permissions, scope, examples, side effects and recovery.
No runtime profile, credentials, enabled plugin or provider request is needed.

## Category management

CLI 2.11+ offers ordinary name-addressed category commands with WHAB 2.65+:

```sh
whab "My budget" category list --format table
whab "My budget" category group create "Projects"
whab "My budget" category move "Finance / Example studio" --parent "Projects"
whab "My budget" category create "Example venture" --parent "Projects"
whab "My budget" category list --parent "Projects" --format table
whab "My budget" category move --help
```

Names match exactly ignoring case and outer whitespace; stable IDs take precedence.
Children also accept `Group / Name`; spaces, emoji and non-Latin names work when
quoted. Missing/ambiguous names show candidates; no fuzzy choice is made. New
parents are real groups and can be empty. Children require an existing `--parent`;
`--currency` defaults to the saved budget currency and `--target` to `0.00`. Duplicate
groups/siblings and invalid/deeper hierarchies are refused. Groups never receive
transactions or assignments. A move changes the parent only and retains the old
group even when empty, plus child ID, target, currency, references and every month's
assignments/history. Existing ledger order is preserved; there is no manual reorder
operation or requested-order guarantee.

Each mutation reads a revision, generates one unique request ID and invokes the
guarded public operation, then verifies the saved hierarchy and revision.
No bank sync is started. Calls are separate atomic commits. After an uncertain
response, inspect `category list` and `history list`; retain the complete reported
original intent and never automatically rerun with a new request identity. JSON is
the default; `--format table` is for readable inspection. Unsupported storage fails
explicitly for group creation/moves; older adapters may still read derived parents.
Detailed offline help for every command renders one maintained workflow from
packaged `category.workflow` documentation; the topic itself is not executable.

CLI 2.13 with WHAB 2.67 adds safe deletion through the same exact names and IDs:

```sh
whab "My budget" category delete --help
whab "My budget" category group delete --help
whab "My budget" category list --parent "Fictional maintenance" --format table
whab "My budget" category delete "Fictional maintenance / Example home"
whab "My budget" category list --parent "Fictional maintenance"
whab "My budget" category group delete "Fictional maintenance"
whab "My budget" category list --format table
whab "My budget" history list
```

Confirm the unused child and its parent before deleting. Child deletion refuses
**every current transaction reference**, including reviewed, pending and deleted
records, and **every nonzero monthly assignment row**. Zero-only assignment rows
are removed atomically with the unused child and retained exactly in audit history.
Groups with
children cannot be deleted. There is no cascade, force flag or automatic financial
reassignment. Deleting an unused child removes its target metadata and retains the
empty parent; delete that parent in a separate command. All unrelated identities,
transactions, notes, review flags, assignments, financial fields, bank mappings
and prior audit history remain intact. No bank synchronization starts.

The CLI obtains the revision and one request ID internally, invokes a public
guarded operation and verifies the complete same-revision hierarchy against the
expected removal. JSON reports the removed record with `deleted: true`, budget,
stable ID and original intent identifiers. Tables label it deleted and verified
absent. Successful deletes are audited atomically; history list/show can inspect
the entry, and history undo/redo use the existing preview/fingerprint guards.
An undo may be refused after incompatible later changes; inspect its preview.
Missing/ambiguous/wrong-kind names never select a fuzzy target. Stale writes fail;
uncertain responses or failed verification must not be blindly replayed. Inspect
category list/history and retain the entire original intent as reported.

Zero-only row removal requires WHAB 2.69+, CLI 2.15+, SQLite 1.21+, JSON 1.13+ or another backend explicitly implementing
the additive `CategoryDeletion` contract with atomic audit history and receipts.
Older adapters fail safely before mutation. Detailed help remains offline.

### Inspect category deletion blockers

```sh
whab "My budget" category show "Fictional maintenance / Example home" --format table
whab "My budget" category show CHILD_ID
```

This read reports the exact child and revision, live and deleted transaction
reference counts, all monthly assignment months, zero-valued assignment months,
and nonzeroCount/nonzeroMonths. An otherwise unused child with only zero rows has
`deletable: true`; its zero rows will be removed by the atomic deletion.
JSON is complete; the table retains the full blocker report. It excludes amounts
and unrelated transaction details. Names/IDs resolve exactly as for deletion.
The read never writes, syncs, appends history or grants permission to replay a write.

An authored HTTP 400 refusal or HTTP 409 revision/intent conflict is definitive;
CLI reports its reason and retains the original intent. A timeout, HTTP 5xx,
lost response or failed verification remains uncertain. Inspect the category and
history; do not replay with a new request ID. A child needs no transaction or
nonzero assignment references; only a parent group requires no children. Native authored
refusals preserve their reasons through the host/storage process boundary.
Unexpected failures remain sanitized and uncertain mutations remain fenced.

Moving transactions does not remove assignment history. Deletion removes zero-only
rows with the child; audit history retains every exact row for guarded undo/redo.
Any nonzero row or transaction refuses the whole operation without removing zero
rows. Undo restores identity, target, parent relationship and every removed row;
redo revalidates later conflicts. Monthly monetary results and rollover semantics
are preserved. There is no nonzero funding erasure or category merge/archive. Both `category show
--help` and deletion help work offline from packaged operation documentation.

## Command performance

Command parsing loads the selected command subtree and reads packaged operation
resources offline. Validation results are cached privately by document content,
plugin identity, validator implementation and installed JSON Schema library metadata. A
changed resource is validated again. Read-only cache locations retain validation.
Parser construction defers unused distribution-version reads; explicit discovery
still reports installed plugin versions. Root help builds only its visible
top-level choices, and command help copies only its needed, fully validated core
schemas. Unused plugin documents stay unloaded; external plugin identities and
reserved-name conflicts remain discoverable. Validator identity reads are shared
within each catalog and refreshed for the next call. Python 3.15 lazy imports defer SDK and
transport modules until they are used. A selected transaction action builds only
its parser family: `trnx list --help` does not import bulk writes, notes, review,
transfer execution or the HTTP client. Root/group help still lists every command,
including `match-transfers`, `transfer-audit`, `repair-transfers`, `void` and `unvoid`. Each action
retains the same complete examples, limits and recovery guidance. Transfer and
void/unvoid guides remain available in root help without importing their execution code.

Current local hosts expose a coherent filtered transaction read. `trnx list`
selects complete date/merchant matches in storage and returns names with the same
revision. `trnx uncategorized --limit` computes full-match counts while selecting
only the requested sample. Older hosts/backends retain the public-query path.
Unicode literal matching, completeness, default filters and output fields follow
the command contracts above.

Run `.venv/bin/python scripts/benchmark_cli.py --runs 100` from the application
checkout to measure fresh processes with fictional data. It includes process
startup, verified HTTPS, JSON output and synchronous saves, then reopens the saved
budget. Cold host startup, full-history output and ZIP import have separate rows.

The benchmark defaults to 100,000 fictional transactions, 100 repetitions,
100 accounts and 57 categories. It creates its disposable portable fixture using
storage/container APIs and verifies the complete ledger through monthly reads.
The full-history refusal is measured separately when output exceeds 16 MiB.
The ZIP timing uses a separate 100-row import fixture. Latency goals are p95
below 100 ms for help and 250 ms for selective reads and durable individual edits.
The report provides measured values for comparison with those goals.

For size comparisons on macOS/Linux, run
`.venv/bin/python scripts/benchmark_cli_matrix.py --runs 100`. It interleaves
1,000-, 14,550- and 100,000-row budgets on the same host in a reproducible random
order. Every size returns 300 monthly rows, 13 merchant matches and ten
uncategorized samples. It records fresh-process wall time, client CPU time and
system load, with separate help-only samples before and after the workflow.
Activation and initial merchant-index construction are reported separately.
Each size receives distinct real edits, stale-intent checks and exact retries;
the saved files and audit entries are verified after restart and by independent
restoration into empty stores. An additional public copy-status read requires
saved state after every mutation. These small reads run outside the command
timer and can affect pacing; final restoration alone does not prove that each
earlier acknowledgement completed its save. `--sizes` accepts a comma-separated list up to the
existing row bound; fixture images must still fit the existing 50 MiB limit.
The 250 ms p95 goal concerns warm bounded reads and edits on measured hardware.
Complete unbounded output, cold activation and provider latency require separate
measurements; their work grows with output, stored state or external services.

For a before/after comparison, generate immutable fictional inputs once from the
baseline checkout, then pass the same directory to each checkout's benchmark:

```sh
.venv/bin/python scripts/benchmark_cli_matrix.py --sizes 1000,14550,100000,110000 --prepare-fixtures /tmp/whab-fictional-seeds
.venv/bin/python scripts/benchmark_cli_matrix.py --runs 100 --sizes 1000,14550,100000,110000 --fixtures-directory /tmp/whab-fictional-seeds
```

The bulk benchmark also accepts `--fixtures-directory`. Each run copies and checks
the seed hashes, records installed versions and source identity, and flags source
changes during measurement. Keep each checkout unchanged until its run finishes.
The incremental-integrity comparison and its limitations are tracked in
[PR #211](https://github.com/Fillll/whab/pull/211).


## Atomic bulk performance evidence

Reproduce the synthetic fresh-process benchmark from the application directory:

```sh
.venv/bin/python scripts/benchmark_atomic_bulk.py --storage sqlite --transactions 100000 --runs 100 --separate-runs 3 --output /tmp/whab-bulk-sqlite.json
.venv/bin/python scripts/benchmark_atomic_bulk.py --storage json --transactions 1000 --runs 25 --separate-runs 1 --output /tmp/whab-bulk-json.json
```

The primary commands are multi-ID `trnx categorize`, mixed `trnx edit-many` and
multi-account `account classify`, each at sizes 1, 10, 50 and 100. `--atomic` selects
the bulk contract for the one-target same-value cases.
The primary SQLite matrix launches 100 fresh CLI processes per command/size;
equivalent complete separate-command workflows are measured three times. The smaller
JSON diagnostic uses at least 25 runs per size (at least 100 fresh processes per
command over the four sizes) and one baseline workflow. Some recorded JSON cases
have 100 runs and three baselines. Each result reports its exact sample counts.
Baseline p95 has only the stated small sample count; with one observation p50 and
p95 are the same observation, not a statistical percentile estimate.
Mixed single-record workflows include their revision
read and guarded advanced edit. Every intent changes real fictional records.

Measurements include startup, verified local HTTPS, output and the synchronous
portable save. A small checkpoint-counter write and a public native evidence query
after each returned checkpoint call are included as diagnostic overhead. Untimed
public copy-status checks separately require every acknowledged mutation to be
saved; checkpoint counts alone cannot prove that. Provider
latency is excluded: no provider calls or household runtime is used. Cold host/fixture
activation and each first bulk mutation are reported separately from warm p50/p95.
Fresh identical fixtures after at most 2,000 bulk changed records, plus at most
300 baseline edits and one cold batch, bound audit growth;
no history is pruned and no storage limit is raised. Each segment restores its actual
last saved container into an empty backend and checks identities, saved decisions
and complete retained history counts. Native generations and checkpoint counters
must advance once per batch versus once per target for separate commands.

The JSON comparison intentionally uses a smaller populated budget within its
full-file persistence costs and limits; it is not a same-size backend speed comparison.
The script emits raw per-process timings, total batch p50/p95, per-record costs,
workflow savings, commit/checkpoint counts, cold timings and independent restoration
evidence. Historical bulk measurements are in
[PR #188](https://github.com/Fillll/whab/pull/188); current incremental-save measurements,
target misses and validation evidence are in [PR #211](https://github.com/Fillll/whab/pull/211).
The 250 ms p95 is a measured target,
not a promise for arbitrary hardware, maximum memo sizes, cold work or full-file JSON.

## Reviewed transfer proposals and atomic pairing

CLI 2.23 with WHAB 2.81 supports strict two-leg Transfer validation and native
atomic batches. These commands operate through public ledger contracts only.

```text
Transfer proposals are suggestions, never automatic matches or reviews.
  whab "My budget" trnx transfers --since 2026-11-01 --until 2026-11-30 --format table
  whab "My budget" trnx match-transfer OUT_ID IN_ID --dry-run
  whab "My budget" trnx match-transfer OUT_ID IN_ID --agent Codex
  whab "My budget" trnx unmatch-transfer OUT_ID IN_ID --dry-run

Explicit matching: two existing posted, nondeleted transactions with no category
or a Transfer category, in different accounts, equal opposite amounts (including
two explicitly confirmed zero-value entries), same currency, within seven days. Historical closed accounts and differing
current on/off-budget scopes are supported without reopening/reclassifying them.
A date/account filter selects an
anchor; the other leg may lie outside that selection by up to seven days. Names
and bank hints are evidence, not proof. Refunds can look like transfers: inspect
both merchants/accounts/dates/amounts. All ambiguous alternatives stay explicit.
Cross-currency and unequal fee/split movements cannot be paired. Signed eligible
budget movement uses explicit dated transferFunding, not income or spending.
Same-month cash pairs net to zero; cross-month legs affect their posting months.
Stale/unavailable cash cannot create funding. Credit debt uses its
actual change without inventing cash for overpayment. No bank sync or standing
future rule is created. Proposals exclude zero-value entries; explicit matching
can pair two existing zeros without inventing a counterpart, direction or value.

List is read-only. JSON includes complete stable IDs, both public transactions,
account names, evidence, ambiguity, exact total and next offset. Default limit
100; use --offset NEXT with identical filters and require the same revision until
next=null. Over 1,000 candidates fails explicitly: narrow dates/accounts; nothing
is silently truncated. Amounts are integer minor units; currencies stay separate.

Match/unmatch is an explicit confirmation. --dry-run returns exact before/after,
revision and fingerprint without a commit. To bind a reviewed preview, copy its
--revision REV and --fingerprint HASH into the confirmation command. Without
these flags the CLI reads the current exact plan and generates revision/request
machinery internally. Execution is noninteractive, one atomic native commit,
durable checkpoint and reversible audit entry. --agent labels the audit actor;
--batch only groups history. Neither command sets reviewed=true: both records
remain unreviewed for ordinary transaction review. Notes, amounts, merchants
(including whitespace), dates, accounts and identities stay unchanged. Match
preserves category attribution and sets reciprocal transferPeerId/isTransfer=true.
Unmatch removes links, clears any now-orphan Transfer category and its attribution,
and restores isTransfer from the existing provider hint. Unmatch before changing
paired amounts/dates/accounts or choosing Expense, Income or Opening Balance.
A valid pair may assign or clear a Transfer category without unmatching. Current
budget scope or closed status does not destroy a valid historical pair.
Provider corrections/removals that invalidate a pair remove both links and leave
both unreviewed; provider hints remain distinct from a confirmed match.

Verify with trnx list (JSON includes transferPeerId) and history list/show. Undo
and redo use fingerprint/revision-guarded history commands and refuse to restore
invalid legacy Transfer labels or invalid reviewed state. Stale
state is refused. After an uncertain result, inspect the saved pair/history and
retain BOTH original IDs, action, --revision, --fingerprint and --request-id.
Exact successful retries return the original durable result after restart. Never
retry an uncertain write with fresh intent; conflicting request reuse is refused.
Unsupported backends/authorities fail before mutation. Help works offline.


Atomic transfer matching (1–100 explicit pairs):
  whab "My budget" trnx match-transfers --file pairs.json --dry-run
  whab "My budget" trnx match-transfers --file pairs.json --reviewed --dry-run --agent Codex
  whab "My budget" trnx match-transfers --file pairs.json --reviewed --agent Codex
  printf '%s\n' '[{"outId":"out-1","inId":"in-1"}]' | whab "My budget" trnx match-transfers --file - --dry-run

Complete pairs.json example (UTF-8 JSON array, maximum 2 MiB):
[
  {"outId": "out-1", "inId": "in-1"},
  {"outId": "zero-a", "inId": "zero-b"}
]
Here zero-a/zero-b are two already-existing posted zero entries confirmed by the
user; names do not establish their amounts. Inspect the exact preview.
Use stable IDs from trnx list/transfers. For nonzero pairs, outId is the positive
minor-unit outflow and inId its negative inflow. For two explicitly confirmed
zero-value entries, these are simply the first/second IDs; no direction is inferred.
Each ID may appear exactly once in the whole file.
No fuzzy matching or inferred counterpart. Every pair must pass core validation;
one invalid, missing, repeated, already paired or otherwise disallowed leg rejects
ALL pairs. Oversized batches are refused, never split. Empty batches are refused.
Pairing requires equal opposite amounts (or two explicitly confirmed zero-value
entries) in different same-currency accounts, posted/nondeleted legs within seven
days, and compatible classification. Zero and nonzero pairs may share one batch.
Closed historical accounts and different current on/off-budget scopes may pair
without reopening/reclassifying. Dated transferFunding accounts for signed
eligible budget movement; transfers never become income/spending. Same-month
cash pairs net to zero; cross-month legs affect their posting months. Unknown/
stale cash creates no funding; credit debt changes cannot invent overpayment cash.
Automatic proposals exclude zero-value entries. Explicit matching may pair two
existing zeros, without inventing a counterpart, direction or value. An unpaired
zero hint stays unreviewed until paired or independently classified. Bank hints
and merchant names are not proof; inspect the transfer audit.

This is ONE native atomic commit, revision advancement, durable checkpoint and
coherent reversible before/after audit entry for the complete batch, not repeated
single-pair edits. --batch groups history only. --agent labels the audit actor,
without changing existing category-agent attribution. Omitted --reviewed leaves
both legs unreviewed; --reviewed explicitly reviews every validated complete pair
inside that same commit. No financial fields, notes or merchant whitespace are
changed; no bank sync or persistent future matching rule is created.

--dry-run is read-only and reports exact before/after, revision and fingerprint.
Inspect every pair, then bind the chosen preview with --revision REV and
--fingerprint HASH. Omitting them previews current state internally. Execution
stays noninteractive. A stale revision or changed fingerprint rejects all changes.
JSON is complete; --format table shows every saved before/after record. Verify
trnx list and history list/show. Guarded undo/redo refuses invalid legacy Transfer
labels or invalid reviewed state; undo to safely unclassified, unpaired records remains allowed.

After an uncertain response, inspect saved pairs/history and retain the ENTIRE
reported intent: exact ordered file, --reviewed choice, original --revision,
--fingerprint, --request-id, --agent and --batch. Repeat that exact command only;
successful retries return the original durable receipt after restart, without a
second mutation/history/save. Never retry with fresh intent. Conflicting reuse
is refused. Unsupported authoritative backends fail before mutation. Legacy paired-
transfer portable formats require WHAB 2.81 or newer. Current SQLite journal saves
require WHAB 2.83 with SQLite 1.31 or newer; older readers refuse them. Help works
offline. Use match-transfer for one pair with its existing result shape, or
match-transfers for a batch and optional review in the same commit.


A confirmed Transfer has exactly two reciprocal, valid legs. A provider hint,
a merchant name or an isolated Transfer category does not prove a pair. A zero
amount imported hint has no inferred direction and is excluded from proposals.
Two explicitly confirmed existing posted zero entries can be paired. An unpaired
zero hint stays unreviewed until paired or classified on independent evidence.

Audit first (read-only):
  whab "My budget" trnx transfer-audit --format table
  whab "My budget" trnx transfer-audit --since 2026-01-01 --until 2026-12-31
  whab "My budget" trnx transfer-audit --offset NEXT --limit 100
The inclusive dates select audited transactions. Inspect total/next and keep the
same revision across pages; next=null means complete. Default limit 100; no silent
truncation. JSON exposes stable IDs, exact saved records and issue reasons.

Repair only explicitly inspected legacy issues:
  whab "My budget" trnx repair-transfers TX1 TX2 --dry-run --agent Codex
  whab "My budget" trnx repair-transfers TX1 TX2 --revision REV --fingerprint HASH --agent Codex
Repair clears invalid reviewed flags, orphan Transfer classification and invalid
links, as shown by the exact core before/after preview. Include every affected
malformed counterpart explicitly. It preserves import hints, identities, amounts,
dates, merchants (including whitespace), notes, account balances and history.
It neither manufactures a missing leg nor guesses a category or counterpart.
Explicit non-Transfer categories are retained; imported hint evidence cannot
override their financial treatment after repair.
After repair, unpaired hints (including zero values) stay unreviewed. Inspect trnx list and
history list/show; use match-transfers only for confirmed complete pairs.
An already unreviewed hint can appear as unchanged in the exact repair receipt.
Audit history is permanent; guarded undo/redo refuses to restore invalid legacy
Transfer labels or invalid reviewed state, including an invalid pre-repair state.

1–200 explicit transaction IDs (up to 100 malformed pairs); all validation precedes one native atomic commit,
revision advancement, durable save and reversible audit entry. One invalid,
missing, duplicate or incomplete repair selection rejects the entire operation.
No automatic upgrade/read cleanup, bank sync or future matching rule. --batch
groups history only; --agent records the audit actor. Normal use is noninteractive.

--dry-run returns exact changes, revision and fingerprint without mutation/save.
Bind a chosen preview with --revision and --fingerprint; otherwise the CLI previews
current state internally. Stale state or changed fingerprints fail safely. After
an uncertain result, inspect saved records/history and keep the complete original
IDs, revision, fingerprint, request ID and actor/batch metadata. Exact successful
retries return the durable original receipt, including after restart, without
duplicated changes/history/saves. Never retry with a new intent. Unsupported
authorities fail before mutation. JSON is complete; tables show every before/after.
All help works offline.

```

See the [reproducible atomic transfer benchmark](benchmarks/README.md) for fresh-process
1/10/50/100-pair runs, durable checkpoint counts and actual saved-budget restoration.

## Income categories

```sh
whab "My budget" category create Salary --parent Finance --type income
whab "My budget" category classify "Finance / Salary" --type income --dry-run
whab "My budget" category classify "Finance / Salary" --type income --agent Codex
whab "My budget" category list --parent Finance --format table
whab "My budget" trnx categorize TX1 TX2 --category "Finance / Salary" --agent Codex --dry-run
whab "My budget" trnx categorize TX1 TX2 --category "Finance / Salary" --agent Codex
whab "My budget" category classify --help
```

Create the Finance parent first if absent (`category group create Finance`). Categories
accept IDs, unique exact names or `Group / Category`; Unicode is supported and no
fuzzy match is chosen. JSON is complete by default; tables show Expense/Income/Transfer.
`--type expense` is the default for creation and reverses an explicit classification.

Income is a financial type, independent of names, groups and review status. Income
has target zero and **no monthly assignments**, even zero rows. Conversion refuses
an existing target or assignments without removing anything. Create a new Income
category when an old envelope must be retained. A neutral parent can contain both
Income Salary and Expense Fees.

Posted external Income inflows in eligible on-budget non-credit accounts contribute
once to income and Ready to Assign; reversals reduce income. Pending, deleted,
transfer and off-budget records do not fund it. Credit-card inflows remain excluded.
Expense-category refunds/reimbursements reduce expense activity. Money stays in its
own currency; no bank sync, merchant inference or automatic review occurs.

Older categories retain Expense treatment and every saved record remains unchanged
on upgrade. Legacy uncategorized inflows keep their funding behavior for compatibility,
without being labeled genuine Income. `summary.classifiedIncome` and
`summary.unclassifiedIncome` split the existing `income` total. Explicitly categorizing
an eligible legacy inflow into Income preserves its income/RTA contribution.

Changing a referenced category's type affects historical income, spending and RTA.
**Preview first**: `classify --dry-run` shows exact category before/after plus summary
impacts for months represented by transactions, assignments or budget start. It is
read-only. Normal classification uses one observed revision, unique request ID,
native atomic commit, durable save and permanent reversible audit entry. `--agent`
and `--batch` label history. Omitted review stays unchanged for valid classified rows. Assigning classification
to an invalid legacy reviewed row makes it unreviewed unless explicitly reviewed. Use explicit `trnx review` separately when wanted.

`trnx categorize` supports 1–100 IDs and `--dry-run`; `trnx edit-many --file changes.json`
or `--file -` supports mixed category/review/note edits in one atomic commit/save.
`--batch` groups history, not commits. Whole-batch validation and exact retries remain
unchanged. Kind configuration requires supporting native storage; unsupported
adapters fail before mutation. No automatic historical reclassification is performed.

On stale state, read and reconsider. On an uncertain response retain the **entire**
original intent and inspect history; never retry with a new ID/revision. Exact retries
use `--request-id`, `--revision` and identical type/actor/batch metadata, and cannot
create another change/history/save. Success verifies the saved category hierarchy.

## Classification before review

WHAB 2.81 supports Expense, Income, Transfer and Opening Balance child types (`kind` in public
records, `--type` in CLI). Missing kind remains Expense. Income, Transfer and Opening Balance have
no expense target or assignment rows. Transfer is explicit account movement,
excluded from ordinary income/spending without changing account balances. Exactly two valid reciprocal legs are required for Transfer classification or review.
Matching requires equal opposite posted amounts, different same-currency
accounts and dates within seven days. Two explicitly confirmed existing posted
zero entries may also be paired; outId/inId are first/second labels for that pair,
without inventing financial direction. Zero pairs and nonzero pairs may share one
atomic batch. Automatic proposals exclude zeros. Closed historical accounts and mixed current
budget scopes are supported without reopening/reclassifying. Single-pair matching
leaves unreviewed; bulk matching can explicitly review in the same commit with
`match-transfers --reviewed`. Imported hints, including zero amounts, do not prove
a pair; inspect `transfer-audit` before explicit guarded repair.

A posted, nondeleted transaction needs a valid Expense, Income or Opening Balance
child, or a valid complete Transfer pair, before explicit review. A bank hint or
unpaired Transfer category is insufficient.
Assigning classification does not manufacture review. Removing the last valid
classification makes a transaction unreviewed in the same native operation. An
explicit clear+review rejects the whole operation if no eligible classification
remains. A complete valid pair remains classified when its optional Transfer
category label is cleared, so it can keep its review status. Mixed batches validate
their final proposed state atomically.
Pending records cannot be reviewed. Undo/redo cannot restore a newly invalid review.

Old saved reviewed/unclassified flags and historical audit hashes remain readable
and unchanged on upgrade/read. `trnx review-audit` reports them; cleanup is a
separate, explicitly authorized public review operation with dry-run and audit.
New imports do not derive review from an unclassified source clearing flag; YNAB
clearing/flag information remains in its original memo metadata. Ordinary bank
updates retain untouched legacy invalid flags for that explicit cleanup, while
classification/pending transitions enforce the rule. No merchant inference, bank
synchronization or automatic production cleanup is introduced.

```sh
whab "My budget" category group create Finance
whab "My budget" category create Salary --parent Finance --type income --agent Codex
whab "My budget" category create Transfers --parent Finance --type transfer --agent Codex
whab "My budget" trnx match-transfer OUT_ID IN_ID --agent Codex
whab "My budget" trnx review TX1 --reviewed --dry-run --agent Codex
whab "My budget" trnx review TX1 --reviewed --agent Codex
whab "My budget" trnx review-audit --format table
whab "My budget" trnx review TX2 TX3 --needs-review --dry-run --agent Codex
whab "My budget" trnx review --help
whab "My budget" trnx review-audit --help
```

Review supports 1–100 explicit IDs, one observed revision/request ID/native commit
and durable save; no splitting or silent skipping. One invalid target rejects all.
`--batch` only groups history. Mixed classification+review uses `trnx edit-many`
JSON/files/stdin. Omitted review remains unchanged for an already valid classified
record; assigning a category to a legacy invalid reviewed row makes it unreviewed
unless review is explicitly requested in the same valid edit. Exact retries retain
the entire original intent, actor/batch, revision and request ID, returning the
original receipt without another change/history/save. Stale/uncertain results
never trigger an automatic fresh intent. JSON is complete; tables are readable.

Audit is read-only with inclusive `--since`/`--until` bounds, complete results or
an explicit existing 16 MiB size error. Narrow dates rather than truncating.
Native SQLite/JSON advertise optional `ClassifiedReview`; the public `review_policy`
query probes the authority. Unsupported storage/remote authorities fail before
classification/review writes. Financial rules remain in core; adapters retain
atomic persistence, annotations, original/import records and native receipts.

## Opening balances

WHAB 2.79 adds `opening_balance`, displayed as **Opening Balance**. The type is
independent of a category's name: naming an Expense category “Opening Balance”
does not change its treatment. Create an explicit technical child, or preview
and classify an existing zero-target child with no monthly assignment rows.
Income, Transfer and Opening Balance cannot have expense targets or assignments.

Opening entries represent existing cash or debt and are excluded from ordinary
income, spending, purchases and payee analytics. Posted entries in eligible
on-budget non-credit cash accounts contribute signed `openingFunding` in their
transaction month. Prior-to-budget entries are already carried in; later months
carry existing balances forward without counting the opening amount twice.
Credit debt and off-budget balances never become opening funding. Stale/unknown
account balances remain excluded; classification does not verify imported estimates. The monthly
identity is `income + openingFunding + transferFunding + carriedIn - assignedNextMonth - assigned`.
Budget disclosures and Insights show opening funding separately from income.

Existing imported zero-amount opening entries can be classified and explicitly
reviewed. Ordinary transaction creation and financial amount edits still require
nonzero amounts. Pending/deleted records cannot be reviewed. Categorization never
auto-reviews, changes amounts/account balances or infers a transfer. No upgrade,
read or bank sync creates a category or reclassifies historical transactions.
Original import notes, merchant whitespace, identities and history are preserved.

```sh
whab "My budget" category group create Finance
whab "My budget" category create "Opening Balance" --parent Finance --type opening_balance --agent Codex
whab "My budget" category classify "Finance / Initial funds" --type opening_balance --dry-run
whab "My budget" category classify "Finance / Initial funds" --type opening_balance --agent Codex
whab "My budget" trnx categorize OPENING_TX ZERO_OPENING_TX --category "Finance / Opening Balance" --dry-run --agent Codex
whab "My budget" trnx categorize OPENING_TX ZERO_OPENING_TX --category "Finance / Opening Balance" --agent Codex
whab "My budget" trnx review OPENING_TX ZERO_OPENING_TX --reviewed --dry-run --agent Codex
whab "My budget" trnx review OPENING_TX ZERO_OPENING_TX --reviewed --agent Codex
whab "My budget" trnx list --format table
whab "My budget" trnx review-audit --format table
```

Dry-run shows exact before/after classification and monthly impacts, including
`openingFunding`, income, spending and Ready to Assign, without mutation/save.
Writes retain one revision/request ID, audit attribution, guarded undo/redo and
exact retry recovery. After uncertainty, retain the complete original intent;
never resubmit with a new request ID. Unsupported authorities reject opening
classification before mutation; the public `opening_balance_policy` query reports
support. Transaction-list JSON exposes `categoryKind`; its table shows a readable
Type column (Opening Balance). Older optimized authorities may omit this field,
shown as unavailable rather than inferring a type from its name. Root,
category, create/classify and review `--help` work offline.

## Insights for agents

Use `whab BUDGET insights --help` to see the commands. Start with `list` on the
intended budget. Only enabled plugins appear there. Web can be disabled.
Each command prints one JSON object on stdout. Save it privately or pipe it to a
plotting tool. For a fictional budget called Practice, try the following.

```sh
whab Practice insights list
whab Practice insights overview --month 2024-02
whab Practice insights categories --month 2024-02
whab Practice insights payees --month 2024-02
whab Practice insights filters --currency USD
whab Practice insights subscriptions --month 2024-02 --currency USD
whab Practice insights subscriptions --month 2024-02 --category 'Fun / Music' --cadence annual
whab api describe --offline --plugin cli --operation insights.subscriptions --json
whab Practice insights monthly-spending --from 2023-09 --to 2024-02 --group-by category --account Checking
whab Practice insights spending-pace --month 2024-02 --compare average3 --exclude-group Trips
whab Practice insights spending-pace --month 2024-02 --compare range --from 2023-01 --to 2023-12
whab Practice insights spending-pace --month 2024-02 --compare months --reference 2023-12 --reference 2024-01
whab Practice insights transaction-calendar --day 2024-02-14
whab Practice insights plugin monthly-spending --group Trips --contributors
```

Check `budgetId`, `revision` and `data.currency` before joining results. Each
read uses one ledger revision. A changed revision means you should read again.
Money is in **integer minor units**. Divide by `10 ** data.currencyMinorUnits`
when plotting. For example, USD 25000 is 250.00. Never sum different currencies.
Omit `--month` for this month and `--currency` for the budget's default.
The local CLI returns real values even when the browser hides amounts.

| Command | What to plot from `data` |
| --- | --- |
| `overview` | `summary`, `purchases`, `trend` by month and `changePercent` (null without a positive prior total) |
| `categories` | `categories` ranked by positive net `spent`, plus `uncategorized` |
| `payees` | `payees` ranked by positive net `spent`, up to five after categorized refunds |
| `monthly-spending` | `insights[0].chart.months` along the x-axis, each `series[].values` stack and the net `totals` line |
| `spending-pace` | `insights[0].daily_chart.focus` and `comparisons[].values` are cumulative from day 1. `comparisonMonths` lists the inputs. `throughDay` is the last day shared by all lines. `focusTotal` and each comparison's `total` and `difference` (focus minus comparison) use that day. |
| `transaction-calendar` | `insights[0].calendar.days` with ISO dates, `inflow`, `outflow` and `transactionCount`. Monthly totals are on the calendar. |

Use the plugin ID after `insights plugin` to read additional reports.
Inspect `data.insights[]` for title, value, detail and any chart. Text-only
plugins own their display strings. Discovery does not invoke a reporting hook.
If a plugin is missing, inspect `whab Practice plugin status`. Reading never
enables a plugin, syncs a bank or changes the ledger.

Monthly spending defaults to six months ending at `--to` or `--month`. Use
`--from` and `--to` for up to 24 inclusive months and `--group-by group` or
`category`. Add `--contributors` for up to five transactions per bucket. Each
series' optional `contributors` arrays line up with the months. Positive
`amount_cents` means spending and negative means a refund, in the currency's
minor units. Calendar flow totals are positive magnitudes. Only `--day` expands
one day with category outflows and signed transactions (outgoing negative).
Treat payees and transaction details as private.

Spending pace compares with `previous` by default. Use `--compare month` with
one `--reference`, `months` for up to six separate lines, or `selected` for the
average of up to 24 references. Use `average3`, `average6`, `average12` or
`range` for completed months. A range needs both endpoints. Missing future
days of the current month have no values. Completed shorter months carry
their final total forward.

**Subscriptions** needs the active Subscriptions 1.5+ plugin. Restart WHAB
after enabling it. Run the report without filters first to read `data.choices`.
Repeat `--payee`, `--category`, `--account` or `--cadence` to include multiple
exact labels. Choices within each filter combine, and different filters intersect.
The default month is the current month and the default currency is the budget's.

Graph `data.months` in order for 12 months of posted charges. Compare
`data.estimatedMonthly`, `data.estimatedAnnual` and `data.actualMonth`.
Each row in `data.byCategory` and `data.byPayee` has a name, monthly estimate
and actual amount. A null row estimate means there is no active bill with a
known frequency for that row. Check `data.unknownPlans` before interpreting
the total. The read uses existing labels and never runs classification.

Use `whab Practice insights subscriptions plans --month 2024-02` for active
and past plans as of that month. The latest payment supplies the display labels.
The estimates in the overview reflect active plans. Use `payments` to review
one month of individual charges, including transactions excluded from labeling.
Both reads support the same four filters as the overview. Treat the results as
private. They include payment IDs, accounts, payees and fingerprints.

```sh
whab Practice insights subscriptions payments --month 2024-02 --status unclassified
whab Practice insights subscriptions plans --account Checking --cadence monthly
whab api describe --offline --plugin cli --operation insights.subscriptions.plans --json
whab api describe --offline --plugin cli --operation insights.subscriptions.payments --json
whab api describe --offline --plugin cli --operation insights.subscriptions.set-label --json
```

Only `set-label` saves a decision. Use the `revision` from the payment read
and the chosen payment's `id` and `fingerprint` in place of the placeholders.

```sh
whab Practice insights subscriptions set-label --transaction-id ID --fingerprint HASH --revision REV --request-id manual-1 --cadence monthly
```

Use `--not-subscription` in place of `--cadence monthly` to reject a match.
The decision also applies to matching payments in that account with the same
merchant, amount, currency and billing day, including future imports. It leaves
categories, balances and review flags unchanged. Reuse a request ID only for
an identical retry. If the revision or fingerprint changed, read payments again
and verify the row before submitting a new decision.

For a six-month overview ending in the chosen month, run
`whab Practice insights overview --month 2024-02 --group-by category --group Trips`.
The account default is on-budget. Read `data.accounts` for both sections,
then select any accounts by name or ID with `--account`. Use `--all-accounts`
for both sections together, optionally with `--exclude-account`. Exclusions
alone start from on-budget accounts. Use `--group-by group` (default) to
combine children after filtering. `data.breakdown.months` orders the
filtered `totals` and each series' `amounts` and `sharesBps`. Divide amounts
by 10 to the power of `currencyMinorUnits` and shares by 100 to show percentages.
Refunds reduce net spending. Only positive net amounts contribute to shares,
which are null if there are none. `breakdown.purchases` and
`breakdown.changePercent` reflect the selection. Top-level summary, purchase
count, comparison and trend retain the unfiltered on-budget scope.

Spending overview, Monthly spending and Spending pace accept repeated `--account`, `--group` and `--category`
options. Pass an exact label or ID from `insights filters` for that currency,
including `Group / Child` or `Uncategorized`. Use `--exclude-account`,
`--exclude-group` or `--exclude-category` to remove choices. Pick one direction
per filter. Choices within a filter are combined and filters intersect.
Omitted filters include all eligible activity. Narrow the range on size errors.
Correct unknown or ambiguous labels using IDs, then rerun the read.

## Transaction tags

These local commands use the selected budget and its personal workspace. Use the exact case-insensitive name or a stable ID returned by `tags list`. Quote hex colors. An omitted color defaults to blue on creation or retains the current color on rename. Names must be unique and contain 1–100 printable characters. Subscription is reserved.

```sh
whab Practice tags --help
whab Practice tags list
whab Practice tags create Business --color '#386ec7'
whab Practice tags create Tax
whab Practice tags rename Business Work --color '#6055b7'
whab Practice tags assign tx1 tx2 --tag Work --tag Tax --agent Codex --dry-run
whab Practice tags assign tx1 tx2 --tag Work --tag Tax --agent Codex --expected-revision REV
whab Practice tags remove tx1 tx2 --tag Tax --dry-run
whab Practice tags assign tx3 --tag Subscription --cadence monthly --agent Codex
whab Practice tags history tx1 tx2
whab Practice tags delete Tax --dry-run
whab Practice trnx list --tag Work --tag Tax --exclude-tag Subscription
whab Practice trnx list --untagged
whab Practice insights overview --tag Work
whab Practice insights subscriptions --exclude-tag Tax
whab api describe --offline --plugin cli --operation tags.assign --json
whab api describe --offline --plugin cli --operation transactions.list --json
```

Replace the example IDs and REV with the reviewed transaction IDs and preview revision. Omit `--dry-run` to commit. Each write accepts `--agent`, `--dry-run` and `--expected-revision`. Refresh and preview again after a revision conflict. On interruption, inspect the rows and history before retrying. Delete removes the definition and every assignment. Removing one assignment leaves the definition and other memberships intact.

`tags list` returns `data` with `id`, `name`, `color` and `builtIn` per tag. The same objects appear in each transaction's `tags` array. `tags history` lists UTC events newest first, with the transaction ID, tag ID and name at the time, action and actor. An agent name is self-declared. Omit it for User. This is separate from `categoryAgent`. Reads and dry runs leave the budget unchanged.

Repeat `--tag` for any match and `--exclude-tag` to omit matches. Exclusions win. `--untagged` works alone or alongside includes. These filters combine with dates and merchant filters, and work on category, payee, overview, monthly spending, spending pace, calendar and subscription reports. Use `data.breakdown` for the filtered overview. Subscription management and whole-budget summaries have separate scopes. With Subscriptions enabled, posted expenses can be marked weekly, monthly, quarterly, annual or unknown without AI. Omit cadence to keep the current value. A negative correction prevents an automated positive match.

Each subcommand has `--help`. Substitute `tags.list`, `tags.create`, `tags.rename`, `tags.delete`, `tags.remove` or `tags.history` for `tags.assign` above for its input and output schemas, side effects, errors and examples. No connection or credentials are needed for offline discovery.

## Transaction history

On a saved transaction, use the history button just before the date to see
the current payment, the original record if known, provider values retained
for overrides and the most recent editor of each recorded field. Expand an
event for identifiers and exact values.
A missing original means WHAB cannot prove the creation from the available
journal. The earliest known state may already include edits. A payment that
changed IDs when posted links to its pending history where the provider supplied
a recorded replacement.

Click a session name to see all its changes in this budget. **Back** returns to
the payment. **Open in Transactions** locates the transaction in the register.
**Settings → Budget history** also searches across transactions. Open **More
filters** to combine IDs, actor, interface, account, category, payee, operation
and local timestamps. Bookmark the internal URL to reopen the search. URLs can
contain your search terms and IDs. Keep them private. Use **Snapshots and undo**
for the existing guarded actions. Sessions are read-only and have no rollback.

Run these examples only in a fictional practice budget. Substitute real IDs from
that fixture. Set the label and ID once in a dedicated agent process.

~~~sh
export WHAB_AGENT=Codex WHAB_SESSION_ID=review-1 WHAB_SESSION_NAME='May review'
whab Practice trnx categorize tx-1 --category Groceries --batch pass-1 --reason 'Checked receipt'
whab Practice trnx note tx-2 --append 'Checked' --batch pass-2
whab Practice trnx history tx-1 --original
whab Practice trnx history tx-1 --field category --format table
whab Practice history sessions --agent Codex
whab Practice history session review-1 --agent Codex --summary
whab Practice history session review-1 --agent Codex --limit 10
whab Practice history list --events --actor-type user --interface web --since 2026-05-01 --until 2026-05-31
whab Practice history show EVENT_ID
whab api describe --offline --plugin cli --operation transactions.history --json
whab api describe --offline --plugin cli --operation history.session --json
unset WHAB_AGENT WHAB_SESSION_ID WHAB_SESSION_NAME
~~~

Use explicit `--agent`, `--session-id`, `--session-name`, `--agent-instance`,
`--parent-session-id` or `--reason` to override the corresponding WHAB variables.
Other defaults are `WHAB_AGENT_INSTANCE`, `WHAB_PARENT_SESSION_ID` and
`WHAB_REASON`. With an explicit Codex label and no supplied session ID, the CLI
can use `CODEX_THREAD_ID`. Metadata is optional, permanent and self-declared.
Never send secrets, prompts or authentication session IDs. Repeat the same
metadata on an exact retry. A session can span batches. The agent label and
stable session ID together distinguish identically titled conversations.
A generic User has no recorded personal identity. Older events may have no
known channel or session. Missing metadata is null.

By default commands print JSON. Amounts are exact integer minor units with
positive outflows. Pass the returned `data.next` unchanged to `--before` with
the same filters until it is null. A single date includes the whole UTC day.
Plain `history list` and `history show ENTRY_OR_BATCH` keep their journal
format. Filters or `--events` return record-level events with annotations.
Tag history comes from the portable tag document. Subscription decisions come
from the enabled plugin. The current category badge can change without
erasing either the tags or the recorded editor. Older journals and plugin
records retain their existing information and checksums.
