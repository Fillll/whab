# JSON storage plugin

`whab_plugin_json` is independently packaged local storage. It stores both
personal and fictional demo workspaces in one versioned JSON data file at
`<budget runtime>/data/whab-<environment>.json`. Sandbox and production use
different files. It uses no database driver or other storage implementation.
The host supplies financial commands, currency rules and workspace projections.

Install its wheel with a compatible host (WHAB 2.72+ within major 2), then select
`WHAB_STORAGE=json` for a new original runtime or initial CLI budget creation.
An opened budget chooses its backend through its manifest. Selecting JSON does
not migrate an existing ledger. JSON belongs to the supported bundled set;
installation does not select it. SQLite remains the original-runtime default.

## Commits, locking and recovery

Version 1.13 with WHAB 2.69 implements optional `CategoryDeletion`. The shared core
refuses every referencing transaction (including tombstones), every nonzero
assignment, and any group with children. An unused child and its zero-only rows
are removed from one detached candidate, preserving exact removed rows in audit
history for guarded undo/redo. Any blocker leaves all zero rows unchanged. Monthly
monetary results and rollover rules are preserved. Deletion retains its empty parent; a separate empty-group deletion removes only that parent. The
validated candidate, audit history and native receipt commit together through the
normal atomic replacement. All other financial/provider data and previous history
are retained. No schema migration, cascade or bank sync is introduced.

Missing runtime/data directories are created one level at a time, with each new
entry's parent and the new directory flushed before file commits can succeed.
Existing directory permissions and intentional runtime-root symlinks are retained.
One stable sibling `.json.lock` file holds a nonblocking exclusive POSIX advisory
lock for the backend's lifetime. macOS and Linux are supported; platforms without
POSIX locking fail explicitly. The lock inode remains stable while the JSON data
file is atomically replaced. Competing cooperative writers are rejected.
Unexpected data-file or lock replacement, deletion, links and external edits stop
the writer. Preserve conflicting revisions before reopening; there is no automatic
merge or fallback. These cooperative guards are not a security sandbox.

Every mutation runs under the budget backend's lock against a detached candidate.
The complete candidate's types, references and bounds are validated before writing
a private temporary file, flushing it, atomically replacing the data file, flushing
the parent directory, and publishing the candidate in memory. Imports batch all
records into one commit. The native file records an authority epoch, increasing
generation and unique operation identity. `commit_evidence()` returns the public
`CommitEvidence` record: budget/environment and instance identities, authority epoch,
logical generation, last operation, role and complete-state digest. It exposes no
financial records or credentials. The diagnostic `commit_status()` reports the
last committed or uncertain operation/generation.

A failure before replacement leaves the previous committed generation authoritative.
A failure after attempting replacement raises `CommitUncertain`, fences subsequent
reads and writes, and exposes the attempted operation/generation through that error
and `commit_status()`. Close and reopen to inspect the durable identity before
retrying. Do not treat that financial change as rolled back or blindly repeat it.
Interrupted replacement leaves one complete old or new file; temporary files are
not authoritative. Host migration/copy journals and promotion fencing remain a
separate coordination requirement.

## Local authority and complete transfer

Native schema 2 added persistent instance identity, role, transition identity and
durable command receipts. Native schema 3 adds replica watermarks and prepared
promotion identity. Opening schema 1 or 2 upgrades through the same atomic commit
path, preserving its epoch, generation, financial records and existing identities.
Before changing the active file, the upgrader durably saves its exact private
bytes in a sibling `<active filename>.schema1-recovery` or `.schema2-recovery`
artifact with private file
permissions. It never overwrites that artifact: an existing different recovery
file stops the upgrade and preserves both originals. Disk-full or backup-flush
failure retains the original schema as authoritative. The recovery artifact is never selected
as active storage or included in portable exports; protect it like the live ledger.
An older JSON plugin must not open a newer native schema. Restore an
appropriate preserved artifact before downgrading; it represents the state
before upgrading and excludes later changes. Runtime keys remain outside both
files. Portable `budget.json` payloads retain their sanitized format 1.

Version-1 `storage.authority`, `storage.commands` and `transfer.local` capabilities
support host-coordinated same-device migration. A fresh destination must be created
as `staged`; import refuses active primary storage and saved destination data.
Complete transfer preserves both workspaces, deleted history and images, import
identity, exact encrypted tokens, provider associations, masks and cursors. Runtime
keys stay with the host. This protected snapshot is never a portable export.

Role changes compare the complete expected evidence under the writer lock. Staged,
copy, fenced and retired instances reject every ordinary mutation; reopening cannot
reset that role. Activation requires the host's matching transition identity and a
fresh authority epoch. Role-only changes retain logical generation and state digest.

`execute_operation()` commits a fixed data command, result receipt, generation and
financial/provider state together. Exact retries return the original result before
checking the old generation. Conflicting operation identities fail. At most 4,096
receipts are retained; an expired or unknown operation with stale evidence is
rejected instead of executed. The host owns migration decisions, copy promotion and
recovery orchestration through these optional public contracts.

The version-1 `storage.replica` contract updates a `copy` instance from a coherent
primary snapshot. `apply_replica()` commits both workspaces, protected provider
records, durable command receipts and its `ReplicaWatermark` in one replacement.
The copy retains its own instance identity and records the source instance, epoch,
generation and operation identity. The watermark also identifies the host-owned
namespace generation/digest; opaque plugin files remain the host's responsibility.
Exact replay is harmless after a missing response. Older financial or namespace
generations, a changed source/epoch and conflicting same-generation payloads fail
without replacing saved copy data. Reopening validates native copy data against
its persisted watermark. Copy failure does not change the primary's commit.

Promotion is explicit. `prepare_promotion()` compares complete copy evidence and
the exact watermark, then durably records the transition and blocks further copy
updates. A matching `abort_promotion()` removes that preparation without changing
data. The host must catch up, validate namespaces, fence the primary and durably
choose authority before `set_role()` activates the prepared copy with a fresh
epoch. Neither a copy nor a stale queued update can activate itself.

Serialization and durability are synchronous I/O. The host's existing blocking-I/O
execution path must call storage methods; do not call a full-file mutation directly
on an asynchronous UI event loop. Large ledgers require proportionally more memory
and disk work per mutation. This backend favors inspectable local persistence over
SQLite's indexed query and incremental-write performance.

## Data and portable files

The native file includes ledger history, allocations, funding, rollover, import
identities, validated receipt bytes encoded as base64, and protected provider records
with account associations/checkpoints. Providers supply encrypted token strings
through the existing privileged storage contract. Encryption keys remain in the
owning runtime configuration outside the JSON file; the backend neither creates
bank connections nor decrypts tokens. Other plugins retain host-managed namespaced
settings, models and opaque files; this backend does not take ownership of them.

The live runtime JSON file is private and **is not a portable export**. Use
`export_budget_files()` to produce the sanitized `budget.json` payload, which omits
encrypted tokens, connection IDs, masks and synchronization cursors. It preserves
financial tombstones, annotations, funding/rollover, import identity and receipts.
The exact payload schema is distinct from the native runtime schema; supplying a
copied live runtime file as a portable payload is rejected. Restoring a sanitized
payload marks external account snapshots stale and requires an empty personal
workspace. Existing-cache preparation validates the supplied file while retaining
committed live data and private connections. Legacy neutral `export_budget()` and
`restore_budget()` preserve financial records but do not carry receipt bytes or
provider state.

Native files are bounded to 64 MiB; portable payloads to 50 MiB. Limits include
base64 expansion. Individual receipts retain the shared 5 MiB limit and raster images the 25-megapixel limit. The public host/SDK validates JPEG, PNG and PDF receipts; existing WebP attachments remain readable and portable. PDF-bearing budgets require WHAB 2.45 or newer.
Native validation also uses the neutral snapshot limits: 1,000 accounts, 10,000
categories, 250,000 transactions and 250,000 records per planning collection.
For each currency, the cumulative absolute values across balances, targets,
transaction history, allocations and funding may total at most
9,007,199,254,740,991 minor units. This is a historical-volume bound even when
positive and negative transactions cancel. For example, 9,008 transactions of
1,000,000,000,000 minor units each exceed it despite alternating signs. SQLite
can retain some histories outside this snapshot bound; JSON refuses them before
committing. Migration must preview and block such unsupported data rather than
silently truncate it or change authority.
The parser rejects duplicate fields, excessive nesting, unsupported schemas,
nonfinite values, invalid monetary types, dangling/duplicate references and malformed
receipt encoding. Corrupted/truncated files fail explicitly and are preserved.
Portable payloads remain format 1 and never contain replica or authority metadata.

## Validation and measured limits

Owning tests use temporary homes and fictional records. They cover public conformance,
reopen, isolation, provider annotations/checkpoints, portable receipts, strict parsing,
competing writers, external changes, disk faults and interrupted commit boundaries.
The initial developer toolkit supplies additional public-contract suites; it does
not replace implementation-specific durability tests.

Run checks from `whab/app/`:

```sh
.venv/bin/python -m pytest plugins/storage/json/tests
.venv/bin/python scripts/check.py --quick
```

Run the complete repository check before submission. The synthetic benchmark at
`plugins/storage/json/scripts/benchmark.py` measures batch initialization and
full-file annotation commits without reading household records. One local macOS arm64
run on Python 3.14.8 (2026-10-23, five annotation edits per size) measured:

| Fictional transactions | Native bytes | Batch import | Median edit | Maximum edit | Reopen |
| --- | --- | --- | --- | --- | --- |
| 100 | 39,740 | 5.37 ms | 4.53 ms | 4.88 ms | 3.18 ms |
| 1,000 | 376,377 | 35.01 ms | 31.33 ms | 32.37 ms | 22.09 ms |
| 10,000 | 3,758,604 | 325.20 ms | 294.79 ms | 424.24 ms | 202.44 ms |

Every batch committed once. These observations depend on hardware, filesystem
and receipt sizes; they are not a latency guarantee. A 10,000-row annotation edit
already rewrites about 3.8 MB. Prefer SQLite for larger or frequently edited ledgers,
and benchmark the intended storage before choosing full-file JSON for that workload.
Reproduce the measurement with:

```sh
.venv/bin/python plugins/storage/json/scripts/benchmark.py --counts 100 1000 10000 --repeats 5
```


## Read-only readiness and live code

The explicit version-1 `storage.worker` contract supports compatible live code
replacement through the host's approved environment coordinator. The host drains
financial/background work before releasing the old writer, durably chooses the
new code before its first writable constructor, and retains native instance,
authority epoch and financial generation. It uses native operation receipts to
reconcile lost mutation replies; uncertainty gates this budget until explicit
recovery. This does not change storage authority or select another backend.

`StorageContext(read_only=True)` validates an existing current native schema
without creating a ledger or upgrading older metadata, and rejects all mutations.
Only compatible readers may pass candidate readiness; schema changes need an
explicit reader/upgrader strategy. See [storage workers and stopped-host repair](../../../../docs/storage-workers.md)
for the exact-host fence, protocol limits, durable request replay and recovery.
The client backend requires a separate host-managed remote adapter.

## Transaction detail corrections

The optional `edit_transaction_details(workspace, transaction_id, changes)` capability commits core-validated date, payee, amount, same-currency account and annotation edits atomically. Manual entries adjust balances together; imported corrections retain their provider balances and original edited fields. Provider refreshes preserve those overrides through posting replacements. Optional `original` records survive native reopen, portable export and copies. Existing records without corrections retain their earlier format.

## Operation documentation

The packaged [operations.json](src/whab_plugin_json/operations.json) documents this plugin's public operations, input/output schemas, fictional examples, effects, access, scope, errors and retries. Read it offline with `whab-cli describe --plugin json`, add `--json` for structured metadata, or use operation-specific `--help` for public CLI commands. Local-only settings and SDK callbacks are explicitly labeled and are not made remotely callable by documentation. Delegated ledger operations are described by `whab-cli describe --plugin core`.


## Explicit bank account setup

WHAB 2.59 adds the optional durable `configure_bank_sync` native operation. It validates provider ownership, unique destinations, compatible currencies and explicit inclusive date/all-history choices, then atomically saves the connection’s account mapping. Linking an auto-created bank account to an existing account moves references without changing transaction IDs, receipts or annotations. Already imported history is retained; cross-source overlap is not automatically reconciled. Future imports filter new records by the saved date while still processing modifications and pending-to-posted matches for known bank transactions. Lowering the cutoff resets the cursor for idempotent provider replay. Protected local transfers retain the settings; portable exports continue to omit provider credentials and protected connection state.


## Category agent attribution

With WHAB 2.61, `supports_category_agent()` returns `True`. The optional
`categoryAgent` label is persisted atomically with explicit category edits through
`edit_transaction_details`. Public reads, review-only edits, provider refreshes,
posting replacements, checkpoints, reopen and portable exports retain it. Manual
category writes without a label clear it; existing history remains unlabelled.
This self-declared label is separate from import `source` and review state.
See the [SDK contract](../../../../docs/plugins.md#explicit-categorizing-agents).

## Financial history

See the [budget history workflow](../../../../docs/usage.md#budget-history).
This version requires WHAB 2.62+. History is saved atomically with financial
changes and retained across reopen and exports. Earlier changes are not backfilled.

## Empty manual account registers

With WHAB 2.86+, optional `supports_manual_account_creation()` advertises the
shared `add_account` fields `balanceUnknown` and `uniqueName`. Unknown balances
require an initial zero activity accumulator; historical entries retain the
unknown opening/current balance. No opening transaction or bank connection is
created. The optional unique-name guard rejects stripped, Unicode-casefolded
duplicates atomically within the workspace. Exact durable retries return the
original stable ID without another account or history entry, including after
restart in the same runtime. Native and portable restoration retain uncertainty
and recorded activity. A new runtime restored from a portable file does not
inherit the original runtime's request receipt mapping; inspect the stable ID
instead of replaying creation there.
See [the shared contract](../../../../docs/plugins.md#empty-manual-account-creation-optional-whab-286).

## Durable archived accounts

With WHAB 2.64+, `supports_account_lifecycle()` advertises persistent account
`closed` state for every type, including off-budget `deposit` / `cd`. Existing
accounts default open without changing their financial history hashes or recovery
digests. Close/reopen retain identity, amounts, uncertainty, currency, annotations
and mappings. New manual entries are rejected for archives; bank merges skip their
account snapshots/transactions while open peers continue. Private per-account
cursor checkpoints survive native reopen, copy/transfer and recovery; reopening
replays from that checkpoint on the next normal sync. No synchronization is started
by close/reopen. Portable exports retain lifecycle but omit protected bank state.
See [the core semantics](../../../../docs/architecture.md#account-lifecycle-and-cds).

## Category management

This version requires WHAB 2.69+ for optional SDK `CategoryManagement`.
`category_tree(workspace)` includes real empty parents; `add_category_group(workspace,
name)` creates one; `move_category(workspace, category_id, parent_id)` preserves the
child ID, target, currency, transaction references and all monthly assignments.
The financial core validates the two-level hierarchy and duplicate destinations.
Native evidence/receipts/history commit with the metadata. SQL uses an additive
nullable `meta.category_groups` column; JSON stores the optional neutral
`categoryGroups` collection. Omitted metadata preserves legacy digests. Portable
and protected native copies retain explicit parents, including emptied sources.
There is no manual reorder operation; moves retain the existing ledger order.
Use the [simple CLI workflow](../../interface/cli/README.md#category-management).

Read-only `CategoryDeletionInspection.category_deletion_status` returns only the
addressed child's live/deleted reference counts and every assignment month, including
zero rows, plus nonzeroCount/nonzeroMonths. Zero-only rows permit deletion and are
removed atomically with the child while retained exactly in history. Nonzero rows
or transaction references block the entire operation. The read itself never erases
records or history. See the CLI `category show` workflow.


## Identity-preserving category rename

With WHAB 2.71 this plugin implements optional `CategoryRenaming`, explicitly
advertising support and delegating a name-only child edit to shared core validation.
Duplicate siblings are refused atomically. The category ID, parent, currency, target,
transactions, assignments, protected state and previous history stay intact. The
native mutation, reversible audit entry and durable receipt commit together using
the existing format; no migration is needed. The host's append-memo command reuses
this plugin's existing note-only edit, preserving merchant whitespace and every
unrelated transaction field. Exact public intent replays do not append twice.


## Atomic bulk edits

With WHAB 2.72 this backend implements optional `AtomicBulkEdits`.
`preview_bulk_edits(workspace, operation, edits)` is read-only; `edit_transactions`
and `classify_accounts` apply 1–100 explicit distinct targets through core validation.
Every candidate validates before writes. SQLite performs bounded updates inside one
native transaction; JSON validates a detached candidate and replaces its file once.
The operation, exact before/after financial history and durable receipt commit together,
with one generation advancement. No omitted field is normalized or overwritten.
Existing provider mappings, receipts, financial fields, imported notes and merchant
whitespace remain. There is no bank call or sync. Unsupported backends must refuse,
never emulate this contract by looping public single-record methods. Exact retries
return the original receipt before stale checks and never save twice, including after
restart. Uncertain outcomes retain their existing authority fence and recovery identity.
Undo/redo treats the entire coherent audit entry as one guarded operation.
See [CLI examples, JSON fields and dry-run](../../interface/cli/README.md#atomic-bulk-edits).

## Reviewed transfer matching

WHAB 2.74 introduced the optional public `TransferMatching` SDK capability.
Current financial rules require equal opposite amounts, same currency, distinct
accounts, posted/nondeleted eligibility and the seven-day date window. Existing
Transfer categories are allowed; other classifications must be resolved first.
Closed accounts and differing current budget scopes are supported. Explicit
confirmation may pair two existing zero-valued records; suggestions omit zeros. Deterministic proposals are read-only and preserve every ambiguous alternative;
merchant names and provider hints never prove a pair. Date/account filters select an
anchor; its counterpart may lie outside those filters. Pagination returns total/next;
over 1,000 candidates requires narrower filters. No initial-page background scan runs.

The interface plugins own presentation: Web's Transactions **Suggest transfers** panel
shows both sides and requires **Review this pair**, then **Confirm transfer match**.
CLI `trnx transfers`, `match-transfer --dry-run`, `match-transfer` and `unmatch-transfer`
use the same public operations. These single-pair commands leave both transactions
unreviewed for the normal review workflow; bulk matching can explicitly review
complete pairs in one commit. No bank synchronization or
persistent future rule is created. Refunds may look identical and require judgment.
Cross-currency and unequal fees/splits require separate explicit handling.

Confirmation uses an observed revision and fingerprint, one native operation, one
reversible before/after audit entry, one durable receipt and one synchronous checkpoint.
Exact successful retries keep operation, IDs/order, action, fingerprint, revision,
request ID and history attribution, including after restart. Unknown outcomes must
retain that intent; no fresh-intent automatic replay. Unsupported backends/authorities
fail before mutation. SQLite 1.24 and JSON 1.16 implement the capability through their
existing native transactions; remote transports delegate to the authority.

Optional `transferPeerId` is a reciprocal stable identity; absence preserves legacy
records and historical digests. Match changes only this link, `isTransfer=true` and
`reviewed=false`. Unmatch removes both links, clears any now-orphan Transfer label
and its category attribution, restores each existing `inferredTransfer` hint and
sets both unreviewed. IDs, amounts, dates, accounts, currencies, merchants (including
whitespace), notes, original metadata and receipts are retained. Unmatch before
editing a paired amount/date/account, choosing Expense/Income/Opening Balance, or
changing an account's budget scope. A valid pair may assign or clear its optional
Transfer label without unmatching. Notes/merchant/review edits preserve the pair.
Provider corrections/removals that invalidate a pair remove both links and require
fresh review; this never automatically creates another pair.

The shared contract is necessary because no previous public operation could atomically
link two transactions with reciprocal identity, validated preview and reversible audit.
Storage internals stay behind SDK/native operations; interfaces never inspect databases.

## Explicit Income category treatment

WHAB 2.76 and this adapter implement optional public `CategoryClassification`:
`supports_category_classification`, read-only `preview_category_classification`,
and guarded `classify_category`. `add_category` accepts optional `kind=income` or `kind=transfer`;
missing kind remains Expense. Core owns eligibility, funding, target/assignment
validation and preview; the adapter only persists the exact records. Kind changes
commit with one native revision/receipt and reversible audit entry. Transactions,
review status, balances, provider mappings and monthly assignments remain verbatim.
No sync or automatic historical classification occurs. Preview shows historical
summary consequences; income conversion refuses nonzero targets and **any** monthly
assignment row. Public worker and HTTPS transports carry the same contract.

Portable/history category records retain optional kind. Old records are not expanded
or relabeled, preserving their history digests and financial totals. Legacy
uncategorized inflows retain funding compatibility and are reported separately from
explicit Income. Exact retries/undo/redo and restore use the existing durability
contracts. Older adapters must not reinterpret explicit Income as an envelope.
The existing strict native/portable JSON validators retain kind and reject
unsupported fields in older adapters. No native-format migration or record rewrite
is needed. Restoring into an empty store preserves Income and all prior audit hashes.

## Classification before review

WHAB 2.81 supports Expense, Income, Transfer and Opening Balance child types
(`kind` in public records, `--type` in CLI). Missing kind remains Expense. Technical
kinds have no expense target or assignment rows. Transfer is explicit account
movement, excluded from ordinary income/spending without changing account balances.
Transfer classification and review require exactly two valid reciprocal posted
legs in different same-currency accounts, with equal opposite amounts and dates
within seven days. Two existing zeros may be explicitly paired; proposals exclude
zeros. Closed historical accounts and different current budget scopes are supported
without reopening or reclassification. Single-pair matching leaves both unreviewed;
bulk matching can explicitly review complete pairs in the same atomic commit.

A posted, nondeleted transaction needs a valid Expense, Income or Opening Balance
child, or a complete valid Transfer pair, before explicit review. A bank hint or
unpaired Transfer category is insufficient. Assigning classification does not
manufacture review. Removing the last eligible classification clears review in the
same native operation; explicit clear+review then rejects the whole operation.
Clearing an optional Transfer label on a valid pair retains its classification and
review eligibility. Mixed batches validate their final proposed state atomically.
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
whab "My budget" trnx categorize TX1 --category "Finance / Transfers" --agent Codex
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

## Explicit Opening Balance classification

WHAB 2.79 adds optional `OpeningBalanceClassification` with read-only
`supports_opening_balances()`. The public `opening_balance_policy` query probes the
actual authority; unsupported backends fail before mutation. `kind=opening_balance`
is a technical category type, independent of its name or parent. Creating or
converting one requires a zero target and no monthly assignment rows, including
zero rows. Use the existing read-only category classification preview to inspect
monthly before/after consequences, then the existing guarded public operation.

Core reports `openingFunding` separately from ordinary income and spending. Only
posted opening entries on eligible on-budget cash accounts contribute funding;
credit/loan debt and off-budget accounts never create spendable cash. Existing
amount signs, currencies, balances, transaction identities, notes, source metadata,
reviews and provider mappings are preserved. An Opening Balance is never an
automatic transfer candidate. No bank synchronization or historical inference runs.

Existing zero-valued transactions can be classified and explicitly reviewed when
posted and otherwise eligible. General financial creation/edit validation still
rejects zero amounts. Classification never automatically reviews; clearing it
requires fresh review. Native single/bulk operations retain one guarded revision,
one durable receipt and exact before/after audit state. Exact retries after restart
return the original receipt without another change; guarded undo/redo and actual
saved-file restoration retain the classification and prior history hashes.

JSON advances native format to **4** when Opening Balance appears in current
records or retained audit history. The fence stays after later writes, undo,
restore and local transfer, while replica/authority metadata stays unchanged.
Older readers reject the file before interpreting unsupported financial rules.
Existing format 3 files retain their format until Opening Balance is saved; no
existing financial record is rewritten.

```sh
whab "My budget" category create "Starting Balances" --parent Finance --type opening_balance --agent Codex
whab "My budget" category classify "Finance / Starting Balances" --type opening_balance --dry-run --agent Codex
whab "My budget" trnx categorize TX1 --category "Finance / Starting Balances" --agent Codex
whab "My budget" trnx review TX1 --reviewed --agent Codex
```

The historical-reader regression uses genuine WHAB 2.78.0 / SQLite 1.27.0 / JSON
1.19.0 source from pinned commit `ec9d8d9338ed3e239eb093d9b07d97d219f24af6`.
It creates isolated fictional current-kind and history-only files, verifies old
writable/read-only readers refuse all eight cases, checks bytes and native evidence
stay unchanged, then reopens them successfully with current code. Run from
`whab/app` with full local Git history and the development environment:

```sh
.venv/bin/python plugins/storage/sqlite/scripts/check_opening_balance_compatibility.py
```

## Atomic transaction edits and creations

WHAB 2.78 adds optional `AtomicTransactionChanges` with read-only
`preview_transaction_changes(workspace, edits, creates, preserve_balances=False)`
and native `change_transactions` using the same arguments. This adapter advertises
`supports_atomic_transaction_changes()`. A combined batch contains 1–100 explicit
existing edits and new manual records, validated by core before any write. Creation
uses a preselected canonical UUID; reusing an existing or deleted identity is refused.
The public ledger supplies the observed revision, request ID and agent/batch audit
metadata. New records are manual/unreviewed; actual amount/date/account/merchant
corrections require fresh review. Omitted values, including merchant whitespace,
notes, classification and provider identity, remain exact. Matched transfer
financial/category corrections are refused until an explicit unmatch.

The complete preview/receipt includes every before/after record (a creation has
`before: null`), new stable IDs and every touched account's before/after balance.
One native transaction stores all records, exact reversible audit history and its
durable receipt; the host performs one synchronous durable checkpoint. An invalid
item or persistence failure preserves the whole prior state. Exact retries after
restart return the same receipt without a second creation or history entry. Guarded
undo removes all records created by the batch and restores every edited original;
redo restores the entire same change with the same IDs. Portable exports/restores
retain all transaction records, correction provenance and permanent history.

For splitting an existing receipt into ordinary transactions, explicitly request
`preserve_balances=True` (public JSON `preserveBalances: true`). Core requires zero
signed transaction amount delta for each account before retaining the saved account
balance snapshots exactly. This is especially necessary for imported records:
ordinary imported corrections retain a provider/import balance snapshot, while an
ordinary manual creation changes the account balance. Without this explicit option,
those established behaviors remain unchanged. A split stores no parent/child or
synthetic transfer links and creates no extra balancing transaction.

Imported corrections retain the original fields in the existing `original` metadata
and keep the original transaction ID/source. Later provider refreshes retain the
user's corrected fields while updating the underlying original provider evidence;
new manual rows are independent and are never matched or reconciled automatically.
Provider removal/pending replacement continues the existing import contract, so
inspect subsequent imported changes before another correction. No bank sync runs
as part of an edit, creation, preview, retry or audit reversal. Existing annotation
`edit_transactions` batches and their output shape remain compatible.


## Versioned integrity compatibility

JSON 1.23 supports WHAB 2.83's
[versioned integrity records](../../../../docs/plugins.md#incremental-integrity).
Existing JSON formats 1–6 retain their canonical SHA-256 evidence; format 5
is the earlier transfer-semantics fence and format 6 retains tombstone intent. An explicit
local transfer or copy from a Merkle source retains that source's algorithm in
native format 7, including receipts, copy watermarks, reopen and promotion.
Subsequent writes preserve that version and mixed financial audit history.
Older JSON readers reject format 7 rather than misinterpret its evidence. Update
the stopped host and storage plugin together; opening a budget alone does not
advance its financial generation or silently select another backend.

## Atomic transfer pairs and integrity

The optional public `TransferIntegrity` capability adds read-only
`preview_transfer_matches(workspace, pairs, reviewed=False)` and native
`apply_transfer_matches(workspace, pairs, reviewed=False, fingerprint=None)`.
A batch contains 1–100 explicit `{"outId": "fictional-out",
"inId": "fictional-in"}` pairs: every transaction ID is distinct,
outflows are positive integer minor units, inflows negative, and paired amounts
are equal and opposite. Two already saved zero-valued records can also be paired
explicitly: the ID slots identify both records without inventing a direction or
amount. No zero-valued record is created, and automatic suggestions omit zeros.
Both records must be posted, nondeleted, in different
accounts of the same currency and at most seven calendar days apart. Existing
links, any incoming third leg, invalid categories or one invalid pair reject the
whole batch before the first write. No counterpart is guessed and no oversized
batch is split.

Every accepted batch uses one native transaction, revision advancement, coherent
audit entry, durable receipt and synchronous save. Complete before/after records
retain identities, merchant whitespace, notes, original fields, financial amounts,
account balances and category attribution. Guarded native request replay returns
the original receipt after reopening without another save. Explicit `reviewed=True`
reviews both legs of every validated pair in that same commit; otherwise matching
leaves them unreviewed. Actor and batch labels describe the single audit entry.

Historical pairs can involve an account that is now closed or accounts with
different current budget scopes. Pairing does not reopen/reclassify accounts or
change balances. Core separately accounts for the on-budget leg's signed funding
flow on each posting date, including across month or scope boundaries; paired
activity is excluded from income and spending. Ordinary Transfer classification and review require a valid
reciprocal exactly-two-leg pair. Imported flags remain evidence only.

`transfer_audit(workspace, parameters)` is read only, with inclusive `since`/`until`
and explicit `offset`/`limit` pagination. It reports invalid, missing or shared
links, orphan Transfer categories and unpaired zero-value imported hints. A zero
hint stays unreviewed until an explicit valid existing zero-zero pair is confirmed
or it is independently classified on other evidence. Nothing is repaired on read or open. `preview_transfer_repair(workspace, transaction_ids)` and guarded
`repair_transfers(workspace, transaction_ids, fingerprint)` repair 1–200 explicit
invalid rows by clearing invalid links/Transfer classification and leaving them
unreviewed, preserving original hints and every financial field. Every connected
invalid counterpart must be selected. History reversal remains guarded and cannot
reintroduce an invalid reviewed/Transfer classification. No repair invents or
deletes transactions, reclassifies an account, or triggers bank synchronization.

Native format 5 fences older readers once paired transfers are retained in current
state or audit history. The floor never decreases after undo/unmatching and is
retained by saved-file and complete local restoration. Existing older native
ledgers remain readable for explicit audit; opening them does not repair records.

Saved `.whab` files also fence older financial interpretations: their sanitized
JSON payload uses `formatVersion: 2` while pairs remain in current records or
permanent history, including after undo/unmatching. Pair-free legacy payloads
remain version 1; this plugin reads both versions. Older plugins reject version 2
before restoring records into the destination. Plugin `state_version=1` remains
unchanged because settings, state and ledger record schemas are unchanged; the
payload header declares the required financial interpretation, independently of
namespace migrations and native authority format.

Run the shared SQLite/JSON proof against genuine WHAB 2.80.0 source from local
Git history, using fictional saved containers only:

```sh
.venv/bin/python plugins/storage/sqlite/scripts/check_transfer_portable_compatibility.py
```


## Reversible transaction voids

WHAB 2.82+ exposes `TransactionVoiding.supports_transaction_voiding`,
`preview_transaction_void(workspace, transaction_ids, action)` and
`apply_transaction_void(workspace, transaction_ids, action, fingerprint)`.
The action is `void` or `unvoid`. Select 1–100 distinct stable transaction IDs
from one budget/workspace; incomplete transfer pairs, missing/duplicate IDs,
invalid states and stale fingerprints reject the entire operation before mutation.

Each batch uses one observed revision, request ID, native commit and synchronous
portable checkpoint. Preview reports exact `changes` and `balanceChanges`, including
unchanged imported snapshots. Manual/demo entries reverse their existing signed
cash or liability balance effect on void and restore it on unvoid; no amount,
transaction, date, account, category, memo or source evidence is invented.

Voided transactions retain identity, attachments and financial/source fields with
`voided: true`, `deleted: true` and `reviewed: false`. Both explicitly selected
reciprocal transfer legs retain their archived links. Unvoid restores both together
and leaves them unreviewed. An explicit `voided: false` restoration marker prevents
an older pending tombstone from re-voiding the posted identity on later sync. Provider refresh cannot silently resurrect a void:
same-ID changes preserve the archived record, posted replacements inherit the
explicit exclusion, and the original pending tombstone remains. `providerDeleted`
records an actual source removal, preventing unvoid until a later source update
restores that identity. Voiding itself never starts bank synchronization.

Exact retries return the original durable receipt after restart without another
history entry, revision or save. Conflicting request reuse and stale state fail.
Never retry an uncertain mutation with a new request ID. Permanent exact before/after
history supports guarded undo/redo; restoration cannot bypass provider-removal rules.

Native format 6 and portable payload version 3 fence older readers while void intent
exists in current records or retained history, including after unvoid/undo. Existing
version-1/2 portable files remain readable. Plugin namespace state version stays 1:
the internal payload header declares the new tombstone capability and fails before
an older reader can mutate the destination. JSON writes a fully validated detached candidate and atomically replaces its native file.

```sh
whab "Fictional budget" trnx void TX1 TX2 --dry-run --agent Codex
whab "Fictional budget" trnx void TX1 TX2 --agent Codex
whab "Fictional budget" trnx unvoid TX1 TX2 --dry-run --agent Codex
whab "Fictional budget" trnx unvoid TX1 TX2 --agent Codex
```

## Transaction history

Read-only history search indexes the loaded journal on first use and discards
the projection when workspace state changes. Optional event metadata is written
with the same atomic file replacement as the edit. Empty and older histories
require no conversion.
