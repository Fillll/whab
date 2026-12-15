# Changelog

## 1.9.0 — 2026-12-15

PR: [#264](https://github.com/Fillll/whab/pull/264)

- Include the latest six monthly posted totals in the aggregate preview using historical labels and the selected month and currency.

## 1.8.0 — 2026-12-14

PR: [#258](https://github.com/Fillll/whab/pull/258)

- Share the aggregate subscription report with the household view through a read-only adapter. Reuse saved labels, billing frequencies and filters.

## 1.7.0 — 2026-12-13

PR: [#249](https://github.com/Fillll/whab/pull/249)

- Record subscription and billing interval decisions with the actor, operation and available agent context.

## 1.6.0 — 2026-12-13

PR: [#248](https://github.com/Fillll/whab/pull/248)

- Expose existing classifications as the Subscription tag. Record manual payment-level corrections and their actors without requiring AI. Filter subscription charges by tag.

## 1.5.1 — 2026-12-12

PR: [#245](https://github.com/Fillll/whab/pull/245)

- Load subscription costs and manual labels from public ledger rows even when portable export is unavailable. Skip the transaction scan for Insights when no labels are saved.

## 1.5.0 — 2026-12-12

PR: [#244](https://github.com/Fillll/whab/pull/244)

- Read active subscription estimates, posted charges, 12 monthly totals and category and payee breakdowns through a filtered, read-only Insights action. Labels and billing rules are shared with the management screen.

## 1.4.0 — 2026-11-14

PR: [#204](https://github.com/Fillll/whab/pull/204)

- Exclude explicitly classified Opening Balance entries from subscription labels, matching-payment reuse and cost reports while preserving saved labels and ledger records. Require WHAB 2.79+.

## 1.3.2 — 2026-11-09

PR: [#177](https://github.com/Fillll/whab/pull/177)

- Require Python 3.15.x only in package metadata and current guidance; retain the existing public behavior and data contracts.

## 1.3.1 — 2026-11-01

PR: [#142](https://github.com/Fillll/whab/pull/142)

- Package required public operation schemas, examples, access/effect/scope/error/retry documentation for offline CLI discovery.

## 1.3.0 — 2026-11-01

PR: [#141](https://github.com/Fillll/whab/pull/141)

- Remove required AI dependencies; expose manual labels/reports and deterministic reuse for future matching payments.

## 1.2.0 — 2026-11-01

PR: [#138](https://github.com/Fillll/whab/pull/138)

- Report total and rolling-12-month classified charges per plan, the reference/window dates and direct annual equivalents. Calculate annual estimates from actual charges to avoid monthly rounding drift; preserve account/currency isolation and historical-view cutoffs.

## 1.1.0 — 2026-10-31

PR: [#137](https://github.com/Fillll/whab/pull/137)

- Run explicit classification scans in the background with saved progress, an idempotent Start and an explicit Stop after the current batch. Resume unchecked payments after a stop or interruption while retaining completed labels and cached decisions.
- Keep progress responsive during provider calls, skip materially changed payments and prevent late results from writing to a retired budget. Reopened unfinished jobs require an explicit resume.

## 1.0.0 — 2026-10-31

PR: [#135](https://github.com/Fillll/whab/pull/135)

- Add independent AI subscription labels, positive/negative repeated-payment caching, persistent corrections and per-currency monthly estimates, actual charge history and cost breakdowns.
