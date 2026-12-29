# SQLite budget storage plugin changelog

## 1.37.0 — 2026-12-28

PR: [#282](https://github.com/Fillll/whab/pull/282)

- Write bounded format 5 snapshots for large audited budgets and tight archives, retaining all history, receipts and journal checks. Ordinary snapshots keep format 4. Keep an independent backup and use a compatible reader for format 5.

## 1.36.0 — 2026-12-22

PR: [#279](https://github.com/Fillll/whab/pull/279)

- Count, filter and order register entries before loading the requested page. Read distinct Payee choices directly and reuse counts only while the selection and database are unchanged.

## 1.35.2 — 2026-12-14

PR: [#253](https://github.com/Fillll/whab/pull/253)

- Check legacy ledger filenames without creating SQLite sidecars during offline export, restore or verification. Detect changes during inspection and keep committed WAL data visible to live readers.

## 1.35.1 — 2026-12-13

PR: [#250](https://github.com/Fillll/whab/pull/250)

- Open saved budgets and recovery copies from before 1.34 without requiring the tag-count index. Accept its exact definition in existing images and rebuild missing indexes locally when opening the ledger.

## 1.35.0 — 2026-12-13

PR: [#249](https://github.com/Fillll/whab/pull/249)

- Look up transaction and session history using an on-demand index. Verify canonical journal baselines without decoding every untouched payment during inspection.

## 1.34.0 — 2026-12-13

PR: [#248](https://github.com/Fillll/whab/pull/248)

- Filter the register by tag before counting and paging. Add a covering index and a narrow read for subscription matching without changing existing transactions.

## 1.33.0 — 2026-12-12

PR: [#241](https://github.com/Fillll/whab/pull/241)

- Reuse the last compact planner view while the database and month context are unchanged. Recalculate after local edits, changes from other connections or a change of period, currency or workspace.

## 1.32.0 — 2026-11-18

PR: [#218](https://github.com/Fillll/whab/pull/218)

- Advertise guarded manual account creation with unknown balances and optional atomic unique-name validation. Preserve permanent account IDs, durable request receipts and recorded historical activity without inventing a verified balance.
- Return signed recorded activity for unknown manual registers using one grouped account read, without persisting derived values or changing exports and audit history.

## 1.31.0 — 2026-11-15

PR: [#211](https://github.com/Fillll/whab/pull/211)

- Update changed record hashes and their tree paths for bounded native edits, with cache invalidation after external writes, triggers and rollback. Preserve old metadata on open and fence earlier writers after the first format-7 financial commit.
- Keep single-account scope edits and bulk classifications on indexed metadata reads while preserving confirmed-transfer guards, including implicit scope changes.
- Reuse fully validated portable records during atomic cold restoration, and recognize populated local caches without loading their full transaction history. Every incoming file still receives independent validation before reuse.
- Carry the locally constructed append and copied SHA state through commit promotion, avoiding repeated full-image prefix scans while retaining independent host verification and rollback behavior.
- Store a sanitized SQLite snapshot plus bounded checksummed audit additions in portable format 4. Omit unused native history padding from immutable portable bases, compact without dropping history or receipts, and validate independent restores. Guarded ledger commands require complete primary-file saves before success is acknowledged. Earlier raw SQLite payloads remain readable; new payloads require SQLite 1.31 or newer.

## 1.30.0 — 2026-11-15

PR: [#215](https://github.com/Fillll/whab/pull/215)

- Add atomic reversible void/unvoid for 1–100 explicit transaction IDs, exact before/after and balance previews, one native commit, permanent audit history and restart-safe exact retries.
- Preserve imported account balance snapshots, source evidence, attachments and reciprocal archived pairs; reverse and restore the existing balance effect of manual/demo entries. Explicit unvoid leaves records unreviewed.
- Retain explicit tombstones across provider refresh and pending-to-posted replacement; distinguish provider removals and refuse unsafe restoration.
- Fence older readers with native format 6 and portable payload version 3 while void intent remains in current state or audit history. Continue reading prior portable formats.


## 1.29.0 — 2026-11-15

PR: [#210](https://github.com/Fillll/whab/pull/210)

- Commit 1–100 explicit disjoint transfer pairs with optional review as one native operation, exact preview/fingerprint, before/after audit and restart-safe retry receipt. Reject every invalid batch before mutation; support historical closed accounts and differing current budget scopes without changing accounts or financial fields.
- Enforce graph-proven two-leg transfer review in native annotation paths and public register projections, including peers outside page filters. Add complete paginated zero-hint/orphan/link audits and guarded explicit legacy repairs.
- Index incoming transfer references so bounded previews, annotation checks and register pages do not scan unrelated history; keep this runtime index out of portable budget images.
- Keep native format 5 sticky while transfer pairs remain in current state or permanent history, including restored/local-transfer records; older native readers refuse unsupported semantics.
- Fence sanitized paired-budget payloads with portable version 2, including the first incremental save and history-only pairs. Older installations refuse restoration; current readers preserve support for unchanged version-1 payloads.
- Permit explicit confirmation and review of two existing posted zero-valued records under the same reciprocal-pair rules. Suggestions omit zeros, and pairing never invents a transaction, direction or amount.

## 1.28.0 — 2026-11-14

PR: [#204](https://github.com/Fillll/whab/pull/204)

- Persist explicit Opening Balance classifications through native atomic writes, exact retries, reversible audit, restart and saved-file restoration. Preserve zero-valued imported annotations and balances under shared financial rules; advertise the guarded optional capability.
- Fence older SQLite readers with sticky native format 4, including restored audit history and complete local transfers.

## 1.27.0 — 2026-11-14

PR: [#202](https://github.com/Fillll/whab/pull/202)

- Persist core-validated financial edits and manual creations in one native commit with exact preview, optional per-account balance-preserving splits, permanent reversible history and durable retry receipts. Preserve imported correction evidence and unrelated fields; restore the complete change through portable files and restart recovery.

## 1.26.0 — 2026-11-13

PR: [#199](https://github.com/Fillll/whab/pull/199)

- Enforce classified review in bounded native writes with pending/pair/type context; preserve Transfer in projections, matching, imports, native receipts, history and durable saves without automatic legacy cleanup.

## 1.25.0 — 2026-11-13

PR: [#198](https://github.com/Fillll/whab/pull/198)

- Persist explicit Income kind through all native/portable projections, provide guarded audited classification/preview, and fence older native readers without rewriting legacy financial data.

## 1.24.0 — 2026-11-13

PR: [#193](https://github.com/Fillll/whab/pull/193)

- Implement public TransferMatching with native atomic reciprocal links, reversible audit, durable receipts, coherent projections and compatible portable images. Invalidate both links after conflicting provider corrections.

## 1.23.0 — 2026-11-11

PRs: [#184](https://github.com/Fillll/whab/pull/184), [#188](https://github.com/Fillll/whab/pull/188)

- Integrate bounded native edits, canonical evidence reuse and verified incremental portable saves from PR #184. [#184](https://github.com/Fillll/whab/pull/184)

- Implement AtomicBulkEdits with bounded selected-row native updates, whole-batch core validation, one audited generation/receipt and synchronous checkpoint. Extend verified evidence/image preparation to bulk changes, retaining canonical explicit-parent ordering; preserve durable crash/restart recovery and reversals. [#188](https://github.com/Fillll/whab/pull/188)

## 1.22.0 — 2026-11-11

PR: [#187](https://github.com/Fillll/whab/pull/187)

- Implement optional CategoryRenaming through the shared duplicate-sibling rule inside the existing native audited transaction. Preserve category identity, parent, currency, target, assignments, references and all previous history; keep native durable receipts and note-only annotation preservation without a schema migration.

## 1.21.1 — 2026-11-09

PR: [#183](https://github.com/Fillll/whab/pull/183)

- Read connection summaries and individual Items directly under a native read snapshot instead of reconstructing complete financial history. Preserve output shapes, disconnected filtering, protected settings/cursors, read-only compatibility and all saved financial/audit state without a schema change or bank sync.

## 1.21.0 — 2026-11-09

PR: [#182](https://github.com/Fillll/whab/pull/182)

- Remove the exact child and its zero-only assignment rows inside one native guarded transaction after core validation. Commit exact reversible audit history and receipts atomically; preserve nonzero/unrelated data and rollback all removals on failure.

## 1.20.0 — 2026-11-09

PR: [#180](https://github.com/Fillll/whab/pull/180)

- Expose shared core category deletion safety counts and months through an atomic read-only native callback. Keep all transaction, assignment and audit safeguards.

## 1.19.0 — 2026-11-09

PR: [#179](https://github.com/Fillll/whab/pull/179)

- Implement optional CategoryDeletion using core reference guards and an exact workspace/ID deletion inside the native transaction. Preserve financial references, empty parents, protected state and audit history; commit history and receipts atomically and support guarded undo/redo without a schema migration.

## 1.18.1 — 2026-11-09

PR: [#177](https://github.com/Fillll/whab/pull/177)

- Require Python 3.15.x only in package metadata and current guidance; retain the existing public behavior and data contracts.

## 1.18.0 — 2026-11-08

PR: [#176](https://github.com/Fillll/whab/pull/176)

- Persist real empty category parents in additive metadata and apply core-validated child moves atomically, preserving references, assignments, targets and history through native/portable copies and reopening.

## 1.17.0 — 2026-11-08

PR: [#175](https://github.com/Fillll/whab/pull/175)

- Persist account archive state and private per-account bank resume checkpoints through native reopen, history, copies/recovery and compatible portable images. Preserve existing history digests with canonical open defaults, skip archived bank changes and advertise optional durable lifecycle support.

## 1.16.0 — 2026-11-08

PR: [#169](https://github.com/Fillll/whab/pull/169)

- Save permanent financial history in the same SQLite transaction as ledger changes; preserve history through reopen, guarded reversals and portable/protected transfer.

## 1.15.0 — 2026-11-07

PR: [#167](https://github.com/Fillll/whab/pull/167)

- Persist optional category-agent labels atomically in an additive nullable column. Preserve attribution across optimized reads, provider refresh, review, reopen and portable exports; retain legacy file compatibility without inferring historical authors.

## 1.14.1 — 2026-11-07

PR: [#161](https://github.com/Fillll/whab/pull/161)

- Accept exact portable schemas predating native bank sync settings and omit that native-only column from new credential-free exports. Preserve existing live data and validation of historical table/index combinations.

## 1.14.0 — 2026-11-07

PR: [#160](https://github.com/Fillll/whab/pull/160)

- Persist bank account mappings and history cutoffs with atomic native commands and an additive schema migration. Retain annotations and transaction identities when joining an auto-created account to an existing destination.

## 1.13.1 — 2026-11-01

PR: [#142](https://github.com/Fillll/whab/pull/142)

- Package required public operation schemas, examples, access/effect/scope/error/retry documentation for offline CLI discovery.

## 1.13.0 — 2026-10-28

PR: [#130](https://github.com/Fillll/whab/pull/130)

- Persist core-validated transaction detail corrections atomically. Add original-field annotations through a nullable column, preserve overrides during synchronization and portable roundtrips, and retain exact older SQLite image schemas. Require WHAB 2.47 or newer.

## 1.12.1 — 2026-10-25

PR: [#113](https://github.com/Fillll/whab/pull/113)

- Ship a packaged JSON manifest declaring the primary category and named plugin dependencies.

## 1.12.0 — 2026-10-23

PR: [#102](https://github.com/Fillll/whab/pull/102)

- Declare the compatible local storage-worker contract on genuine WHAB 2.37+. Validate complete existing native state read-only before writable construction and preserve the selected native identity through compatible code replacement.
- Fence all financial/authority paths in read-only candidates and retain owned writer/cleanup evidence through worker faults, explicit recovery and stopped-host repair, with complete owning statement/branch coverage.

## 1.11.0 — 2026-10-23

PR: [#87](https://github.com/Fillll/whab/pull/87)

- Atomically persist fenced replica data, complete encrypted provider/receipt state and source/namespace watermarks. Reject stale jobs and ordinary copy writes; bind explicit promotion before fresh-epoch activation.
- Preserve existing ledgers through additive replica metadata and require WHAB 2.30+. Verify transactional failures, process termination, promotion/reopen and public conformance at 100% statement and branch coverage.

## 1.10.0 — 2026-10-23

PR: [#84](https://github.com/Fillll/whab/pull/84)

- Persist local instance/epoch/generation authority, durable typed-operation receipts and role fencing atomically with financial changes. Adopt authority metadata transactionally and retain existing ledger semantics.
- Transfer both workspaces, receipt history/import identities and protected encrypted provider checkpoints through the public same-device contract. Declare exact portable payload ownership, omit runtime authority from sanitized exports and require WHAB 2.27+.

## 1.9.0 — 2026-10-18

PR: [#65](https://github.com/Fillll/whab/pull/65)

- Return receipt markers for one to 100 selected transactions using existing keys, without loading images or full transaction history. Match the full index's active-row and workspace semantics with no schema or format migration.

## 1.8.0 — 2026-10-18

PR: [#63](https://github.com/Fillll/whab/pull/63)

- Provide optional atomic review batches: validate every selected transaction with core rules, update only review flags, and commit the batch as one tracked mutation. Preserve all other ledger fields, receipts and rollback on any invalid target or write failure; no index or format migration is required.

## 1.7.0 — 2026-10-18

PR: [#62](https://github.com/Fillll/whab/pull/62)

- Provide an indexed, workspace-scoped active transaction lookup for receipt access. Exclude deleted rows while allowing pending transactions, preserve workspace errors, and retain the receipt operations' own transaction checks against concurrent deletion. No new index, storage migration or receipt format is required.

## 1.6.3 — 2026-10-18

PR: [#61](https://github.com/Fillll/whab/pull/61)

- Count unselected-account registers by selecting the currency's account IDs once, avoiding a repeated account lookup for each transaction. Keep explicit account selections on their existing query path, with unchanged snapshots, filters, counts and selected rows.

## 1.6.2 — 2026-10-18

PR: [#60](https://github.com/Fillll/whab/pull/60)

- Read complete financial/reference history for core budget calculations while loading full display text and review metadata only for the viewed months. Preserve coherent snapshots, exact results/errors, historical validation, and complete private-state/export/mutation APIs.

## 1.6.1 — 2026-10-18

PR: [#59](https://github.com/Fillll/whab/pull/59)

- Read portable export records directly from allowlisted SQL columns without constructing a second full domain ledger. Validate every record and preserve coherent transaction, metadata and receipt snapshots.
- Omit the three optional runtime indexes from fresh sanitized portable images, reducing rebuild, compression and saved-file size. Keep runtime indexes and exact portable-schema validation.
- Share the core's request-local history indexes across consecutive month projections; require WHAB 2.14.1 or newer.

## 1.6.0 — 2026-10-18

PR: [#58](https://github.com/Fillll/whab/pull/58)

- Count and page transaction selections in one snapshot, with literal Unicode search, stable ordering and additive indexes; materialize only the requested page.
- Read account totals/review counts and account history metadata without loading or exporting the ledger. Read consecutive budget months from one ledger snapshot.
- Save transaction category, memo and review edits through the existing core command in one targeted SQL update, preserving receipts, provider fields, account balances and rollback behavior.
- Avoid validating an already validated export twice while constructing its sanitized fresh database; preserve older portable schemas without the new optional indexes.

## 1.5.0 — 2026-10-18

PR: [#55](https://github.com/Fillll/whab/pull/55)

- Filter register transactions by multiple accounts and inclusive date bounds in SQL within one coherent snapshot. Preserve the existing month/account projection and portable database contracts.

## 1.4.0 — 2026-10-18

PR: [#52](https://github.com/Fillll/whab/pull/52)

- Read register metadata and selected account/month/currency transactions in one coherent snapshot, without loading envelope history or private provider state. Keep existing workspace, public-row and portable-image contracts unchanged.

## 1.3.0 — 2026-10-18

PR: [#51](https://github.com/Fillll/whab/pull/51)

- Persist bounded receipt images in an additive table, retain them in sanitized portable images and move them with matched pending transactions. Roll back uploads that would exceed the portable-image size bound.
- Preserve account names, public bank websites and explicit memo edits through synchronization and portable roundtrips. Keep all historical amounts bound to their original currency.

## 1.2.0 — 2026-10-17

PR: [#41](https://github.com/Fillll/whab/pull/41)

- Persist currency-scoped next-month funding and monthly rollover choices atomically in additive tables, and retain them through reopening, neutral snapshots and sanitized SQLite portable exports. Preserve older database and portable-image schemas.
- Supply the current month to core historical projections and funding validation. Reject replacement imports when a workspace already contains saved funding or rollover settings, and require WHAB 2.7 for core validation.

## 1.1.1 — 2026-10-16

PR: [#40](https://github.com/Fillll/whab/pull/40)

- Rename the independent distribution and Python package to `whab_plugin_sqlite` under the shared `whab_plugin_<name>` convention. Preserve the plugin ID and its existing saved data and settings.

## 1.1.0 — 2026-10-16

PR: [#31](https://github.com/Fillll/whab/pull/31)

- Persist core on-budget/off-budget scope and account subtypes, including retirement, investments, property, loans and restricted deposits.
- Upgrade existing ledgers additively, commit each migration with its backfill atomically and preserve saved account classifications through provider refreshes.
- Include classifications in portable exports and continue reading earlier SQLite budget images with inferred scope defaults.

## 1.0.0 — 2026-10-15

PR: [#30](https://github.com/Fillll/whab/pull/30)

- Introduce independent packaging and version ownership for the existing `sqlite` plugin, compatible with WHAB 2.x. Earlier changes shipped inside the application distribution and were not independent plugin releases.
- Preserve its plugin ID, Python package, entry point and existing behavior.
