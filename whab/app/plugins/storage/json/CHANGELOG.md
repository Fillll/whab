# Changelog

## 1.25.0 — 2026-12-13

PR: [#249](https://github.com/Fillll/whab/pull/249)

- Index transaction and session history on demand. Save provenance with financial edits, bank replacements and receipt changes.

## 1.24.0 — 2026-11-18

PR: [#218](https://github.com/Fillll/whab/pull/218)

- Advertise guarded manual account creation with unknown balances and optional atomic unique-name validation. Preserve permanent account IDs, durable request receipts and recorded historical activity without inventing a verified balance.
- Return signed recorded activity for unknown manual registers from transaction history, without persisting derived values or changing exports and audit history.

## 1.23.0 — 2026-11-15

PR: [#211](https://github.com/Fillll/whab/pull/211)

- Preserve versioned logical integrity across native local imports and copies from SQLite, retaining legacy evidence and exact durable receipts. Use native format 7 for version-2 evidence, retain legacy transfer and void fences and reject mismatched receipt and copy integrity versions.

## 1.22.0 — 2026-11-15

PR: [#215](https://github.com/Fillll/whab/pull/215)

- Add atomic reversible void/unvoid for 1–100 explicit transaction IDs, exact before/after and balance previews, one native commit, permanent audit history and restart-safe exact retries.
- Preserve imported account balance snapshots, source evidence, attachments and reciprocal archived pairs; reverse and restore the existing balance effect of manual/demo entries. Explicit unvoid leaves records unreviewed.
- Retain explicit tombstones across provider refresh and pending-to-posted replacement; distinguish provider removals and refuse unsafe restoration.
- Fence older readers with native format 6 and portable payload version 3 while void intent remains in current state or audit history. Continue reading prior portable formats.


## 1.21.0 — 2026-11-15

PR: [#210](https://github.com/Fillll/whab/pull/210)

- Commit 1–100 explicit disjoint transfer pairs with optional review as one native operation, exact preview/fingerprint, before/after audit and restart-safe retry receipt. Reject every invalid batch before mutation; support historical closed accounts and differing current budget scopes without changing accounts or financial fields.
- Enforce graph-proven two-leg transfer review in native annotation paths and public register projections, including peers outside page filters. Add complete paginated zero-hint/orphan/link audits and guarded explicit legacy repairs.
- Keep native format 5 sticky while transfer pairs remain in current state or permanent history, including restored/local-transfer records; older native readers refuse unsupported semantics.
- Fence sanitized paired-budget payloads with portable version 2, including history-only pairs after undo. Older installations refuse restoration; current readers preserve support for unchanged version-1 payloads.
- Permit explicit confirmation and review of two existing posted zero-valued records under the same reciprocal-pair rules. Suggestions omit zeros, and pairing never invents a transaction, direction or amount.

## 1.20.0 — 2026-11-14

PR: [#204](https://github.com/Fillll/whab/pull/204)

- Persist explicit Opening Balance classifications through native atomic writes, exact retries, reversible audit, restart and saved-file restoration. Preserve zero-valued imported annotations and balances under shared financial rules; advertise the guarded optional capability.

- Fence older JSON readers with sticky native format 4, including cases where Opening Balance exists only in retained audit history.

## 1.19.0 — 2026-11-14

PR: [#202](https://github.com/Fillll/whab/pull/202)

- Persist core-validated financial edits and manual creations in one native commit with exact preview, optional per-account balance-preserving splits, permanent reversible history and durable retry receipts. Preserve imported correction evidence and unrelated fields; restore the complete change through portable files and restart recovery.

## 1.18.0 — 2026-11-13

PR: [#199](https://github.com/Fillll/whab/pull/199)

- Support classified review and explicit unpaired Transfer categories through core validation, atomic native commits, portable history and exact retries; preserve legacy flags on reads.

## 1.17.0 — 2026-11-13

PR: [#198](https://github.com/Fillll/whab/pull/198)

- Persist explicit Income category kind with native guarded classification/preview, exact replay, reversible audit history and portable restore; preserve absent Expense fields and old financial totals.

## 1.16.0 — 2026-11-13

PR: [#193](https://github.com/Fillll/whab/pull/193)

- Implement public TransferMatching with native atomic reciprocal links, reversible audit, durable receipts and exact portable restoration.

## 1.15.0 — 2026-11-11

PR: [#188](https://github.com/Fillll/whab/pull/188)

- Implement optional AtomicBulkEdits: validate every detached transaction annotation or account classification before publishing one candidate with reversible history and a durable receipt. Preview is read-only; one invalid item rejects all. Preserve exact raw fields, scope, identity and recovery/authority fences without a schema migration.

## 1.14.0 — 2026-11-11

PR: [#187](https://github.com/Fillll/whab/pull/187)

- Implement optional CategoryRenaming through shared core validation in the detached native commit. Preserve identity, parents, financial/reference fields and previous history; commit rename and its reversible audit/receipt atomically. Existing note-only edits retain exact memo and merchant text; no data-format change.

## 1.13.0 — 2026-11-09

PR: [#182](https://github.com/Fillll/whab/pull/182)

- Require core 2.69 and apply zero-only assignment deletion through the existing detached atomic candidate and shared core policy. Preserve exact rows in reversible history and refuse mixed/nonzero or transaction-referenced categories without partial changes.

## 1.12.0 — 2026-11-09

PR: [#180](https://github.com/Fillll/whab/pull/180)

- Expose the shared core category deletion safety report through a locked read-only native callback. Preserve all financial data, audit history and deletion guards.

## 1.11.0 — 2026-11-09

PR: [#179](https://github.com/Fillll/whab/pull/179)

- Implement optional CategoryDeletion through core safety rules and the existing atomic candidate/receipt/history commit. Refuse referenced children and nonempty parents, retain empty groups, and preserve saved financial/provider data and compatible undo/redo without a schema migration.

## 1.10.1 — 2026-11-09

PR: [#177](https://github.com/Fillll/whab/pull/177)

- Require Python 3.15.x only in package metadata and current guidance; retain the existing public behavior and data contracts.

## 1.10.0 — 2026-11-08

PR: [#176](https://github.com/Fillll/whab/pull/176)

- Persist optional explicit category parents and apply core-validated child moves atomically; preserve empty source groups, financial references, targets, assignments and history across copies and reopening.

## 1.9.0 — 2026-11-08

PR: [#175](https://github.com/Fillll/whab/pull/175)

- Persist archive state and bounded private account resume cursors through native reopen/copies/recovery, while portable exports retain only financial lifecycle. Preserve compatible open-default digests and expose durable lifecycle support; bank merges skip archives without blocking open peers.

## 1.8.0 — 2026-11-08

PR: [#169](https://github.com/Fillll/whab/pull/169)

- Save append-only financial history in the same atomic JSON publication as each change, including explicit actors/batches, guarded replay and preservation across reopen and exports.

## 1.7.0 — 2026-11-07

PR: [#167](https://github.com/Fillll/whab/pull/167)

- Advertise durable category-agent support and preserve explicit attribution through atomic edits, review, provider refreshes, checkpoints, native reopen and portable saves. Keep legacy unlabelled history compatible.

## 1.6.0 — 2026-11-07

PR: [#160](https://github.com/Fillll/whab/pull/160)

- Persist and validate bank account mappings and history cutoffs in native JSON state and protected transfers, with atomic setup and unchanged transaction identities and annotations.

## 1.5.1 — 2026-11-01

PR: [#142](https://github.com/Fillll/whab/pull/142)

- Package required public operation schemas, examples, access/effect/scope/error/retry documentation for offline CLI discovery.

## 1.5.0 — 2026-10-28

PR: [#130](https://github.com/Fillll/whab/pull/130)

- Persist core-validated transaction detail corrections and their optional original-field annotations through atomic commits, synchronization, portable export and reopening. Require WHAB 2.47 or newer.

## 1.4.0 — 2026-10-27

PR: [#126](https://github.com/Fillll/whab/pull/126)

- Use the public host/SDK receipt validator for JPEG, PNG and PDF attachments, retaining legacy WebP compatibility and byte-for-byte receipt persistence across native reopening. Require WHAB 2.45 or newer.

## 1.3.1 — 2026-10-25

PR: [#113](https://github.com/Fillll/whab/pull/113)

- Ship a packaged JSON manifest declaring the primary category and named plugin dependencies.

## Unreleased

## 1.3.0 — 2026-10-23

PR: [#102](https://github.com/Fillll/whab/pull/102)

- Declare compatible local storage workers on genuine WHAB 2.37+. Support complete read-only readiness without taking the live writer lease or creating replacement native data.
- Preserve the stable native writer lease through drained compatible code handover, bounded cleanup and explicit uncertain-outcome recovery; retain native state, receipts and ownership with complete owning statement/branch coverage.

## 1.2.0 — 2026-10-23

PR: [#87](https://github.com/Fillll/whab/pull/87)

- Add native schema 3 with atomic replica watermarks and promotion identity. Upgrade schemas 1/2 explicitly while retaining exact private recovery images; reject stale jobs and ordinary copy writes.
- Preserve complete financial, encrypted provider and receipt state through promotion and restart, requiring WHAB 2.30+. Verify interrupted commits, both copy directions and public conformance at 100% statement and branch coverage.

## 1.1.0 — 2026-10-23

PR: [#84](https://github.com/Fillll/whab/pull/84)

- Add native schema 2 with durable local authority roles, typed-operation receipts and exact same-device financial/protected transfer. Preserve an fsynced schema-1 recovery image before explicit native adoption and fence uncertain writes.
- Preserve encrypted checkpoints, account metadata, receipts and import identities in both workspaces; declare exact portable payload ownership and require WHAB 2.27+.

## 1.0.0 — 2026-10-23

PR: [#79](https://github.com/Fillll/whab/pull/79)

- Add independently packaged durable JSON storage with strict native/payload schemas, one backend data file, embedded receipts and encrypted provider checkpoints while runtime keys remain outside it.
- Serialize detached candidate commits through a stable POSIX writer lock, flushed atomic replacement, external-change fencing and durable operation/generation evidence. Preserve unknown optional host-owned state and sanitize portable exports.
- Validate public storage contracts, synthetic encrypted synchronization, corruption/disk faults, competing writers, process interruption and installed native-HTTPS save/export/restore/reopen with SQLite imports prohibited. Document measured full-file costs and data bounds.
