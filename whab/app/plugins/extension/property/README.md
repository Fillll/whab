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
field() { .venv/bin/python -c 'import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1].split("."):
    value = value[int(key) if isinstance(value, list) else key]
print(value)' "$1"; }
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

## Payments and evidence

WHAB 2.118 and Properties 1.1 keep payment links and project records with the
selected personal budget. They never add a payment, change a transaction's
category, memo or tags, or recalculate a bank balance. In **Accounts →
Properties**, choose a home and open **Payments & projects**. Use **Link
payment** to find a posting and review its breakdown. Expand a saved payment
to see its original date, merchant, transaction ID and lines.

Use the same `practice` and `field` helpers and the `home` and `account` IDs
from the sample above. Check `property get` if returning later. The account
ID is always the property's bound Home account. A candidate's spending
account is separate. Every example below uses a fresh fictional budget.

```sh
practice Practice property candidates --help
practice Practice property payment set --help
practice Practice property document attach --help
activity() { practice Practice property activity "$home" --account-id "$account"; }
activity
practice Practice account create "Practice Checking" --type depository \
  --subtype checking --on-budget --currency USD --agent Practice
practice Practice trnx create --account "Practice Checking" --date 2025-04-02 \
  --currency USD --amount 125000 --payee "Orchard Mortgage" --note "Maple" --agent Practice
matches=$(practice Practice property candidates "$home" --account-id "$account" --memo Maple)
printf '%s\n' "$matches"
```

Confirm the date, merchant, register, amount and available allocation. Use
`--category` or `--tag` with an exact name or ID, `--memo` with a substring,
`--address` for the recorded location in the memo or merchant, or
`--transaction-id` from `trnx list`. Filters intersect. Up to 50 matches are
returned per page. For additional pages use `--offset 50`, then 100, and so
on. Only posted same-currency entries qualify. Transfers, opening balances,
loan and property registers are excluded. WHAB uses a positive posting for
outflow and a negative posting for inflow. Enter positive allocations in
minor units. The example has a single matching posting.

```sh
tx=$(printf '%s' "$matches" | field data.matches.0.transactionId)
rev=$(activity | field revision)
allocate() {
  practice Practice property payment set "$home" --account-id "$account" \
    --currency USD --transaction-id "$tx" --amount 125000 --review confirmed \
    --line principal=47000 --line extra-principal=8000 --line interest=50000 \
    --line escrow=18000 --line fees=2000 --revision "$rev" --request-id maple-payment-1 "$@"
}
preview=$(allocate --dry-run)
printf '%s\n' "$preview"
```

Read the proposed allocation and `data.review.transaction`. Continue only
after checking the posting and all five parts. If the authority went idle,
read the new revision and preview again. An enrollment, provider connection
or scan is unnecessary for this fictional local example.

```sh
confirmation=$(printf '%s' "$preview" | field data.review.confirm)
saved=$(allocate --confirm "$confirmation")
payment=$(printf '%s' "$saved" | field data.property.payments.0.paymentId)
activity
```

The five lines total USD 1,250.00 and principal reduction is USD 550.00.
Use `mortgage set` with `--mortgage-id` from `data.mortgages` to link a
same-currency mortgage, or `--clear` to remove the link. A mortgage belongs
to one home. Current equity uses actual balances. When either balance is
unavailable, equity is unknown. Recorded principal does not reduce the
reported loan balance a second time.

### Corrections, projects and escrow

- An allocation can cover part of a transaction. Combined allocations across
  homes and projects may not exceed its absolute amount. Use one payment
  per transaction, home and project. Repeat `--line KIND=AMOUNT` to itemize
  a breakdown, or include detail such as `--line 'closing=30000:Title fees'`.
  The breakdown must reconcile exactly. Record rent and rent refunds with
  `rent` and no project. For a refund, choose the opposite posting, the
  original project if applicable and `--refund-of` from activity. Refunds
  cannot exceed the original amounts by kind. A payment with existing refunds
  cannot itself become a refund. Correct its dependent links first.
- Use `project set` for `repair`, `maintenance`, `appliance`, `improvement`,
  `closing`, `hoa` or `hoa-special`. Include the start date, review status,
  known cost, in-service date and evidence source. Supply its `projectId`
  on each related payment. Net paid sums linked payments less refunds.
  Documented cost is independent and never added again.
- For actual direct tax or insurance payments, use a payment line of
  `county-tax` or `insurance` with payee, period, unique bill or installment
  reference and source. Use `disbursement set` only for actual payments from
  escrow. The cash view already includes deposits to escrow. Payouts count
  toward actual bills without another register outflow. Use each reference
  once per home. Each installment needs its own reference.
- For an edit, run the same `set` command with the ID from `activity` and
  the full corrected fields. Use `remove` with the ID for an incorrect link.
  Remove dependent evidence, refund links and project allocations first.
  Each edit keeps earlier details in history. An altered or missing underlying
  posting flags the link for review and excludes it from totals. Reconcile
  or unlink it before relying on the report.

```sh
rev=$(activity | field revision)
practice Practice property project set "$home" --account-id "$account" --currency USD \
  --name "Orchard kitchen" --kind repair --date 2025-03-01 --cost 170000 \
  --in-service 2025-04-01 --review confirmed --source "Practice estimate" \
  --revision "$rev" --request-id kitchen-1
rev=$(activity | field revision)
practice Practice property disbursement set "$home" --account-id "$account" \
  --currency USD --kind county-tax --amount 9100 --date 2025-03-15 --period 2025 \
  --payee "Example County" --source "Practice statement" --reference Tax-A \
  --revision "$rev" --request-id tax-a
activity
```

### Private PDFs

Choose **Attach PDF** in the same home, then choose the record and document
type. CLI users supply a local PDF up to 5 MiB with `--file` or pipe it to
`--file -`. The example assumes a fictional `statement.pdf` in the current
directory. Each file has a permanent document ID. Several PDFs may be
attached to one record. Identical content on that record is rejected.

```sh
rev=$(activity | field revision)
practice Practice property document attach "$home" --account-id "$account" \
  --currency USD --target payment --target-id "$payment" --kind mortgage \
  --file ./statement.pdf --revision "$rev" --request-id statement-1
documents=$(practice Practice property document list "$home" --account-id "$account")
doc=$(printf '%s' "$documents" | field data.documents.0.documentId)
practice Practice property document download "$home" --account-id "$account" \
  --document-id "$doc" --output ./statement-copy.pdf
```

For a direct CLI that runs on another machine, a local path belongs to the
process that runs WHAB. Use `--file -` with binary stdin and `--output -`
with noninteractive stdout to transfer files through the caller. Only the
verified PDF is written to stdout in this mode. A terminal is refused.
All other successful commands return JSON. Keep PDF streams out of transcripts,
debugging tools and logs. Never combine stderr with stdout. For example,
run this in the caller's shell with a new private directory.

```sh
(
  umask 077
  set -C
  private_dir=$(mktemp -d) || exit 1
  practice Practice property document download "$home" --account-id "$account" \
    --document-id "$doc" --output - > "$private_dir/statement.pdf" || exit 1
  printf 'Saved under %s\n' "$private_dir"
)
```

Check the exit status before opening the file. Discard any partial file on
failure. Use a fresh destination for a retry. The default standalone path
mode creates a private file exclusively on the machine running WHAB.
Upload a different invoice to the same payment with a fresh request ID.

```sh
rev=$(activity | field revision)
practice Practice property document attach "$home" --account-id "$account" \
  --currency USD --target payment --target-id "$payment" --kind invoice \
  --file - --revision "$rev" --request-id invoice-1 < ./invoice.pdf
```

Targets are `property` with the home ID or `payment`, `project` and
`disbursement` with the corresponding saved ID. Types include mortgage and
escrow statements, Form 1098, county bills and receipts, insurance, closing
statements and invoices. Downloads refuse to overwrite an existing file.
`document unlink` requires the document ID, Home account, currency, revision
and request ID. It removes the file from the current budget and keeps event
metadata. Older backups can still contain the original PDF.

Only readers of this budget can download its files. Changes require edit
permission. The local binary adapter exposes `upload` and `download` through
the scoped feature adapter. The CLI uses the authenticated budget-local
`/api/local/v1/property/evidence` endpoint and Web uses
`/api/property/evidence`. PUT sends bounded PDF bytes with a base64 JSON
`X-WHAB-Property` header. See the `document_upload` and `document_download`
schemas in the catalog. The service checks the file type, size, scope and
digest. Raw bytes stay out of ordinary queries, history, command receipts
and URLs. The file lives under the plugin's `evidence/` namespace in the
portable budget. Interrupted saves reconcile by document ID and digest.
The portable budget's overall size and file-count limits still apply.
WHAB does no document text extraction, OCR or external upload.

## Annual reports and sale scenarios

WHAB 2.119 and Properties 1.2 add **Annual portfolio** in **Accounts →
Properties** and **Annual report** inside each home. Choose a year and open
a home to see linked cash, current equity, the reviewed rental result and
gain basis. Open a transaction, project or escrow payout for the underlying
record and private PDF links. **Add worksheet** or **Edit worksheet** saves
reviewed assumptions for this home and year. Use **Review change**, then
**Confirm and save**. **Sale scenario** is a calculator. Closing the page
discards the inputs. There is no automatic filing, online lookup or posting.

Use `whab Practice property …` or `whab BUDGET Practice property …`. The
latter explicitly identifies Practice as a budget name. The two forms also
accept its permanent ID. The following commands continue the fictional
Sandbox walkthrough with the same `practice`, `field`, `home` and `account`.
For other homes copy `propertyId` and its own `accountId` from
`property list --include-archived`. A report year is a calendar year from
1900 to 2100. A property reader can repeat these read-only requests.

```sh
practice Practice property report --help
practice BUDGET Practice property worksheet set --help
practice Practice property sale --help
practice Practice property export --help
practice Practice property portfolio --year 2025
annual() { practice Practice property report "$home" --account-id "$account" --year=2025; }
annual
```

The portfolio includes archived homes for historical review. It excludes
purchases after the year and keeps homes with missing purchase dates visible.
One unknown value makes that metric unknown for its whole currency group.
Current balances use the linked accounts today. They are separate from
calendar-year payments. Annual cash uses the posting date and signed
allocation amount, including refunds, deposits to escrow and principal.
A later change to a linked posting flags it for reconciliation. The report
omits those links from cash until corrected. Actual bills use their payment
date, including escrow payouts. Open a linked payment to check any saved
payee, covered period, reference and source.

Occupancy counts use only recorded days. A missing endpoint makes the counts
unknown if the period could overlap the year or the sale's five-year window.
A period known to fall entirely outside that window leaves the counts intact.
Later rental use does not prompt a conversion review for an earlier year.
Check conversion details for prior rental use, an unknown rental start or
conversion values already entered on the worksheet.

### Review a worksheet

Only budget editors can change a worksheet. A year has one complete set
of assumptions. Read it first. Saving replaces that year's inputs, and
omitted fields become unknown. Enter an explicit zero only after review.
Use the standard revision and request ID rules below. A preview returns
the proposed report in `data.review`. A save returns the updated property
and preserves prior events. `worksheet remove` accepts the same home,
account, currency, year, revision and request ID guards without the
assumptions. It clears just that worksheet. Archived homes are read-only.
Before correcting the purchase date or price, correct or remove any worksheet
that would precede acquisition, place conversion or a selected improvement
before purchase, or assign more to land than the corrected price.

The fictional Maple example assumes no rental use and no qualifying
improvements. Money is in USD cents. Rates use basis points in the CLI,
so 1500 is 15%. The browser accepts percentages.

```sh
rev=$(annual | field revision)
maple_year() {
  practice Practice property worksheet set "$home" --account-id "$account" \
    --currency USD --year 2025 --source "Practice closing costs and tax review" \
    --land 5000000 --closing-costs 500000 --no-improvements \
    --rental-income 0 --rental-expenses 0 --carryover 0 \
    --building-depreciation 0 --appliance-depreciation 0 \
    --depreciation-allowed 0 --depreciation-allowable 0 \
    --filing-status single --taxable-income 8000000 \
    --gain-rate 1500 --depreciation-rate 2500 --state-rate 500 \
    --revision "$rev" --request-id maple-2025-review-1 "$@"
}
maple_year --dry-run
```

Read the proposed effects. If the budget revision has changed, read
`annual` again, refresh `rev` and repeat the preview before saving.

```sh
maple_year
annual
```

For a rental, keep the actual occupancy timeline with `property period`.
Record the date ready for rent with `--conversion-date`, whole-property
fair value with `--conversion-value`, its land with `--conversion-land`
and the documented adjusted building basis at conversion with
`--conversion-building-basis`. The initial depreciable building amount
uses the lower of that adjusted building basis and fair value less land.
For instance, a fictional building with a USD 190,000 adjusted basis and
USD 210,000 whole value including USD 40,000 land starts at USD 170,000.
This calculation does not replace the acquisition basis used for gain.

- Check linked rent and potential deductions against records, dates, personal
  use and actual bills. The review subtotal includes interest, ordinary HOA,
  repairs, maintenance, county taxes and insurance. It never determines
  deductibility. Supply the reviewed rental income and deductible expenses
  **before** depreciation. The rental result subtracts those expenses and
  the year's building and appliance depreciation. A prior suspended loss
  is shown separately. The calculation never assumes a wage offset.
- Allocate purchase price between land and building. Enter only eligible
  acquisition costs outside the purchase price. Review financing costs,
  special assessments and other adjustments separately. An appliance,
  ordinary repair or generic closing payment never increases basis by itself.
- Use `property activity` to find `projectId`. Repeat `--improvement ID` for
  each documented capital improvement still in service. Each must have
  confirmed status, cost, an in-service date from purchase through year end
  and a source or PDF. Earlier projects stay in history. If a correction
  makes a selected project ineligible, basis and gain remain unknown until
  you correct the project or review the worksheet.
  Review each cost net of reimbursements and avoid counting the same cost
  twice. Only project cost enters basis. Linked payments remain cash.
  Use `--no-improvements` for a confirmed empty set. Omitting both choices
  leaves the total unknown. Recheck affected worksheets after corrections.
- For the straight-line model, enter cumulative real estate depreciation
  allowed and allowable through the calculation date. Use tax-benefit
  adjusted allowed amounts from your preparer. WHAB reduces gain basis by
  the greater amount. Keep appliance depreciation separate. Missing or
  inconsistent figures need review. WHAB does not generate a depreciation
  schedule or compute passive loss, at-risk or mixed-use limitations.

### Model a possible sale

```sh
practice BUDGET Practice property sale "$home" --account-id "$account" \
  --year=2025 --sale-date 2025-10-20 --price 37000000 \
  --selling-costs 2000000 --payoff 10000000 --relief full --nonqualified-gain 0
```

For this example, USD 370,000 less USD 20,000 selling costs produces
USD 350,000 realized. After paying off USD 100,000, cash before tax is
USD 250,000. Adjusted basis is USD 245,000, leaving USD 105,000 gain.
The full exclusion assumption can shelter that gain. Repeating with
`--relief none` and omitting `--nonqualified-gain` gives the same cash and
gain with no exclusion. Omit `--relief` if eligibility is unknown.

The model covers a single long-held US home in USD purchased after May 6,
1997 with straight-line real estate depreciation. Review cumulative
depreciation and improvements through the proposed closing. Selling costs
exclude the loan payoff. Enter payoff separately, even when zero. A negative
gain comparison does not determine a deductible loss. Converted-property
loss basis, accelerated recapture, personal property, short holdings,
partial exclusions and special ownership situations require separate review.

`full` means the user confirms all full exclusion tests, including prior
sales, qualifying use and both spouses' requirements for a joint return.
WHAB checks the recorded ownership date and 730 recorded qualifying
residence days in the preceding five years. It reserves the gain linked
to depreciation, then takes the reviewed gain allocated to nonqualified
use out of the remaining eligible amount. Enter that allocation explicitly,
including zero if confirmed. The modeled exclusion is capped at USD 250,000
or USD 500,000 for an eligible joint return. Unknown or unsupported cases
leave affected fields blank or null.

Effective federal rates apply separately to the remaining long-term gain
and the unrecaptured real estate amount. Rates are assumptions supplied by
the user, with a maximum modeled 20% and 25% respectively. Each component
rounds to the nearest minor unit, half up. The optional state estimate
assumes the same taxable gain and an explicit effective rate. State and
county come from the home record. Filing status and pre-sale taxable income
are supplied for review. WHAB does not calculate brackets, surtaxes,
state-specific adjustments, tax on ordinary recapture or filing liability.

### Private accountant export

Choose **Export for accountant · JSON** on a home report or the annual
portfolio. This download requires editing access in the household browser.
The trusted CLI returns a JSON packet on standard output without a host
file path. Use one exact home and account or `--portfolio` alone. Mixed and
incomplete choices fail. Treat the output as private. Use a trusted local
destination and keep it out of transcripts and logs.

```sh
(
  umask 077
  set -C
  out=$(mktemp -d) || exit 1
  practice Practice property export "$home" --account-id "$account" \
    --year 2025 > "$out/home.json" || exit 1
  practice BUDGET Practice property export --portfolio --year=2025 \
    > "$out/portfolio.json" || exit 1
  printf 'Saved under %s\n' "$out"
)
```

Check the exit status before using an export. Discard partial files.
`data.format` is `whab-property-annual-v1`. `data.properties` contains
the reports, transaction and project references, evidence metadata,
review notes and saved inputs. `data.totals` stays grouped by currency.
To include an actual PDF, use the report's document, property and account
IDs with `property document download` separately. The export contains no
file bytes or unsaved sale scenario. Nothing is sent to an accountant.

### Rule references and limits

The versioned US planning model v1 uses the IRS 2025 publications. In other
years these are explicit planning assumptions. Verify applicable law
and personal facts with a qualified tax professional before relying on them.

- [IRS Publication 527](https://www.irs.gov/publications/p527) covers rental expenses, conversion, available dates, land and asset treatment.
- [IRS Publication 551](https://www.irs.gov/publications/p551) explains basis adjustments for improvements and depreciation.
- [IRS Publication 925](https://www.irs.gov/publications/p925) describes passive losses, limits and carryovers.
- [IRS Publication 523](https://www.irs.gov/publications/p523) covers proceeds, selling costs, qualified home use, exclusions, nonqualified gain and depreciation.
- [IRS Publication 544](https://www.irs.gov/publications/p544) covers the separate loss basis on converted property.
- [IRS Topic 409](https://www.irs.gov/taxtopics/tc409) explains long-term gain rates and unrecaptured section 1250 gain.

## Operation documentation

The [packaged property catalog](src/whab_plugin_property/operations.json)
is the machine-readable contract for `feature` queries `list`, `get`, `preview`
and `activity`, `candidates`, `documents`, `report`, `portfolio`, `export` and `sale`,
plus commands for facts, periods, valuations, linked activity, private PDFs
and annual worksheet replacement or removal.
`whab plugin list` includes input and output schemas and examples offline.
The console translates `search` to `list` with a search term and
`--dry-run` to a read-only `preview`. Use `--help` on any nested command for
its manual. Previews never reserve IDs. CLI successes are JSON on stdout except for the explicit PDF stream.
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
