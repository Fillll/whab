# Web interface plugin

[Private household HTTPS](../../../../docs/household-https.md) is opt-in with `python -m whab --serve --household-config FILE` and explicit home and environment. Each budget requires a matching verified passkey, including startup and Demo. Restrict network access first. Local administration stays on loopback.

At **/access**, use [Request a setup code](../../../../docs/household-https.md#request-setup-in-your-browser)
for setup in one browser. Copy only your own shareable reference. Check the
approved person, budget and role before creating and verifying a new passkey.
Approval alone grants no session. Existing private codes still work under
**Set up with a code**.

This version of `whab_plugin_web` requires WHAB 2.120 or newer for register column filters and Tags sorting. Bounded register and account metadata reads require WHAB 2.14 or newer. Its version and dependency compatibility range are defined in [pyproject.toml](pyproject.toml); its dated history belongs in [CHANGELOG.md](CHANGELOG.md). Material changes confined to this plugin update its version and changelog, without an app version or app changelog change.

`src/whab_plugin_web/` owns the bundled visual descriptor, view models, icons, Jinja templates and browser assets. Keep rendering and presentation tests alongside them in this folder. The host owns HTTPS routes and access guards through the public UI contract. Every request requires TLS; ordinary visual/private routes remain loopback-only, with only bearer-authorized remote protocol and verified bank-webhook routes exempt from local Host/origin checks.

Templates and static files must ship in the wheel. Use demo data for browser checks and preserve escaping and visual fallbacks.

The Budget page requests one to five visible months (three by default). Switch
between Budget, Transactions, Insights and Accounts from the sidebar. Each page
uses a fresh view of the active budget. Returning to Budget after saving a
transaction shows the updated spending and review count.

## Live interface handover

WHAB 2.36 and Web 1.27 support the explicit visual lifecycle. The host captures a complete template/asset generation and serves its resources at `/budgets/{id}/ui/{generation}/static/`. Import maps use the same generation. Page and transaction fragments refuse a different generation, and budget autosaves retain the editor if a later totals fragment belongs to different code.

The browser registers opaque generation/edit flags with `/api/ui/views`; draft values stay local. Before handover it temporarily pauses shell input, flushes acknowledged edits, checks open dialogs/provider/import barriers and acknowledges readiness. Dirty or failed views defer the change while financial saving remains admitted. A clean committed view refreshes; an offline view keeps its old assets and drafts until it can safely refresh. Closed views expire from participation after 60 seconds. This coordination is not a browser security sandbox.

The host's local `/api/ui/status`, `/preview`, `/commit` and `/recover` controls prepare, review, schedule and reconcile the selection. A scheduled operation remains pending until its status confirms completion. Approved compatible code uses immutable worker environments; templates/helpers render inside the child from bounded public projections. Financial rules, HTTPS and access guards remain host-owned. Legacy visual descriptors with browser protocol zero retain restart-required behavior. The private device-local visual decision overrides initial `WHAB_UI` on reopen and preserves disabled interfaces and exact retained worker references; see [visual worker lifecycle](../../../../docs/plugin-workers.md#visual-interface-workers).

The installed-plugin list shows CLI as **Installed · management tool**, with no
budget selection checkbox or activation guidance. Primary storage remains required
and cannot be unchecked. Web is an optional visual interface: its row links to
Settings, where **Visual interface → Headless** previews and applies disabling it
through the existing browser coordination flow. Visual interfaces do not appear
in the bank/report optional-selection form. CLI remains available when Web is off.

## Properties

Enable [Properties](../../extension/property/README.md) for a personal budget
on WHAB 2.117 or newer. **Accounts → Properties** shows the portfolio by
currency. Open a home for its facts, valuation history and occupancy timeline.
Review each change before confirming it. The browser keeps each form tied to
the property, account and budget revision that opened it. After a stale edit,
reopen the home and verify its current balance before trying again.

With WHAB 2.118 and Properties 1.1, open **Payments & projects** on a home
for posted transaction search, allocation review, mortgage and escrow tracking,
project history and supporting PDFs. Viewers can read and download within
their budget. Changes require budget editing permission. Amount privacy applies
to amounts in candidate rows, details, history and confirmation screens.

With WHAB 2.119 and Properties 1.2, choose **Annual portfolio** or open a
home's **Annual report**. Review linked records, save a yearly worksheet,
model a sale without posting and export accountant JSON. Household viewers
can read reports and calculate scenarios. Changing assumptions or downloading
the accountant packet requires editing permission. See the [annual guide](../../extension/property/README.md#annual-reports-and-sale-scenarios)
for scope and calculation limits.

## Cash flow

Enable [Cash flow](../../insight/cash-flow/README.md) in the selected budget
to see the current month’s Sankey in Insights. Open it for the same diagram
with an exact, readable breakdown by payer, group and category. The receipt
side includes any net refunds and shortfall. The spending side identifies any
excluded spending, income reversals and surplus. Compact layouts put names
and amounts in the lists below the chart. Hide amounts conceals the diagram
and lists and masks the summary.

Start with on-budget accounts. Select dates, whole account sections, individual
accounts, groups or categories and choose **Apply**. A partial group shows
a dash. **All insights** keeps the report selections when you reopen the tile.
The miniature always uses this month. Web 1.94+ uses the host's version 6
report contract. The same budget selection controls the household view.

## Transaction calendar

When the [Transaction calendar report](../../insight/transaction-calendar/README.md) is enabled, Insights displays four mini calendars. Open a month and select a day to see its spending categories, payees, accounts and amounts. The day link opens the date-filtered register.

## Settings navigation

Settings opens Plugins in one centered preferences window with one backdrop and Close control. A persistent navigation column provides Budgets, Appearance, Plugins, Budget history and About; compact screens use a wrapping navigation row. WHAB keeps its existing logo, warm surfaces and red/yellow accents, with quiet dividers and aligned rows. Section changes happen in place. Nested plugin pages and the marketplace retain Back, restoring the preceding section, its content scroll position and the opening control’s keyboard focus. Choosing a navigation section resets its nested path without discarding mounted drafts. Close, Escape and clicking the backdrop dismiss the whole window; reopening starts at Plugins. Direct `#budgets`, `#plugins`, `#appearance` and `#history` links open their section.

The private owner’s **Budgets** section opens with a list scoped to the current installation, including an existing original budget, saved budgets and the fictional Demo. The current budget comes first. A password applies to the selected budget and clears on switching rows or leaving. Opening a budget keeps the page and month and loads its default currency. Household sign-in and private code setup work before opening any budget. Each key and browser session unlocks one budget. At **Settings → Access**, switch by signing out and using a different key, or manage sessions for this key. Only an owner key can save the unlocked real budget's plugin choices. Demo is always view only. Local **People** and the private terminal issue one-budget codes and replace or revoke individual keys. Upgrade requires re-enrollment. See [private access](../../../../docs/household-https.md#private-access-with-passkeys).

**Plugins** shows the selected budget, installed descriptions, category and text filters, running status and saved or unsaved changes. Keyboard-accessible switches edit a draft. Missing dependencies block saving with guidance, and a restart-only change offers **Save selection for restart**. Use **Review changes** to inspect a live selection before applying it. Demo has no plugin write controls. Required storage, management tools and visual interfaces keep their separate protections.

Sections stay mounted so Back preserves the parent’s selections and drafts. Entering or leaving a section starts or stops its existing plugin status/training lifecycle; hidden sections must not block navigation or keep training sessions alive. Opening plugin settings from an account temporarily closes the account dialog and restores it when Settings closes, preserving the account draft. A visual-interface handover closes Settings without restoring another modal so the browser can acknowledge readiness. Existing busy budget operations still block dismissal and section changes. Follow the project’s [clarity and simplicity rules](../../../CONTRIBUTING.md#clarity-and-simplicity).

## Accounts navigation and address

Accounts uses **`/budgets/BUDGET/accounts`**. The page shows all account currencies
and is not scoped to a month. Existing month/currency-suffixed bookmarks still
open, then adopt the short canonical address. The saved budget currency and
current month remain available as context for links to date-scoped views.

Start account additions here. **Add manual account** opens manual entry, and
**Connect bank** opens the active provider's existing connection flow. If more
than one provider is available, each button names its provider. The sidebar
heading offers account ordering.

Closed accounts are read-only archives and cannot be shown in the sidebar. Their
disabled controls do not count as unfinished saves or block leaving Accounts.
Actual in-flight writes and unsaved account edits keep the existing save guards;
Cancel restores the committed account status along with the other fields.

## Displayed amounts and exact editing

Web 1.63 displays money in whole currency units across account balances, budget
figures, transaction rows, Insights, subscription reports and transfer proposals.
Display numbers use commas for thousands, so `68000.00` appears as `68,000`.
It rounds to the nearest whole unit, with exact halves away from zero: `$12.49`
shows `$12`, `$12.50` shows `$13`, and `-$12.50` shows `-$13`. A rounded zero has
no minus sign. Zero-decimal currencies keep their existing unit precision.

Click or focus an editable amount to see its exact currency precision, including
cents. Leaving an unchanged editor does not save a rounded value. New-entry and
financial settings forms remain exact editors. Sorting, totals, filters, saves,
CLI/API responses, exports and stored records retain their original precise values.
Counts, percentages, quantities, free text and opaque raw audit/plugin payloads
are not reinterpreted as money. Plaid 1.9.3 applies the same display rule to its
investment totals, activity amounts and unit prices.

## Hide amounts

The eye in the top-right toolbar switches **Hide amounts** / **Show amounts**.
When closed, every USD amount uses the same **`$X,XXX`** placeholder, regardless
of its real size, sign or decimal precision. Other currencies use their code and
the same fixed pattern (for example, `JPY X,XXX`). Monetary values are masked throughout Web:
sidebar balances, Accounts totals, transaction amounts, budget assignments and
targets, Insights, transfer proposals, subscription reports and Plaid investment
values (Plaid 1.9.3+ also masks unavailable monetary results). Unavailable balances and missing monetary values use the same currency mask as known values. Values in tooltips and accessibility labels are hidden too.
Charts, receipts and raw history previews are concealed as complete regions when
they can contain amounts. Dates, names, counts and nonfinancial controls stay usable.

This is a display preference, stored as `shown` or `hidden` under `whab.amounts`
in this browser origin. It applies across budgets and workspaces, survives reload
and navigation, and follows changes from other tabs. New browsers show amounts by
default. With browser storage blocked, the toggle works for the current page.
Saved hidden mode is applied before the page is painted; dynamically loaded rows,
reports, dialogs and saved fragments adopt it automatically.

Privacy toggles preserve amount-cell sizing and alignment, including inline transaction and budget editors. Hidden monetary editors show a **Show amounts to edit** button. Revealing restores
the exact original editor value and focus, including an unfinished draft. Idle
amount displays remain rounded until editing starts. Toggling
never substitutes a placeholder into data, dispatches a save or changes review status, bank
synchronization or audit history. Existing pending saves retain their normal guards.

This masks displayed financial fields; it is not data redaction. Values remain in
the browser and downloads, CLI/API output and saved budgets are unchanged. It does
not scrub arbitrary amounts typed into names or memos. Reveal amounts before
editing a financial value or inspecting a concealed chart, receipt or history detail.

### Financial content from plugins

No new core/SDK operation is needed: masking belongs to the Web presentation layer.
Plugin-owned HTML can opt in without importing Web internals:

- Put `data-private-amount` on an amount-only span or monetary editor; keep
  table cells and mixed labels outside that span. Put `data-private-currency="USD"`
  on the leaf or its nearest containing region to produce `$X,XXX`; another
  three-letter currency produces `CODE X,XXX`. Without known currency, the
  placeholder is `X,XXX`. Account-form currency choices update the mask too.
  An explicit nonempty marker remains a custom fixed-mask override. Never encode
  the original value's length, sign or precision in the mask. Opaque content and
  raw history values without a known currency retain generic `XX` placeholders.
- Put `data-private-amount-attributes="title aria-label"` on an outer element with
  monetary tooltip/accessibility text. The optional `data-private-amount-label`
  provides a safe fixed label. Numeric ARIA range attributes are removed while
  hidden, then restored with their latest authoritative values.
- Put `data-private-content` on an opaque chart, receipt or raw financial object.
  Web conceals the region and shows a fixed placeholder.

Web retains underlying values, removes hidden originals from the visible/accessibility
layout, and observes fragment replacement. Untyped plugin Insight values/details
are concealed conservatively; titles remain. Third-party financial HTML must use
these markers to participate. Marker-free HTML renders normally in other interfaces.

## UI acceptance criteria

The sidebar version and Settings footer keeps the same bottom inset while the account list scrolls, including at its final position. The footer's opaque background extends to the bottom edge, covering account rows beneath it. Long lists retain access to the last account. Compact navigation keeps its Settings control at the same inset too.

For a material layout or interaction redesign, prepare a reviewable preview before implementation and retain the accepted layout/filtering feedback with the change. Use desktop and compact viewports, both appearances, and fictional data. Keep financial calculations in Python and preserve these interactions:

| Area | Acceptance check |
| --- | --- |
| Shell and view state | Same-budget/currency navigation keeps the sidebar, header, theme and shared dialogs mounted. In-place saves preserve the active field, newer drafts, expanded explanations, collapsed groups and scroll. Account switches preserve sidebar scroll. |
| Navigation and pending work | Exercise Budget, Transactions, Insights and Accounts, account switches, refreshes, rapid competing requests and Back/Forward. New views begin at the top; history restores view positions. Pending/failed saves, dialogs, imports and bank operations retain their existing navigation protections. A late response must never replace a newer view or draft. Cross-budget/currency changes retain full-navigation behavior. |
| Keyboard and accessibility | Reach dialogs, inputs, disclosures and filters with the keyboard; verify focus, accessible names and save/error feedback. Account picker arrows/typeahead move, Space toggles, Enter applies and Escape cancels. Search retains selected accounts; Select all covers every available account, Select none clears the draft, and Apply requires a selection. In Safari, verify both bulk actions update the count and keep the picker open. |
| Ledger behavior | Check single/multiple account selections, inclusive/open date ranges, search and review filters, incremental loading, memo/category edits, single/bulk review, pending rows, suggestion acceptance/dismissal and receipt availability. Filters and addresses must identify the same budget, accounts, period and currency after navigation. |
| Failure and fallback | Check failed saves/retry identity, missing images, unavailable capabilities and an older compatible remote host. Keep usable text and keyboard controls; do not invent totals or silently write to another ledger. |

For rendering or navigation performance changes, compare the same fictional workload before and after from `whab/app/`:

```sh
.venv/bin/python scripts/benchmark_register.py --accounts 31 --transactions 31000 --requests 5 --all-accounts
```

Use `--page accounts` or `--page budget` for the affected view, `--summary` for review summaries, and `--profile-memory` when allocation changes matter. Record the workload, route/filters, environment, response size and measured rendering result. These measurements exclude browser layout/network time; also exercise a disposable Sandbox runtime with comparable fictional history in the browser, retaining any seed fixture with the change. Observe initial display, interaction response, loading/error feedback, scrolling and network/console failures while editing and navigating. Report a regression or improvement against that baseline rather than inventing a numerical latency target. See the [development runbook](../../../../docs/development.md) for disposable runtime setup and running-version verification.

## Collapsible sidebar and page labels

The sidebar's chevron button switches between full navigation and an icon rail.
Named navigation links and Settings remain keyboard accessible when collapsed;
expand to reach the account list. The button exposes its expanded state and a
Collapse/Expand sidebar label and tooltip. The choice is saved only in this browser
under `whab.sidebar`, before the first paint, and survives reloads and budget/page
navigation. Without a saved choice, desktop expands and widths up to 760px collapse.
On compact screens an expanded sidebar overlays the page, keeping the table's width.
Storage being blocked does not prevent toggling; that choice lasts for the page.
Other tabs follow stored changes; removing the preference restores responsive defaults.
No budget data, history or synchronization changes are involved.

The all-accounts transaction register uses its breadcrumb and selected navigation
item instead of a repeated visible Transactions heading. A screen-reader heading
and navigation focus target remain; a selected account still has its own visible
name. Production omits the redundant Live data badge. Sandbox and sample-data
notices remain explicit.

## Sidebar account order

Choose **Reorder accounts** beside the sidebar’s Accounts heading. Drag an account
within its On-budget or Off-budget group, or use its **Move up** / **Move down**
buttons with a keyboard. Moves take effect immediately; **Done** exits ordering.
**Reset order** restores the normal account order for this budget.

The preference stores stable account IDs only in this browser, separately for each
budget and workspace. It survives refreshes and page navigation, but does not travel
with a saved budget or synchronize to another browser. Hidden and closed accounts
stay hidden; new accounts retain normal order after accounts already arranged.
Ordering never changes account scope, balances, transactions, history or bank sync.
If browser storage is unavailable, ordering works for the current page with an
explicit unsaved-preference message. No ledger permission or financial save is involved.

Bank logos also appear beside account names in multi-account transaction rows,
including newly loaded rows. They use the same optional branding provider as the
sidebar and account picker, with lazy loading and usable account text/fallbacks
when artwork is unavailable or the plugin is disabled. Editing an account keeps
its displayed logo consistent with the selected account. No extra provider or
financial-data access is introduced.

In [household mode](../../../../docs/household-https.md#account-and-payee-artwork),
the same marks appear in the sidebar, picker, Accounts and Transactions, with
available merchant images beside payees. Opening an account mark shows account
details. Website editing, logo previews and cache controls stay on loopback.

## Register rendering and navigation

USD register addresses end at the month, for example
`/budgets/my-budget/transactions/current-month` or
`/budgets/my-budget/checking/transactions/2026-10`. An omitted currency means USD;
other currencies keep their explicit suffix, such as `/2026-10/eur`. Legacy
`/usd` bookmarks still load and the browser replaces them with the shorter
canonical address. All generated navigation, sorting, date/account filters,
incremental loading and browser history retain the selected budget and currency.
Other workspace pages retain their existing currency suffix.


Explicit categorizer provenance appears beside the category as **Agent · LABEL**.
The escaped, bounded label is supplied through the public CLI/API; ordinary CLI
writes remain manual. The accessible label and tooltip expose its full text and
explain that it is self-declared. Reviewing or editing a memo preserves it. A
successful manual category save clears the badge; failed saves retain it. Saved
fragments and refreshes show the durable value independently of Plaid/YNAB source.
See [CLI agent labels](../cli/README.md#agent-category-labels).

Model category predictions display a small forest icon beside the **ML suggested** badge in the transaction register. The same icon identifies Random forest categorization in the installed-plugin list. Suggested categories remain provisional until manual review.

Compatible model settings expose **Preview low-score guesses**, an explicit action that includes uncertain guesses for review without changing the automatic score cutoff. The register shows the score and **Low score** on these predictions. This action requires WHAB 2.20 or newer and a compatible categorization plugin on the budget host.

In-place navigation requests smaller batches with `X-WHAB-Transactions-Page-Size`. Each continuation reuses the size returned in `data-stream-size`. The descriptor opts into `transaction_page_size=100` and `lightweight_accounts=True`. The host supplies bounded rows and complete-selection counts, while this plugin builds filter controls, page links and labels. Older storage plugins retain public-read fallbacks. Account and merchant images begin loading near visible fallback marks, with at most two requests at once; closed account pickers wait until opened. Errors, detached rows and a ten-second load deadline release image slots. Explicit account-logo previews remain immediate.

Account, Payee, Category, Tags and Memo have resize handles at the right edge of their
headings. Drag an edge to adjust that column without changing adjacent columns,
or focus its handle and press Left/Right (10 pixels, Shift for 50). Double-click
or press Home to restore that column's automatic width; Escape cancels a drag.
Widths are bounded to 100–1000 pixels and saved as a browser layout preference
across refreshes, account switches and budgets on the same origin. They contain
only column keys and widths, and never write to the budget or group undo/history.
If browser storage is unavailable, resizing still works for the current view.
Wide layouts scroll horizontally, including on compact screens. Sorting remains
on the heading text, separate from the resize handle. Date, receipt, selection,
amount, currency and review columns retain their automatic sizing.

Register data headings (Date, Account, Payee, Category, Tags, Memo, Amount, Currency and R)
cycle **ascending → descending → none**. Clicking another heading adds a secondary
sort, preserving priority; small arrows carry priority numbers when several columns
are active. Removing a column renumbers the remaining sorts. With none selected,
the default newest-date/ID order returns. Sorts are kept in repeated URL parameters
such as `sort=date:asc&sort=amount:desc`, across filters, incremental loading and
Back/Forward. Sort, month and incremental-load links use relative addresses so
worker-rendered pages retain the live HTTPS hostname and port, including native
link navigation and non-JavaScript fallback. Ordering covers the entire filtered selection before pagination; rendering retains that order rather than reapplying a date sort.
Amounts use the displayed signed value, text uses Unicode casefold, category order
uses saved **Group > Category**, and ties retain stable date/ID order. Provisional
suggestions do not determine saved-category ordering. Selection and Receipt headings
remain controls rather than sort columns.

The funnel beside each heading opens its filter independently of sorting and
resizing. Highlighted funnels mark active columns. Date, Account, Tags and R
share the toolbar's settings. **Clear filters** returns to all accounts and
dates in this currency, clearing search and review filters and keeping numbered
sorts. Switching currency clears accounts, categories, payees and amount limits.

- Payee and Category support **Select all**, **Select none** and a search.
  Use **Only matches** to start with the search results and **Add matches** or
  **Remove matches** to adjust the selection across searches. An empty selection
  matches no rows. Group checkboxes cover all their children, even during search.
  **Uncategorized** follows the saved category even while a suggestion is visible.
- Payee choices load on demand across the full account, date and currency scope.
  Search narrows the choices. An applied selection matches exact saved names.
  Unchecking names from **Select all** excludes those payees, so new names still
  match. **Only matches** or **Select none** followed by individual choices keeps
  an explicit list, even when the account or date range changes.
  Memo matches part of the saved text, ignoring case. Amount limits are inclusive
  and use the signed value in this currency. Either bound may be left blank.
- Receipt presence is available only with receipt support. It reads an index
  without opening files. Tags include any chosen label and optionally untagged
  transactions, with exclusions taking priority. Other columns further narrow
  the result. The count, order and page boundaries use all matching rows.
- Filters travel in the register URL. Keep links private, including when amounts
  are hidden. Whole category groups take one query field each. Select all removes
  the corresponding Payee or Category restriction. A partial selection that would
  exceed the visual worker's 128 fields (including a page slot) or 4096 characters
  per value is rejected with guidance. Choose fewer values or whole groups.

Tags are displayed and compared as an alphabetized sequence of case-folded names.
Untagged rows come last in both directions at the Tags priority. The register
keeps one label and a count when additional labels do not fit. Stored assignments
keep their original order.

The period picker has previous/next calendar-month arrows. Choose **This month**
inside the picker to return to the current month. Arrows use the displayed route month and switch to a concrete month,
clearing year/all/custom date bounds and resetting incremental loading while keeping
account, search, review and sort selections. The **This month** preset resolves against the
current household calendar on each load. At the supported calendar limits the
unavailable arrow is disabled. Category editors and their native choices display
**Group > Category** to disambiguate duplicate names, including newly created rows.

Switching to Transactions loads up to 40 editable rows at a time and appends more as you scroll. Direct page loads and existing page bookmarks keep their 100-row offsets. Search, sort and counts cover the full selection. The table has no page controls; each request remains bounded to 100 rows. Payee and memo search and the review filter apply across the entire selected account/date range before rows are loaded. Loading preserves those filters and mounted editors; pending edits finish before the view changes. The leftmost **Search transactions** button opens and focuses the payee and memo search. Search, account, period, review and the matching count sit alongside Transfers and Add transaction on desktop. Escape closes the search and Clear removes the query. The `q` parameter retains search in bookmarks, and earlier `tx_page` bookmarks retain their position. Search also works as a normal GET form without JavaScript. The table uses the remaining viewport height. The existing CSV endpoint remains available to integrations. All web module dependencies use the plugin version to load matching scripts after an update. For isolated rendering measurements with fictional data, run `.venv/bin/python scripts/benchmark_register.py --all-accounts` from the application directory; the script also accepts `--page accounts` and `--page budget`. It measures server rendering and markup size, excluding browser layout and network time.

Successful ordinary row edits request only a small server-rendered sidebar summary when needed, keeping the current rows, editors, selection and displayed order in place even under search, review or sort filters. A row that no longer matches stays visible until an explicit refresh or filter/sort/page navigation. The updated R state remains visible and can be toggled again. Summary responses validate the addressed budget, currency, account/date filters and requested page before changing the count; canceled or superseded responses cannot replace a newer view. Use `--summary` in the benchmark to compare response size. `--profile-memory` separately measures Python request allocation peaks; it excludes SQLite/native memory and the browser.

The two account dialogs initially contain only the selected currency option. Opening either dialog fills its choices from one compact server-rendered currency catalogue before showing the controls; loaded account settings apply their currency after hydration. Currency history locks, reset defaults and server-defined minor units remain unchanged. This reduces hidden DOM elements without another request or module.

Ordinary register navigation asks to omit the sidebar account-list template that it leaves in place. Explicit refreshes still request the updated account list, and clients without this optional header receive the complete fragment. Fragment responses remain uncached, and the host's `Vary` header covers both fragment selectors.

Background sidebar count refreshes include the active visual generation. A failed or rejected count refresh leaves saved rows, selections and focus mounted and asks for an explicit refresh; it never falls back to a full page load.

### Recovering from a failed edit

If WHAB applied a single-row edit but could not confirm the budget file update,
the register shows a separate warning. **Do not enter the edit again.** Ask the
installation owner to check the file. Reloading shows the current ledger and
does not confirm that the file is up to date. Finish any newer drafts before
leaving. The warning offers no retry of the committed edit. Only newer changes
and other unresolved edits remain in the normal save queue.

The failed-save banner offers **Retry save** and **Discard local edits & reload**.
Retry attempts the retained edit. For a permanent rejection, such as changing a
matched transfer's category, discarding releases the browser navigation guard,
cancels local autosave timers and reloads current saved transactions. It drops
**all unsaved edits in this view**, including newer drafts; it does not undo any
saved change or unmatch a transfer. A save whose response was lost may already
have committed: the reload displays the authoritative result.

Discarding is refused during an active row, receipt or new-transaction save, or
while a native bulk review, selected-category batch or transfer confirmation has
an unconfirmed result. Resolve those requests through their original retry first;
the control never discards their request identities or silently starts a new one.
The action is local to this tab and sends no financial mutation or bank sync.

### Selecting transaction ranges

Click a row checkbox, then hold **Shift** and click another checkbox to select
both rows and every loaded, visible row between them in the current display order.
Shift-clicking a checked checkbox clears that range instead. Selections outside
the range stay unchanged. Repeated Shift-clicks keep the last ordinary click as
their starting point; without a starting point, Shift-click toggles only that row.
Hidden and disabled rows are skipped. Clear selection, Select loaded transactions,
and changing the filters or navigating to another view reset the starting point.
Rows loaded while scrolling can join the range; unloaded records are never selected
implicitly. Ordinary keyboard checkbox selection continues to work.

Selection changes only this view, with no financial writes. Bulk category and
review actions retain their existing limits; selecting more than 100 rows does
not bypass the category batch limit or split its save.

### Selected category changes

With WHAB 2.75+ and Web 1.53+, select 2–100 loaded transactions and change the
category in any selected row to apply that exact category to the whole selection.
Changing an unselected row still changes only that row. Clearing the category
clears it for the selected records. Pending records can be categorized. Review
stays unchanged only while the saved and proposed classifications are both
eligible; otherwise it is cleared. The selection bar explains bulk behavior before editing.

This uses the existing public `edit_transactions` operation: one observed revision,
one request ID, one native commit/checkpoint and one reversible audit entry. Every
target is validated first. Any missing/duplicate/disallowed target, invalid category
or unsupported backend rejects the entire selection; more than 100
is refused without splitting or a fallback to separate edits. Notes, merchant
whitespace, amounts, dates, accounts and transaction identities are preserved.
Manual categorization clears prior category-agent/provisional suggestion badges.

A verified transfer pair can receive a Transfer category or keep its pair without
a category. An unmatched transaction cannot receive a Transfer category. A mixed
selection must satisfy those rules for every row; otherwise the whole save fails.
Choose **Unmatch** before assigning Expense, Income or Opening Balance to a paired
transaction. Broken legacy links require an explicit audited repair.

The browser obtains the exact native preview internally before submitting. A stale
first request asks for refresh and another explicit choice. An uncertain response
keeps the same intent and locks category/selection controls; **Retry save** retries
that original request, never a fresh one. Native durable receipts also preserve
exact successful retries after host restart. Navigation waits for confirmed saves;
closing/discarding the page does not automatically replay an unknown mutation.

Sortable heading links fill their complete header backgrounds, including padding.
Native keyboard and modified-click link behavior remain available. Resize grips
are independent targets and do not sort the column.

When the host advertises atomic bulk review, pure review changes share requests of at most 100 transactions. Existing row writers retain save/error states and ordering for memo and category drafts. Failed batch tickets keep their original request identity and are confirmed before later edits; a submitted batch never silently switches to individual writes. Providers without this capability retain the existing four-worker path. Pending rows remain excluded from the bulk controls, and navigation waits for outstanding saves.

After successful partial navigation from the budget planner to an account register, the detached budget editor releases its form records and listeners. Navigation still waits for saved edits; a new budget draft cancels a pending account request so its response cannot replace that draft.

Budget, Transactions, Insights and Accounts navigation within one budget and currency replaces only validated server-rendered main content. The sidebar, header, theme and shared dialogs stay mounted, and the previous content remains visible while loading except when Insights can show its report links immediately. Budget/register controllers and per-view controls are initialized again on entry; account and category choices refresh without replacing dialog drafts. New navigations start at the top, and Back/Forward restores recorded view positions. Open dialogs, active provider operations and failed or newer edits block replacement. Cross-budget/currency links and incompatible asset versions use normal document navigation. Generic pages and register refreshes share one cancellation sequence, so an older response cannot replace a newer view.

On hosts advertising bounded receipt indexes, register loads request markers only for the current page's at most 100 transactions. Older hosts retain the full-index request, and empty pages make no marker request. Receipt buttons stay disabled until the index succeeds; errors do not trigger another request path. Image viewing, upload, deletion and portable persistence use the existing receipt operations.

The sidebar footer shows a green status dot and the running WHAB application's version, using the host version supplied with the page. An icon-only Settings button sits at the far right of the same row, with a Settings tooltip and accessible name. Compact screens retain the Settings button while hiding the status dot and version.

## Addresses

Browser views use `/budgets/<budget-slug>/<page>/<month>/<currency>`; account registers use `/budgets/<budget-slug>/<account-slug>/transactions/<month>/<currency>`. Names become lowercase, hyphenated aliases with accented Latin normalization and Cyrillic transliteration. Duplicate names get numeric suffixes, and old aliases remain valid after renames through a device-local registry. Permanent IDs still scope API calls/assets; old UUID, `home` and `?account=<id>` links continue to work. The single sample budget remains `demo`. Pages are `budget`, `transactions`, `insights` and `accounts`. `current-month` follows the calendar on each load; an explicit `2026-10` stays fixed. Page and currency links preserve the month token; month arrows select an explicit month. Category selections may use query parameters. The root opens the initial demo or selected saved budget; an explicit `--budget` or `WHAB_BUDGET` launch starts only that selected runtime and opens its readable address. `home` remains available on ordinary local launches, and demo uses the startup runtime's sample data. Old root query-style view addresses are not supported. See [budget addresses](../../../../docs/usage.md#budget-addresses).

The host scopes page context, API requests, plugin assets and downloads by the address's budget so another tab's selected-budget cookie cannot redirect an operation. Browser scripts retain uppercase ISO currencies in API payloads. These routing inputs and targeted downloads require WHAB 2.6 or newer.

## Budget planner

The budget workspace offers Light and Dark appearances with the compass logo's red and yellow accents. Compact month cards align over one to five months (three by default) of **Income**, **Carried in**, **Assigned for next month**, **Assigned this month** and **Available to assign**, with one amount per row and month. Carried in explains previously unassigned money, money set aside for this month, and overall category carryover inside its **Where it comes from** disclosure. Its expandable breakdown uses core's existing component amounts; category-mode balances remain exclusively in the category Carryover columns. Assigned for next month is an independent transfer out of this month's assignable pool and into next month's carry-in; it can be below next month's category assignments. Plain values and the read-only legend distinguish calculated totals from outlined editable amounts; redundant Summary badges are omitted. Detailed Carryover, Assigned, Activity and Available headings appear within Spending categories, with sticky labels, parent summaries and editable child assignments. Selected navigation items and category labels use a flat yellow fill without a separate accent edge; navigation corners are square. Settings remains at the bottom left.

Every read-only amount in the overview has a native **Where it comes from** disclosure for its own month. Income explains received money and links to that month's transactions; historical income before the budget starts is identified as history. Assigned this month points to the matching Assigned total at the bottom of the spending table. **Show matching total** focuses that total and highlights both matching values without repeating every category. Available to assign shows Income plus Carried in minus Assigned for next month minus Assigned this month, using core's actual component values and signed result. Carried in retains its component breakdown. Editable next-month funding stays an input; a valid read-only fallback explains the saved set-aside. Unavailable amounts never receive a fabricated explanation. Disclosures work with the keyboard and retain the selected currency's precision.

Budget assignments and rollover choices save in place, with local saving, saved and error feedback. Rollover feedback has its own reserved line beneath the choices, inside the month card. Edits are serialized without locking unrelated fields. After a validated save, a small server-rendered budget fragment updates only changed DOM values; the active field, newer drafts, scroll position, expanded explanations and collapsed groups stay in place. Python remains the authority for all amounts. The fragment is requested at the same budget address with `X-WHAB-Budget-Fragment: 1` and uses the same HTTPS, budget scoping and no-store protections as the full page. It contains the budget planner without the navigation shell or dialogs. The bottom of the table retains Add category without repeated currency or planning notes. The table scrolls within the remaining viewport height, reserving space for the full Add category button and its bottom inset, including with the sample-data banner and compact navigation.

The descriptor requests `budget_months=3` and requires WHAB 2.9 or newer. The host supplies selected-currency public projections in `data['periods']`; the plugin formats core's `summary.carriedIn`, `carriedInUnassigned`, `carriedInSetAside`, `balanceCarryover`, `assignedNextMonth`, `assigned` and `readyToAssign`. Core advertises `monthlyFundingFlow: true`; the UI requires that exact capability together with `nextMonthFundingEditable: true` before editing independent next-month set-asides. Until an older remote server is upgraded, Carried in, Assigned for next month and Available to assign display dashes, and next-month editing is unavailable. Missing or invalid totals also display dashes. No next-month editor appears before the budget starts or at `2200-12`. Saving sends the displayed source month, currency and amount to `PUT /api/budget/funding/next-month`. If core's conservative `fundingCapacity` is below the monthly pool total, a note inside **Where it comes from** explains that spending or account reserves limit new assignments. Budget rules remain in core.

Each month's **Carryover** radio group offers **By category** and **Overall balance**, followed by **Into <next month>**. The first carries category surpluses and deficits individually; the second resets incoming category balances and exposes their signed net in **Carried in**, already included in general cash. The control saves the displayed source month and currency to `PUT /api/budget/settings/rollover`, and uses the per-currency `rolloverMode` and literal `rolloverModeEditable: true` capability. Older servers, pre-budget months and the final supported month remain read-only. Editing an earlier rule recalculates subsequent months and saves even if it creates a funding shortfall. Each affected month shows a red **Funding shortfall** note, including when its monthly pool is positive but spending or account reserves make funding capacity negative. Its Available to assign disclosure shows the exact signed capacity when it is below the pool; category and pool balances retain their own signs. A receiving month whose `incomingRolloverMode` is `category` shows a read-only **Carryover** column before Assigned, including positive, zero and negative amounts and calculated group and monthly totals. The previous month's rule controls this column even when that month is outside the displayed window. The first budget month and months receiving an overall balance use the three-column layout. Available amount tooltips also show carried-over, assigned and activity values.

## Account archives

Web 1.47 with WHAB 2.64 exposes **Open / Closed · archive** in inline Accounts
settings and the register's account settings. Every financial type supports it.
Choose **Off-budget**, **Fixed-term deposit**, **Certificate of deposit (CD)** for
a tracking CD, then independently choose Closed. Saved status survives reopening.
Closed accounts remain in Accounts and historical filters/registers, with their
records and uncertainty preserved. They leave the active sidebar and new-entry
pickers; reopening restores eligibility. New manual entries/incoming account moves
and bank updates are refused/skipped for archives. Closing does not settle or zero
balances, change scope/funding history, verify estimates or revoke shared banks.
Open peers keep syncing; reopening restores the private checkpoint for the next
normal sync. See [core lifecycle semantics](../../../../docs/architecture.md#account-lifecycle-and-cds).

## Accounts and transactions

The compact transaction table has independent multi-select checkboxes, Date, Receipt, Payee, Category, Memo, signed Amount, Currency and a small **R** reviewed toggle. Account appears immediately after Date in every register, including a single-account register, and stays editable within the account’s currency. Pending transactions cannot be reviewed. Category, memo and review edits save in place, with serialized writes and retry feedback. Sidebar account changes fetch only the main register, preserve sidebar scroll and support Back/Forward. Transaction pages use a scoped core projection that skips envelope and trend calculations; SQLite reads only the addressed accounts/date range/currency rows in one snapshot. Transactions display category labels as `Group ⟩ Category`. Category choices are rendered once and populated on focus or pointer interaction, retaining native keyboard behavior. Financial page HTML is never cached for reuse. Outstanding edits finish before navigation. The account picker supports multiple choices and uses existing optional bank logos, with local decorative images and generic fallbacks. Search filters account names without removing selected accounts from the draft. Select all chooses every available account, including accounts outside the search results; Select none clears the draft so a new subset can be chosen. A selected count makes multiple selection explicit, and Apply remains disabled until at least one account is selected. Apply batches selections into one register update; arrows and typeahead move, Space toggles, Enter applies, and Escape cancels a draft. The period picker offers All, This month, Previous month, This year, Previous year and inclusive custom start/end dates; either custom bound can remain empty. Year presets select January 1 through December 31 of the current or previous local calendar year, including future-dated rows within that year. Their bookmarks resolve against the calendar on each load and retain account, search and review filters. Year presets require WHAB 2.58 or newer. All and legacy All dates links show full history with both date bounds open. The top R filter cycles Needs review, Reviewed and All immediately and keeps its state in the URL. Legacy month/account/all-dates bookmarks remain valid.

Receipts are optional storage-owned attachments: JPEG, PNG or PDF up to 5 MiB each (raster images remain limited to 25 megapixels). Save, open or remove a file from the Receipt column. JPEG and PNG display an image preview; PDFs offer **Open PDF receipt** through the private receipt endpoint. Previously saved WebP receipts remain readable, but new WebP uploads are rejected. They stay with the budget across restart and portable export; a storage plugin without attachment support leaves the control unavailable. Receipts are private budget data and never sent to a bank or artwork provider.

Transactions display merchant artwork supplied by the enabled Plaid plugin through a local image route. The payee name and editable memo remain visible; artwork loads independently and falls back to the merchant's initial on failure. Transactions without supplied artwork keep their text-only presentation.

Accounts and the sidebar separate **On-budget** everyday accounts from **Off-budget** assets and debts. On-budget checking, savings and credit accounts participate in budget income and spending. Off-budget investments, retirement accounts, property, loans and deposits (including CDs) contribute to net worth while their transactions remain available for review. Assets, liabilities and net worth use current known balances, separately for each currency. Stale, unavailable and imported estimates are excluded. The sidebar and Accounts rows share the core `account_balance_position` projection: money owned is positive, money owed is negative. A canonical loan balance of 500,000 USD cents displays as `-$5,000`; a canonical card balance of -12,345 cents is an overpayment displayed as `$123`; an asset overdraft of -12,345 cents displays as `-$123`. Loans, mortgages, credit cards and other liabilities follow the same rule. The displayed Liabilities total is negative; the public API retains its positive-amount-owed aggregate. No stored balances or transaction cash-flow signs change.

YNAB exports already contain signed balance estimates. Their sign is preserved after classification, even if legacy availability flags are missing or false, and their status stays **Estimated from imported transactions**. They never become current totals merely because of those flags. Supported bank mapping replaces the imported provenance with its normalized snapshot. Other stale balances are **Last known balance**; missing or unknown balances are **Balance unavailable**. The Accounts rows and sidebar expose the same status through visible text, tooltips and accessible labels. Presentation cannot establish reconciliation or verify an estimate.

Displayed account balances use comma grouping and whole units, with halves rounded away from zero; exact cents remain in editors. Privacy mode uses the same fixed `$X,XXX` or `CODE X,XXX` mask for every sign, magnitude and availability state. Neither privacy toggles nor display rounding writes to the ledger.

Choose an individual sidebar account to open its transactions across all dates. The account picker and heading identify the register; use the period picker for This month, Previous month or custom inclusive date bounds. The main **Accounts** navigation opens account management. Account and date filters remain in the address, and switching currency clears the account selection.

**Add manual account** offers budget scope, account type and relevant account details, such as brokerage, Roth IRA, 401(k), home, mortgage or CD. Enter liabilities as the positive amount owed. **Accounts** exposes name, budget scope, type and relevant detail directly in each row. **Save changes** commits the row together; Cancel restores its saved values. Click its logo or currency to expand website, artwork and history-aware currency controls in place. **Show in sidebar** hides only the navigation entry; the account remains in Accounts, transaction filters, balances and financial calculations. Visibility is saved in the budget's Web namespace, independently for Demo and personal workspaces, and travels with portable copies. **Account settings** remains available in an individual register. Scope applies to every transaction in that account and updates budget totals accordingly. Currency can change only before any transaction history exists, including deleted history. Names survive bank refreshes. When Bank logos is active, Account logo accepts a bare domain or full URL, identifies the plugin and its Settings, and explains that only the public domain goes to Icon Horse (`icon.horse`). **Retrieve logo** sits beside the Bank website field and previews artwork immediately without saving account metadata. Pressing Enter in that field retrieves the logo instead of saving the account. Missing, invalid or unavailable artwork produces a neutral status and does not block Save. Retrieval is optional; a saved website can resolve when its sidebar image loads. Downloaded logos stay cached indefinitely across restarts.

## Settings and appearance

Settings provides **Budgets**, **Appearance**, **Plugins**, **Budget history**, and **About**. Plugins identifies the current budget; Appearance is browser-local, installed plugin code is device-wide, and plugin selection belongs to the addressed budget. The Budgets dialog has three titled sections. **Open budget** lists every budget in the host catalog alongside the single **Demo budget** destination, with a radio selection, one **Current budget** marker, and a separate **Download** button on each row. Downloading preserves the selected budget; a demo download contains only fictional data and opens as a fresh budget. Enter a password if needed, then choose the red **Open selected budget** button to switch. **Create new budget** contains the name field and **Create budget** action. **Add budget** contains a WHAB file chooser, an optional password and **Add as a separate budget**. Its **Add budget** action adds the file to the catalog and opens it. All three actions leave Settings only after success; failures keep the dialog and entered information. Switching budgets preserves the page and month, loads the selected budget’s default currency, and clears the previous category selection. Linked portable file copies and encrypted remote-credential exports remain under **Saved copies and export options**. The core owns budget creation, persistence, isolation and downloads; this plugin owns presentation and navigation. The same controls work on desktop and mobile.

**Settings → Plugins → Installed → a storage plugin → Settings** shows **Primary**, **Synced copy**, and **Not used** for the current budget. These roles are independent of optional plugin enablement. Exactly one storage plugin is primary; it cannot be made unused until another copy is promoted. Radios reflect confirmed host status, including while a change is pending or fails. Choosing **Synced copy** prepares an empty native destination and requires explicit attachment confirmation. Choosing **Primary** on an unused plugin first reviews attachment, then opens a separate promotion review after the attached copy is confirmed. Cancelling that second review leaves the synced copy in place. Existing synced copies go directly to promotion review; multiple copies require choosing the particular copy under **Saved copies and status**. Choosing **Not used** reviews stopping synchronization for all copies of that plugin while retaining their saved data. Inactive installed storage plugins still expose these host-managed controls; Demo stays read-only.

The optional copy API requires WHAB 2.30 or newer and a compatible native storage plugin. Unsupported hosts/backends leave roles read-only. **Saved copies and status** expands financial and plugin-state revisions, attributable failures, retry, disable and individual promotion controls. A successful primary save remains successful when copying fails. Accepted and running changes stay pending until host status confirms the new authority. The host catches up and validates the copy, retains the previous primary, and owns financial and persistence decisions; see [storage copies](../../../../docs/storage-replicas.md).

The dialog flushes outstanding edits through the existing save guard before changes and never reloads the page. Closing stops browser polling while accepted host work continues; reopening reads its current status. Unknown mutation responses trigger status reconciliation without an automatic repeat. If no outcome can be confirmed, **Review refreshed status** explicitly returns to the observed status before another reviewed action. Unsupported hosts/backends show read-only guidance. Demo offers a link to the personal budget. Recovery and changed-source attachments pause affected controls, and no private namespace contents, filesystem paths or credentials appear in the dialog.

Open **Settings → Plugins → Installed** to select plugins. The category filter starts with **All categories**, with alphabetical category sections and plugin names. Example plugins are hidden, and valid existing example selections survive saving other choices. Required storage and interface plugins stay selected. Choose **Review changes**, then **Apply reviewed change**, to request a supported live optional change. The host checks capability support and unfinished work; unsupported selections remain available through **Save selection for restart**. Saving for restart preserves the running plugins until restart. A queued or running request is shown as pending until host status confirms completion. Lost replies trigger status inspection without repeating the request.

The **Advanced interface controls** disclosure in Plugins shows the host-confirmed plugin ID, resource generation and runtime health. Enter an exact installed visual plugin ID (for example `web`), or choose **Headless**, then **Preview interface change**. Review the target and explicitly choose **Apply reviewed change**. API interface plugins belong in the separate optional selection. Preview does not import inactive code merely to populate a choice list; it validates only the explicitly requested target. This control uses installed code, while approved-wheel upgrades remain an explicit host API operation.

Before applying a visual change, the dialog flushes saved edits and checks existing continuation guards. It closes the Settings window so this browser can acknowledge the host’s existing unsaved-view barrier; any other open dialog blocks the request. Other browsers must also acknowledge. Accepted work continues if the dialog closes. Reopening or refreshing reads host status, and an unconfirmed reply requires a refreshed status review before another submission. Headless removes browser pages; use the local host or recovery controls to restore a visual interface. Demo shows read-only guidance. Resource URLs retain the selected generation throughout the change. If the host retains a failed resource cleanup, **Retry cleanup** requests one bounded reap attempt, then refreshes the counts. It does not restart a child, repeat a plugin change or clear financial recovery.

Every visible installed-plugin row has a **Settings** page; hidden teaching examples have no ordinary Settings row or Settings page. Installed rows align plugin selection/name, status and a Settings chevron. Version, category, saved selection, running state and dependencies remain available under the plugin’s details disclosure; unavailable-plugin reasons and action errors stay visible. Running plugins can expose generic settings information and actions through the public SDK; inactive plugins explain supported live selection or restart without running their settings hooks. Settings values and action feedback render as text. The bank-logo plugin uses this page to show its indefinite cache policy, cached count and public artwork source; **Flush cache** clears downloaded artwork and failed requests while preserving saved bank websites and account settings. Images download again when next requested.

Enabled file importers render their upload form in **Settings**, from every page including Demo. **Import from YNAB ZIP file → Settings** explains that **Create budget and import** creates and opens a separate budget after preview; the Accounts management page contains no import panel. Dropdowns share inset, centered chevrons while retaining native keyboard and high-contrast behavior.

**Download** keeps credentials on the device. The additional export form can explicitly include a password-encrypted remote access credential. Only that credential is encrypted; the rest of the container remains readable plugin data, and bank-provider tokens are never included. Upload and saved-budget switching accept an optional password without placing it in URLs or browser storage.

Choose **Settings → Appearance**, then **Light** or **Dark**. The change applies immediately across the web interface. The preference is remembered in this browser for the current origin (hostname and port), independently of financial data and portable budget settings. With no saved choice, the initial appearance follows the browser's system preference. When browser storage is unavailable, switching still works for the current page. The appearance script restores a saved choice before the stylesheet loads; web assets use the web plugin's version so plugin-only updates refresh their styling.

## Development checks

Serve this plugin folder with the static fixture command below and open
`/tests/fixtures/household-passkey.html` in both appearances. Create, Verify and
Continue should center the instruction above the action, with room for the
countdown only when present. The fixture checks wrapped lines and spacing at
320, 375, 500 and 1280 pixels without running the sign-in script.

The accepted redesign uses a focused preferences window rather than a full Settings page or side panel. Serve this plugin folder with the static fixture command below, then open `/tests/fixtures/settings-preferences.html` for desktop and compact layouts in Light and Dark. It exercises the shipped navigation, theme and plugin filter against fictional content, checking overflow, focus, draft/scroll restoration and Close/reopen. The fixture blocks runtime requests; HTTPS integration tests separately verify host-owned actions. `/tests/fixtures/llm-settings.html` also checks the longer plugin editor and its sticky heading inside the shared window.

Serve this plugin folder with the static fixture command below and open
`/tests/fixtures/transaction-selection.html` to exercise native checkbox range
selection with the shipped controller. Check forward/reverse Shift-click, range
clearing, Clear selection, Select all, filtered rows and ordinary Space selection
in both appearances. The fixture has only fictional rows and blocks ledger requests.

For the footer layout regression, serve this plugin's static source with `python -m http.server 5181 --bind 127.0.0.1 --directory plugins/interface/web` from `whab/app/`, then open `http://127.0.0.1:5181/tests/fixtures/sidebar-footer.html`. This fictional fixture checks the shipped stylesheet in ten desktop/compact, short/tall, light/dark cases. Every row must pass: the gear's bottom inset remains constant at five scroll positions, the opaque footer covers the bottom strip across its width, and the last account remains visible. This static fixture does not start WHAB or open a runtime home.

From `whab/app/`, use `.venv/bin/python -m pytest plugins/interface/web/tests` or `.venv/bin/python scripts/check.py --quick` during iteration, then `.venv/bin/python scripts/check.py` before submitting. The runner covers browser-module tests as well as Python checks; a passing automated suite still needs the [UI acceptance criteria](#ui-acceptance-criteria) relevant to the change. Documentation-only edits can use `--docs`. See [plugin contribution rules](../../README.md#test-ownership) and the [two-budget isolation recipe](../../../../docs/architecture.md#budget-isolation-verification).

## Installed plugins and marketplace

Settings → Plugins shows installed packages, including disabled ones, in six persistent sections: Interfaces, Ingestion, Insights, Storage, Automation and Extensions. Empty sections say “No installed plugins”. Missing portable-budget packages are reported separately and their saved state is retained. Teaching examples remain hidden. Plugin Settings displays named dependencies, required runtime capabilities and reverse dependents; the current visual interface's change controls live in its own Settings.

Plugin Marketplace opens within Settings and lists maintained catalog plugins with installed and compatibility status. Review prepares the complete dependency set, then the user installs the reviewed packages. Package installation is environment-wide and separate from budget activation. The host owns all resolution and installation; Web only presents the review and refreshed status. Existing package versions are preserved. Demo allows browsing only. See the [manifest and installation contract](../../../../docs/plugins.md#plugin-dependency-manifests).

## LLM categorization settings

The optional [LLM Automation plugin](../../automation/llm-categorization/README.md) has one settings page for subscription sign-in or API keys, provider/model selection, prompt profiles and explicit manual suggestions. Keys use the plugin's guarded local settings endpoint, never ledger commands or browser storage. Automatic import requests default off and require a saved opt-in profile. Transactions keep the yellow proposed category, sparkles icon, short **LLM** marker and dismiss button on one line. All register rows keep a uniform height, including suggestions, long category names and multiline memos; narrow screens scroll horizontally. Model provenance and low-score warnings remain available through tooltips and accessible labels, with low-score percentages also visible. Acceptance and dismissal controls retain their existing behavior. Configure credentials locally on the budget authority; remote clients retain public categorization commands after setup.


LLM settings load the active profile into one editor with model and effort side by side and a visible editable prompt. Expand **Full prompt sent to the model** to inspect the composed instructions and fixed response rules. **Save and use profile** saves and activates the displayed settings; **Suggest for uncategorized** saves them before generating provisional suggestions. Secondary example/automation, provider connection, plugin information and profile management controls use disclosures. The wider responsive window keeps its heading and Close control visible while the editor scrolls, and stacks fields on compact screens. The model field highlights its existing border on focus without an extra outer ring.

For a fictional preview, serve this plugin folder as described above and open `/tests/fixtures/llm-settings.html`. It loads the shipped editor and CSS with mocked provider/settings responses, shows desktop light and compact dark cases, and checks horizontal overflow, control bounds and sticky headings without accessing a WHAB runtime or account.


The fictional `/tests/fixtures/transaction-row-heights.html` preview uses the shipped register stylesheet to check equal header/cell heights, inline category markers and stable row geometry after dismissal. Cases cover light/dark, single/multiple accounts, desktop/narrow widths, long text, multiline memos and low-score markers; it never opens a budget or contacts a model provider.

For transfer controls and funding explanations, run
`.venv/bin/python plugins/interface/web/tests/fixtures/build_transfer_preview.py --output /tmp/whab-transfer-ui-static`
from `whab/app`, then serve that isolated output directory with a loopback static
server. The four light/dark pages render shipped templates with fictional data;
category choices and funding disclosures work, while saves and navigation are
disabled. Check a paired row with its archived counterpart outside the month,
an unmatched row, disabled unclassified review, and the separate Transfer funding
row at desktop and compact widths. HTTPS/native tests verify actual saves.

For signed account balances, run
`.venv/bin/python plugins/interface/web/tests/fixtures/build_account_balances_preview.py --output /tmp/whab-account-balances-static`
from `whab/app`, then serve that isolated directory with a loopback static server.
The builder uses installed templates, CSS, privacy, sidebar and money-display controls, and emits
four light/dark pages plus `expected-values.json`. Check the listed amounts,
evidence labels and currency totals at 1440px and 390px, with amounts shown and
hidden. Fictional cases cover debts, overpayments, overdrafts, zero, unavailable
and stale balances, and already-signed imported estimates. The purchase displays
`-1,235` and reveals exact `-1234.56` while editing. Saves, navigation and
runtime requests are disabled; no production budget is opened.


### Currency and month range

The header has no global currency selector. **Settings → Budgets → Default currency** loads the supported currency choices when the settings page opens and chooses the budget's initial currency view; each account retains its own currency. Accounts and the sidebar list every account, with balances formatted in that account's currency. Accounts shows separate assets, liabilities and net worth totals for each currency. Transaction/category choices and budget calculations remain scoped to the route currency; no conversion occurs. Account currency can be edited before transaction history exists, using Account settings.

The month strip shows the year above each month, keeping year changes within the month cells. It keeps its strong yellow first month and pale yellow following months. A red rounded frame surrounds the visible range. Drag anywhere inside the frame or its bottom grip to move the entire range; drag either edge to resize to one through five months. Movement previews continuously and snaps at month boundaries. Focus a grip and use Left/Right arrows for the same operations. Reduced-motion preferences suppress settling animation. The `months=1` through `months=5` URL parameter preserves the range through month links and history; missing or invalid values use three. Wider budgets scroll horizontally below the strip. Navigation waits for pending budget edits, and failed saves keep the current range.

The budget timeline keeps the same visible months while the selection has room. Its scrollbar stays hidden; drag the unselected months with the hand cursor to pan without changing the selection. Ordinary clicks, trackpad scrolling and fixed Previous/Next controls remain available. Near an edge it scrolls the selected range gently into view. Reduced-motion preferences use immediate positioning. **Starting month** has a month dropdown and an explicitly labeled **Starting year** number field, accepting years from 1900 through 2200 without stepping through intervening months. Both retain the selected one-to-five-month width and use the same pending-edit navigation guards.

Serve the plugin folder using the static fixture command under Development checks, then open `/tests/fixtures/month-timeline.html` for a fictional preview with the shipped stylesheet and range controller. Its 18 cases cover light/dark appearances, 390/825/1280px widths and one/three/five-month ranges, checking hidden scrollbars and hit-testing the center and both resize edges. The same timelines support manual pan and selection drags without opening a runtime budget.

Bank connection controls appear only in the corresponding installed plugin's settings page. Visual adapters can support the public `whab:plugin-settings` document event (`detail: {pluginId, open}`) to suspend their settings modal while an external connection overlay is open and restore the provider page afterwards. The `#plugin-settings-<id>` fragment opens that plugin's settings after a completed connection/reload.


**Add transaction** works with every account in the current currency, including imported and connected accounts. A full individual-register load selects that account in the entry form. Both full pages and retained page-navigation option lists include these accounts. An empty currency view keeps the action disabled with an explanation to add an account first. The core validates and saves the entry with manual provenance and updates the account balance; bank refreshes preserve manual entries, and automatic manual/import matching remains separate.


Focus styling uses existing control borders, text underlines and icon weight instead of extra outlines. Month-range grips retain keyboard focus after navigation without adding a second red box; the single red range frame and yellow selected months remain. Account-picker active backgrounds, review/save states and matching-budget-total highlights retain their feedback without outline strokes.

### Spreadsheet entry and editing

Open the **?** button in the Transactions toolbar for table help and keyboard
shortcuts. Close the help with its Close button or Escape.

The Memo column shows one line per transaction. An ellipsis marks more text.
Click or tap a memo, or focus its cell and press Enter, to read and copy the full
note with its original line breaks. Choose **Edit** or press **F2** to edit.
Shift+Enter adds a line. Done or Escape returns to the cell. Changes to a saved
transaction use the register's usual autosave. A new row saves with the transaction.

Add transaction opens a blank row in the register. History appears only on saved rows where it is available. The date column reserves room for the full date and native picker. A single selected account is prefilled; the account column stays visible and editable in every register. Negative displayed amounts record spending and positive amounts record income. Save commits the row, Cancel discards it, and Ctrl+Enter saves from the keyboard. An unfinished row blocks navigation and remains available after validation or save errors.

Click a field to edit it immediately. Up/Down move within a text column; Left/Right move between fields at text boundaries. F2 or double-click keeps native arrows inside the editor. Native date and account pickers keep their usual controls. Enter finishes the edit and moves down, Tab moves between cells, and Escape finishes editing. Date, payee, amount and account corrections require WHAB 2.47 and a supporting backend. Category, memo, review and receipt controls keep their existing behavior. Account currency remains derived from its account; moves between currencies are rejected.

### Continuous register loading

The scroll container loads the next batch near its bottom and retains every mounted row, field draft, selection and keyboard position. Newly loaded rows have the same editing, suggestions, review and receipt controls. A failed load offers Retry without discarding existing rows. Account/date/search/review changes cancel old requests; late responses cannot append to the new view. Saved local edits update the loader's revision, and ordering/membership edits restart its scan with ID de-duplication. Before local edits, an unrelated ledger revision refreshes the view instead of combining snapshots. After local edits, it pauses further loading and asks for an explicit refresh, preserving held rows and selections. Earlier `tx_page` bookmarks also load preceding batches when scrolled to the top. Back/Forward reloads the necessary batches before restoring the table’s scroll position, without caching financial HTML. The toolbar reports how many transactions match the filters. Loading progress remains available to assistive technology.

## Subscriptions and shared AI connections

Open **Insights → Subscriptions** for monthly costs. If needed, open **Plugins**
from the tile, enable Subscriptions 1.5+ and restart WHAB. No AI setup is required.
The tile loads full-month cost, posted charges and plan count independently of
other reports. Web 1.93+ with Subscriptions 1.9+ shows six calendar months of
posted charges through the selected month in the same request. Each row lists
the month, year and amount, including zero. Hide amounts conceals the chart.
Older plugins show the summary alone. Use **Manage subscriptions** to label
recurring payments.

On the [household site](../../../../docs/household-https.md#insights), the same
tile, Overview and Manage subscriptions appear when Subscriptions 1.8+ is
enabled. The household uses manual labels only. **Save label** applies a
decision to matching payments in this account. Refresh before retrying an edit
if the budget changed. Plugin activation and AI controls stay with the owner.

Choose a reporting month or select a bar in the 12-month chart. Hover or focus a
bar to read its posted charges. The tables compare the monthly equivalent and
posted charges by category and payee. Include multiple categories, payees,
accounts or frequencies and choose **Apply**. **Reset** restores all choices.
Filters stay in memory while switching months inside the report. Returning to the
gallery clears them. Hide amounts masks the figures and hides the chart.

**Overview** and **Manage subscriptions** share a month picker and the same
**Insights** sidebar entry. Open Manage subscriptions to review plans, correct
payments or expand **Cost breakdown and history**. The payment list initially
shows 100 rows. Choose **Show more** to see the rest. Classification progress
appears on Insights while a job runs. The [Subscriptions plugin](../../automation/subscriptions/README.md)
owns the data and calculations. Links to `/budgets/<budget>/subscriptions/<month>/<currency>`
still open management for that month and currency. New links use
`/budgets/<budget>/insights/<month>/<currency>?insight_report=subscriptions&subscription_view=manage`.

**Your plans** uses the same compact spreadsheet grid as the register, with Plan, Category, Account, Charge / frequency, Monthly, Annual, Total charges, Charges in the last 12 months and Last charge columns. Click any heading to sort and again to reverse it. Each column's dropdown selects its filter controls: text contains, inclusive amount/count ranges, billing frequency or inclusive dates. Filters combine across columns; the filtered count and Clear all filters remain visible, and sorting/filtering survives report refresh and leaving/returning to the page. Unknown equivalents remain unavailable and sort last. A scrollable, keyboard-focusable table keeps every column accessible on compact screens. Subscriptions 1.2+ supplies annual values and rolling-year counts; older reports show unavailable values rather than invented equivalents/counts.

Serve the Web plugin folder as described under Development checks and open `/tests/fixtures/subscription-plans.html` for a fictional offline preview of the shipped table, sorting, combined filters, refresh retention, long text and unknown intervals. It supports both appearances and compact/desktop viewport review without accessing a budget or provider.

The [AI credentials plugin](../../automation/ai-credentials/README.md) has a separate Settings page. Category settings link to it within the existing settings window; category and subscription profiles share opaque provider connections, with independent models and data permission. Existing category connection references are adopted locally when opening those settings. New requests never include credentials in ledger commands.

Subscription classification uses the Subscriptions plugin 1.1+ background job API. A sticky workspace progress panel shows committed transaction counts, reused decisions and skipped changes, with a separate **Stop classification** control. Leaving the page and browser navigation leave the server job running. Lightweight polling updates the Running badge without loading ledger history on every tick; returning to the page reconnects to the current job. Closing the browser stops observation only. Completed results refresh the open view while retaining payment filters/search. Other feature settings remain in the existing single Settings window.

## Insights gallery

Insights shows previews for **Spending overview**, **By category**, **Top payees**,
and enabled Insights plugins. Select a tile to open the full report. Use **All
insights** or browser Back to return. Report links use the current budget, month,
and currency. Existing filtered Monthly spending links continue to open that
report, including links with multiple filter choices. Hide amounts also conceals
financial values and chart shapes in tile previews.

**By category** opens a horizontal ranking with the largest amount at full
width. Switch to **Treemap** for proportional areas or **Pie** for shares,
then choose **Groups** or **Categories**. Each view has the same ranked list,
exact amounts and percentages. Numbers identify pie slices with room for
labels. The gallery treemap reuses the selected month's on-budget projection.

**Period** offers this month, the selected month, three or six months ending
there, the current or prior calendar year and the full selected year. Choose
**Month** and **Year** for a selected month. For the last three or six
months, set **Ending month** and **Year**. **Full selected year** needs
only a year. Choose both endpoints for **Custom dates**. The report
includes both dates, up to 120 calendar months and 30,000 transactions.
Expand groups to change individual accounts or categories. A partial check
means some children are selected. Each picker's **Select all** and **Select
none** work independently. The report excludes transfers, pending transactions
and opening balances. Categorized refunds reduce the matching total before
ranking. Net credits keep their signed amounts outside the positive shares.
Changing chart or grouping applies the current selections. Returning through
**All insights** keeps the report choices in its link.

**Spending overview** starts with the six months ending in the selected month.
The gallery previews its **Share of spending** plot. Change **Period** in
the report to use the same calendar options as By category, including custom
ranges up to 120 months. Only days inside the range contribute to each month.
Open **Spending accounts** to include on-budget or off-budget accounts, or
**Categories** for groups, individual expense categories and Uncategorized.
Use the checkboxes for a whole section, expand it for individual choices,
or search. **Select all** and **Select none** affect the entire picker.
**Show by** controls the chart bands independently of the selected categories.
Choose **Apply** to update net spending, purchase count and trend for the
range. The comparison shows the last month in the plot. For custom dates,
the caption identifies the partial period and omits the monthly comparison.
**Reset** restores on-budget accounts, all categories and group bands.

The first area chart shows net spending. Refunds reduce each band and may
take it below zero. The share chart divides each positive net amount by
their total for that month. A gap indicates there was no positive spending.
Month and year labels distinguish years. On compact displays or long ranges,
scroll either timeline horizontally to move both. The vertical scales stay in
view. Hover or tap a month, or jump with the legend's month menu. Select a legend entry
to highlight it on both charts. Expand **Monthly breakdown** for all values.
Income remains the unfiltered on-budget total for the month named in its caption.
These controls never change budget scope.

**Top payees** always previews this calendar month across all on-budget and
off-budget accounts and all expense categories in the displayed currency.
Names sit on the slices when they fit. Lines connect the other names to
their slices. Long labels may be shortened. Screen readers get full names
and exact amounts. **Hide amounts** conceals the names, figures and pie.

Open the tile for exact amounts, percentages and the period, account,
category and tag filters. **All insights** keeps these choices in the
link to the report while the preview continues to show this month.
**Reset** restores this month and all accounts and categories.

The pie ranks exact payee labels by positive net spending after filters
and categorized refunds. Ties use alphabetical order and then the original
label. The five highest amounts have separate slices. Gray **Other** shows
the count and sum of all remaining positive payees. A payee named Other has
its own identity. Credits at payees with a negative balance reduce net
spending and stay outside the positive percentages. No positive spending
gives an empty state. These choices affect only this report.

The gallery labels the period on each tile. Open other reports to change it.
The heading shows the currency. Choose dates under **Period** in Spending
overview, By category, Top payees and Cash flow. Subscriptions, Transaction
calendar and single-month plugin reports have their own month and year menus.
Changing the calendar month clears the previous day selection. Monthly
spending and Spending pace keep their own range and comparison controls.
The [CLI](../cli/README.md#insights-for-agents) can read the same reports.

When you select **Insights** in the sidebar, you can open a report as soon as
its link appears. You do not have to wait for **Loading charts…** to finish.
If you start on the same month's Budget, its totals appear immediately. WHAB
refreshes the figures from that month's register, then adds the six-month
spending trend and the complete gallery. The full gallery uses the latest
budget projection if a save occurred between reads. **Hide amounts** applies
throughout. Opening a direct report link loads just that report.

For a timing check, use a fictional budget with the calendar, monthly spending
and spending pace enabled. In Safari, click **Insights** from both **Budget**
and **Transactions**. Measure the first visible report links and monthly
totals separately from the last chart. Aim for both links and totals within
500 ms. Verify that selecting a report while charts load keeps the chosen
report open, and that an unresolved edit still blocks navigation.

## Monthly spending charts

With a compatible host and an enabled visual Insights plugin, select the
**Monthly spending** tile in **Insights**. Choose inclusive **From** and **To** months.
These dates control the chart range.
In **Accounts**, **Category groups**, or **Categories**, search and check as many
options as needed. The chart includes transactions matching any checked option
within each filter and combines the three filters. **Select all** and **Deselect
all** apply to every choice in the picker, including those hidden by search.
The picker stays open while you make changes. All options start selected, and
clearing the entire selection in any picker shows no spending when you apply it.
Choose **Groups** or **Categories** under **Show by**, then select **Apply**. The
initial range is six months, and a custom range can contain up to 24. Apply up to
124 filter choices, counting a cleared picker as one choice and a fully
selected picker as zero. The address keeps the selections for bookmarking and
Back/Forward. A saved link listing every category group retains its categorized
scope. Selecting **Select all** in that picker includes uncategorized spending
too. Older hosts with multi-select filters expose **Use all** and treat an empty
picker as all choices.

Each column is one month in the view's currency, including months with no
spending. The colors identify series across months. Negative net amounts extend
below zero and the line shows the monthly net across all series. Use a legend
button to emphasize a series, or open **Monthly breakdown** for the same values
in a navigable table. Long ranges scroll horizontally. **Hide amounts** conceals
the plot, legend, breakdown and report detail while the date controls remain
available along with the other chart filters.

Hover or focus a chart segment to see up to five contributing transactions for
that month and series. The preview shows each transaction's account, payee,
category and signed amount, with the category below the payee. The chart uses
this single popup for hover details. Tap or click the segment to pin the
preview and tap again to close it. With a segment focused, use the arrow keys to explore, Enter or Space
to pin, and Escape to close. Hiding amounts also closes the preview.

The Web interface renders typed, escaped report results from the host. It keeps
the existing six-month trend when no visual report is available. A host that
supports single-choice filters continues to display them as standard selects.

## Operation documentation

The packaged [operations.json](src/whab_plugin_web/operations.json) documents this plugin's public operations, input/output schemas, fictional examples, effects, access, scope, errors and retries. Read it offline with `whab-cli describe --plugin web`, add `--json` for structured metadata, or use operation-specific `--help` for public CLI commands. Local-only settings and SDK callbacks are explicitly labeled and are not made remotely callable by documentation. Delegated ledger operations are described by `whab-cli describe --plugin core`.

### Provider investment views

Web 1.44.1 passes each bank panel's generation-scoped `asset_prefix` into the
provider template as `bank_asset_prefix`. In bank settings, **Plugin information** expands package details and dependencies, keeping the connection controls near the top. Plaid 1.7 owns its Investments view,
styles, scripts and account/history filters; the Web adapter retains the single
settings window and in-place Back flow. Financial returns come from the shared
core report, also available through both CLI entry points. See the
[Plaid investment guide](../../ingestion/plaid/README.md#investment-positions-and-returns).

### All transaction history

The transaction period picker includes **All** alongside the month/year presets.
It clears both date bounds using the existing `period=all` route and keeps the
selected account, currency, search and review filter. The button displays **All**
and remains selected after refresh or fragment navigation; legacy `all_dates`
bookmarks show the same label. Custom dates still support independently open
bounds. This changes the visible shortcut, not financial or storage rules.

## Financial history

See the [budget history workflow](../../../../docs/usage.md#budget-history).
This version requires WHAB 2.62+. History is saved atomically with financial
changes and retained across reopen and exports. Earlier changes are not backfilled.

## Reviewed transfer matching

Open **Transfers** in the register toolbar to see **Suggestions** and **Match existing**.
Suggestions show accounts, payees, dates, opposite amounts and bank hints. When
an entry has multiple possible counterparts, each pair stays available for inspection.
Suggestions use the current account and date scope and may include a counterpart
outside the visible register. Choose **Review pair** to compare exact amounts and memos.

To match manually, select two known entries in the register and choose **Match transfer**.
Select one entry and choose **Find transfer match** to look for compatible counterparts
across accounts without changing the current filters. Two explicitly selected posted zero
entries can be paired. If an entry is missing, use **Add transaction** to record it, then
select both entries. Recording an entry is a separate save from matching a pair.

**Confirm transfer** links the exact entries in one guarded save and leaves both
transactions unreviewed. Use the register's **R** control to review each entry. The
link beside a matched payee opens an explicit unmatch preview. If the save response
is uncertain, the dialog retains the original confirmation for exact retry.
Valid pairs can involve historical closed accounts or different current budget
scopes. Review availability uses the authority's complete pair verification even
when the counterpart is outside the visible page/date filter. Imported hints and
orphan Transfer categories cannot be reviewed as complete transfers.

The budget shows **Transfer funding** when confirmed dated movements affect eligible
budget funds. Same-month cash movements within the budget cancel; cross-month and
cross-scope movements can affect available funding without becoming ordinary income
or spending. The Available to assign breakdown includes this component. Privacy
masking and whole-unit comma formatting apply to it like all other money displays.

For explicit native bulk pairing and legacy audit/repair use the
[CLI transfer workflow](../../../../docs/usage.md#reviewed-transfer-matching).
The [SDK transfer contract](../../../../docs/plugins.md#reviewed-transfer-matching)
owns eligibility, atomicity, exact retries and saved-data compatibility. No automatic
pairing, cleanup, bank synchronization or persistent future rule is created.

## Income categories

New category offers Expense or Income financial treatment. Income requires target
zero and has no expense assignments/envelope row; a parent may contain all three kinds.
Transaction pickers label Income explicitly and require an explicit review after classification.
Budget income details show explicit Income and legacy unclassified contributions;
Insights uses the same core totals. Posted eligible on-budget external Income funds
Ready to Assign once; pending, transfers, tracking and credit-card inflows do not.
Expense refunds reduce spending. No upgrade reclassifies historical transactions.
To change an existing category's treatment, use `whab BUDGET category classify
CATEGORY --type income --dry-run`, inspect the monthly impacts, then issue the guarded
command. Existing targets or any assignment rows block income conversion.

## Classification before review

WHAB 2.81 supports Expense, Income, Transfer and Opening Balance child types (`kind` in public
records, `--type` in CLI). Missing kind remains Expense. Income, Transfer and Opening Balance have
no expense target or assignment rows. Transfer is explicit account movement,
excluded from ordinary income/spending without changing account balances. Transfer
classification and review require exactly two valid reciprocal posted legs in
different same-currency accounts, with equal opposite amounts and dates within
seven days. Two existing zero entries can be explicitly paired; automatic proposals
exclude them. Closed historical accounts and different current budget scopes are
allowed without reopening or reclassification. Web pair confirmation leaves both
legs unreviewed; the CLI supports explicit review in the same bulk matching commit.

A posted, nondeleted transaction needs a valid Expense, Income or Opening Balance
child, or a complete valid Transfer pair, before explicit review. A bank hint or
unpaired Transfer category is insufficient. Unmatched and new-row category pickers
omit Transfer; valid pairs offer the optional Transfer labels and a matched empty
option. Old invalid saved classifications remain visible for inspection.
Assigning classification does not manufacture review. Removing the last eligible
classification clears review in the same native operation; explicit clear+review
then rejects the whole operation. Clearing an optional Transfer label on a valid
pair retains its classification and review eligibility. Choosing Expense, Income
or Opening Balance for a paired row requires unmatching first. Mixed batches
validate their final proposed state atomically.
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
identity is `income + openingFunding + carriedIn - assignedNextMonth - assigned`.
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

## Spending pace

In **Spending pace** and **Monthly spending**, use the month picker to set the report period. When the browser displays month fields as text, WHAB shows separate month and year menus. For example, choose **Average over a date range**, set **From** to **Sep 2025** and **Through** to **Nov 2025**, then choose **Apply**. This compares the focus month with the average of those three completed months. Both ends are inclusive. For separate comparisons, choose **Selected months** and use **Add month** for each entry.

In **Insights → Spending pace**, hover, tap or focus the chart and use the arrow keys to read each line’s cumulative amount on the same day. Use **Accounts** and **Categories** below the chart to filter every comparison. In **Categories**, check or clear a group to change all its categories. Open its arrow to choose individual categories. A dash marks a partly selected group. **Select all** and **Select none** work across the entire list, including **Uncategorized**. Choose **Apply filters** to update the chart. See the [Spending pace guide](../../insight/spending-pace/README.md).

## Transaction tags

The [register and Insights guide](../../../../docs/usage.md#transaction-tags) covers the tag picker. Use Tab to reach a cell, Enter or Space to open its dialog, Tab to reach actions and Escape to close. The tag column has a separate visibility preference. The filter URL repeats `tag` and `exclude_tag` with stable IDs and uses `untagged=1` for empty membership. The local host owns `POST /api/transaction-tags`. See the `transactions.tags.*` schemas in [operations.json](src/whab_plugin_web/operations.json). Editing tags leaves category attribution and review state intact.

## Transaction history

On a saved transaction, use the history button just before the date to see
the current payment, the original record if known, provider values retained
for overrides and the most recent editor of each recorded field. Expand an
event for identifiers and exact values.
A missing original means WHAB cannot prove the creation from the available
journal. The earliest known state may already include edits. A payment that
changed IDs when posted links to its pending history where the provider supplied
a recorded replacement.

Tab reaches History before the date editor. Press Enter or Space on the
button to open the record, then Escape to return. On the Date cell, Enter
or F2 still edits the date when allowed. Matched transfers keep History
available beside the locked date. The household Demo has no history action.

Click a session name to see all its changes in this budget. **Back** returns to
the payment. **Open in Transactions** locates the transaction in the register.
**Settings → Budget history** also searches across transactions. Open **More
filters** to combine IDs, actor, interface, account, category, payee, operation
and local timestamps. Bookmark the internal URL to reopen the search. URLs can
contain your search terms and IDs. Keep them private. Use **Snapshots and undo**
for the existing guarded actions. Sessions are read-only and have no rollback.

For acceptance use a fictional ledger with two payments in one session.
Test the register drawer with the keyboard, follow the session, inspect the
other payment, go back and close. Confirm the selected row retains focus.
Check privacy mode, light and dark themes, compact WebKit, escaped labels
and filtered Settings bookmarks. Session links stay within the current budget.
