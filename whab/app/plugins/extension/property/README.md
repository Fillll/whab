# Properties

Track homes you own in one local personal budget. Each home has a permanent
property ID and a single manual **Property → Home** account. Its current
balance is the tracked value. Purchase price, occupancy and manual estimates
have separate histories. People or external agents supply the facts. This
plugin does no address lookup, appraisal, background work or AI inference.
Source links are stored as text and never fetched.

## Start in the console

Use `whab --help`, `whab Practice --help` and `whab Practice property --help`
without a profile or a running server. The example below uses a **fresh,
fictional Sandbox** and the installed console. Keep the same home and
environment throughout. In a source checkout run from `whab/app`.

```sh
sandbox=$(mktemp -d)
practice() { .venv/bin/whab --home "$sandbox" --environment sandbox "$@"; }
practice budget create Practice
practice budget list
practice Practice plugin enable property
practice Practice plugin status
```

Only an installation operator can activate plugins through the local console.
Find `property` in the status output. If it shows `enabled: true` and
`active: false` with `restart_required: true`, pause here. Leave the
temporary CLI authority idle for several seconds without polling. Each call
resets the idle timer. If a persistent app holds the budget open, have its
operator restart it after saving the selection.

Run this once to reopen the temporary authority and check activation.

```sh
practice Practice plugin status
```

Continue only when `property` shows `active: true`. Reopening rotates the
budget revision, so read a fresh portfolio before making changes.

```sh
practice Practice property list
```

For a browser, enable Web on this budget if needed with
`practice Practice plugin enable web`. In a running Web session, enable
**Properties** in **Settings → Plugins** for the selected budget. Open
**Accounts → Properties** and choose **Add home**. Use a new manual account
or choose one unused open manual Home account with a known balance. The
currency and balance of an existing account stay unchanged. A new account
requires a unique name, currency and explicit opening balance. There is no
opening transaction. Purchase price never posts an entry.

## Read, review and save

The following shell example uses Python 3.15 to extract the revision and IDs
from the preceding JSON response. Each change has its own request ID. The
example uses USD cents, so 25000000 means USD 250,000.00. All amounts are
integers in the account's ISO currency minor units, including zero-decimal
currencies. No exchange rates or conversions are used.

```sh
field() { .venv/bin/python -c 'import json,sys,functools,operator
print(functools.reduce(operator.getitem, sys.argv[1].split("."), json.load(sys.stdin)))' "$1"; }
rev=$(practice Practice property list | field revision)
add_maple() {
  practice Practice property create --name "Maple House" --new-account "Maple Home" \
    --currency USD --opening-balance 25000000 --state OR --county Example \
    --purchase-date 2020-01-01 --purchase-price 24000000 --purchase-source "Practice contract" \
    --request-id maple-add-1 --revision "$rev" "$@"
}
add_maple --dry-run
saved=$(add_maple)
home=$(printf '%s' "$saved" | field data.property.propertyId)
account=$(printf '%s' "$saved" | field data.property.accountId)
practice Practice property search Maple
practice Practice property get "$home"
```

For an existing account, use `--account-id` from `data.availableAccounts[].id`
instead of both new-account options. This list excludes imported, closed,
unclassified, on-budget, unknown-balance and previously bound accounts.
`property list --include-archived` returns archived homes too. Totals cover
active matching records, grouped by currency with unavailable balances
counted separately. A closed, missing or reclassified account blocks ordinary
edits and valuations. Restore the original account before continuing.

```sh
rev=$(practice Practice property get "$home" | field revision)
practice Practice property period set "$home" --account-id "$account" --currency USD \
  --status owner-occupied --start 2020-02-01 --current --revision "$rev" --request-id maple-period-1
rev=$(practice Practice property get "$home" | field revision)
value_maple() {
  practice Practice property value "$home" --account-id "$account" --currency USD \
    --date 2025-01-15 --value 26250000 --author Morgan --source "Practice appraisal" \
    --link https://example.test/maple --rationale "Similar homes sold recently" \
    --revision "$rev" --request-id maple-value-1 "$@"
}
value_maple --dry-run
value_maple
practice Practice property get "$home"
```

Read the proposed home and ledger payload before submitting. The new estimate
in this example increases the Home account by USD 12,500.00. WHAB uses a
negative transaction amount to increase an asset. A decrease uses the opposite
sign. An unchanged value saves the observation without creating an entry.
These adjustments use the manual off-budget account and do not change
budget income, spending or assignments. The delta approach and its budget
invariant checks build on [@antonitto's prototype](https://github.com/Fillll/whab/pull/272)
and the [follow-up discussion](https://github.com/Fillll/whab/pull/272#issuecomment-7873667562).

## Corrections and history

- `property edit` changes supplied facts only. Use `--clear-purchase-date`,
  `--clear-parcel-id` or the other clear options to mark a fact unknown.
  The existing property and account IDs and currency are required. A different
  account cannot be substituted. Record the address, US state code, county,
  parcel ID and purchase citation when known.
- `property period set` records `owner-occupied`, `moved-out`, `available`
  (ready for rent) or `rented`. Dates are inclusive YYYY-MM-DD from 1900
  through today. Omitted dates are unknown. Only `--current` marks an
  ongoing period. End it before starting another. Known days cannot overlap.
  Use `--period-id` from `data.periods[].periodId` to replace the entire
  period, including its dates. `property period remove` removes a mistake
  from the timeline and preserves the earlier event in change history.
- `property value` always takes the full market value, as-of date, source,
  author and rationale. An optional HTTPS link must omit credentials.
  Append a correction on the latest valuation date or later. Earlier
  observations and their transaction IDs stay visible in `data.valuations`.
  The next adjustment uses the live balance, even after a separate register edit.
- `property archive` permanently makes a home read-only. It stays linked and
  inspectable. Its account remains in Accounts and keeps its own balance,
  transactions and open or closed state. Archiving does not indicate a sale.
- In the browser, open the same home to see the live account, prior valuations,
  occupancy and change history. Choose **Review change** and then **Confirm
  and save**. Use Back or Cancel to leave without submitting. Hide amounts
  masks monetary displays and editors. The household requires a matching
  budget passkey. Viewers can inspect records, editors can change them.
  No property operations are available in Demo.

## Operation documentation

The [packaged property catalog](src/whab_plugin_property/operations.json)
is the machine-readable contract for `feature` queries `list`, `get`, `preview`
and commands `create`, `edit`, `period_set`, `period_remove`, `value`, `archive`.
`whab plugin list` includes input and output schemas and examples offline.
The console translates `search` to `list` with a search term and
`--dry-run` to a read-only `preview`. Use `--help` on any nested command for
its manual. Previews never reserve IDs. CLI successes are JSON on stdout.
Invalid operations return JSON on stderr and a nonzero exit status.

The budget host checks the revision under its authority lock. Each write
supplies the same request ID in the envelope and parameters. Save the
original request until confirmed. After a lost reply, inspect the record
and retry only that exact request. After a restart, read again, check the
history and use a fresh revision with the same ID and identical parameters
for an uncertain retry. The portable receipt prevents duplicate changes.
Changed data requires a new request ID and a new review.

Records live in the plugin's portable `portfolio.json` file, bounded to
8 MiB. Disabling the plugin keeps the file. Backup and restore the entire
budget. Before creating an account or posting an adjustment, Properties
saves the proposed record and a fresh internal request ID. If the final save
is interrupted, readback checks the permanent ledger history for that exact
creation. It uses the resulting ID or keeps the previous record when the
write never happened. It never matches an account by its display name,
replays a command from a file, or changes the ledger during a read. If the
record cannot be verified, stop and restore a checked budget copy.

See the [version history](CHANGELOG.md).
