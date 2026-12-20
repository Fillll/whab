# Local setup and usage

Detailed operating guidance for WHAB. Start with the [quick start](../app/README.md#run-locally); see the [architecture](architecture.md) and [plugin API](plugins.md) for implementation contracts.

## Contents

- [Runtime setup](#runtime-setup)
- [Local HTTPS](#local-https)
- [Budget addresses](#budget-addresses)
- [Portable budgets](#portable-budgets)
- [Settings and plugin manager](#settings-and-plugin-manager)
- [Connect Plaid Sandbox](#connect-plaid-sandbox)
- [Importing and data handling](#importing-and-data-handling)
- [Manual historical registers](#manual-historical-registers)
- [Budget scope](#budget-scope)
- [Insights reports](#insights-reports)
- [Monthly spending](#monthly-spending)
- [Local access and private files](#local-access-and-private-files)
- [Official references](#official-references)

## Runtime setup

Run the commands below from the application directory (`whab/app/`).

Requires **Python 3.15.x**. Other Python minor versions are unsupported and rejected by package installation. For development, use an editable source install as shown below. The source installer installs the host and the [supported plugin set](../app/plugins/README.md#supported-plugins) together. Templates and static assets belong to their owning plugin wheels. When compatible host/plugin wheels are available in the chosen package index or local wheelhouse, `pip install 'whab[bundled]'` selects the same set; a wheel deployment must also provision the private runtime configuration and valid TLS certificate/key described below. Use the [development runbook](development.md) for disposable runtimes, iteration checks and verification of the running installation.

```sh
python3.15 -m venv .venv
.venv/bin/python scripts/install.py --dev
.venv/bin/python scripts/setup.py
.venv/bin/python -m whab
```

When upgrading from an older Python version, stop WHAB and recreate `.venv` with Python 3.15.x, then reinstall the app and any additional plugins. Preserve the existing runtime home, including `.env`, `data/`, `budgets/` and `tls/`, with its token encryption key and credentials.

After [trusting the local CA](#local-https), open https://127.0.0.1:5173. **Demo Budget** contains fictional data. Open **My Budget** for your own accounts. A manual account works immediately without Plaid.

The setup script uses `WHAB_HOME` when set, otherwise the application directory (`whab/app/`). It creates a private `.env` and random 32-byte token encryption key when the file is missing, plus local TLS material when not already present. It preserves existing credentials and encryption keys, and migrates the earlier local API port to 5173. After changing `.env`, restart the server. For new source setups, launching from `whab/app/` uses that directory's `.env` and `data/`. Existing checkouts retain their ignored files under the previous `whab/` location; set `WHAB_HOME` to that directory's absolute path before setup or launch, and [recreate the development environment](../README.md#existing-development-checkouts). To reuse runtime files kept elsewhere, including an older checkout root, set `WHAB_HOME` to the absolute directory containing those files before launching; the default is the working directory. Keep an existing runtime home and encryption key together when upgrading. Code and installed assets never determine the data location. `WHAB_ENV` selects `sandbox` or `production`; existing `PLAID_ENV` remains the fallback for upgrades. Use `.venv/bin/python -m whab --reload` while developing, or `--port 5174` to choose another local port.

For the original local workspace and initial `--create` CLI budget, `WHAB_STORAGE=sqlite` is the default storage plugin. An opened portable budget instead uses its manifest's storage selection; changing `WHAB_STORAGE` does not change that budget. Settings’ **Create new budget** action creates SQLite budgets. SQLite is embedded: there is no database server to install, and its plugin opens or creates the database under the runtime home. A single existing `data/*-{environment}.sqlite` file is reopened in place; a noncanonical filename requires base-schema validation. With no matching file, the plugin creates `data/whab-{environment}.sqlite`. Multiple matches fail safely, even if one has the canonical filename. Saved budgets and encrypted Plaid tokens remain supported; keep the same home and encryption key when upgrading. One primary storage backend is required, including when optional bank/report plugins are disabled. Portable budgets can save additional copies without creating separate ledgers. Selecting another installed storage plugin does not copy or migrate existing SQLite data automatically; configure the chosen backend's data location deliberately.

The GitHub repository is [Fillll/whab](https://github.com/Fillll/whab), and the Python package and launch command are only `whab`. Use `python -m whab` in launch commands. Browser OAuth session keys use `whab`, so finish any in-progress Plaid Link flow before upgrading. New Link tokens use `whab-local-household`; saved connected Items and their encrypted tokens remain unchanged. The local checkout path can remain unchanged.

## Local HTTPS

WHAB 2.0 requires HTTPS for every request, including localhost pages, APIs and bank webhooks. The launcher binds `127.0.0.1` with native TLS and refuses missing, invalid, expired or mismatched certificates/keys. There is no HTTP fallback or redirect, and forwarded proxy headers cannot turn a plaintext request into an accepted HTTPS request. Update bookmarks, local API clients and Plaid redirect configuration from earlier HTTP installations.

`scripts/setup.py` creates a local certificate authority (CA) in `tls/ca.crt` and its private key in `tls/ca.key` under the runtime home. It then creates `tls/server.crt` and `tls/server.key` for `localhost` and `127.0.0.1`. The CA lasts ten years and the server certificate lasts about one year. Setup preserves existing valid files and prints the CA fingerprint and trust instructions. **It never modifies OS or browser trust.**

Starting with WHAB 2.116.1, newly generated CAs include critical name constraints. Clients that enforce these constraints on a trusted root reject server certificates outside the `localhost` DNS subtree and the single IP address `127.0.0.1`. The DNS subtree includes subdomains of `localhost`. Enforcement [depends on the client](https://www.rfc-editor.org/rfc/rfc5280.html#section-6.2). The constraints do not prevent the private key from signing certificates. Keep it private even on a trusted device.

Trust the public CA certificate yourself before using the browser. On macOS, import that runtime home's `tls/ca.crt` into your login keychain with Keychain Access, open the imported certificate, expand **Trust**, and set its SSL trust to **Always Trust**. Confirm the fingerprint matches the setup output and restart the browser. On other systems, import that public CA into the OS/browser's trusted certificate-authority store; browsers with a separate store need their own import. Do not import or distribute `ca.key` or `server.key`, and do not bypass certificate errors.

A command-line client can trust only this CA for an individual request without changing OS trust:

```sh
curl --cacert /absolute/path/to/runtime/tls/ca.crt https://127.0.0.1:5173/api/plugins
```

To use an existing certificate, set **both** `WHAB_TLS_CERT_FILE` and `WHAB_TLS_KEY_FILE`. Absolute paths are accepted; relative paths resolve under `WHAB_HOME` or the launch directory. Without overrides the defaults are `tls/server.crt` and `tls/server.key`. The certificate must cover the hostname used by the client and chain to a CA that client trusts. Keep the private key readable only by its owner. A remote client additionally needs a certificate trusted for its configured HTTPS server origin; the generated localhost certificate does not cover a public hostname.

### Replace a generated local CA

Upgrades preserve existing CAs, including older ones without name constraints. Renewing only the server certificate reuses the same CA. These optional steps apply only to WHAB's generated local files. Leave custom certificates and the separate [household HTTPS](household-https.md) certificate alone.

1. Confirm the absolute `WHAB_HOME` and that its original `.env` and token encryption key are present. Record the SHA-256 fingerprint of the old `tls/ca.crt` so you can distinguish it from other CAs named **WHAB local device CA**.
2. Pause scheduled jobs, launchers and automatic restarts for every environment using that home. Stop WHAB and wait for all workers to exit. Keep CLI clients closed while replacing files. A scheduled job or CLI request can start a temporary host.
3. Keep a protected backup. Move only `ca.crt`, `ca.key`, `server.crt` and `server.key` from that home's `tls/` to a private directory outside the checkout. Keep the four files together. Leave `.env` in place.
4. From the updated `whab/app/` directory, run `.venv/bin/python scripts/setup.py` as the runtime owner with the same explicit `WHAB_HOME`. Verify the new CA fingerprint against the setup output. Remove the old trust entry by fingerprint wherever you imported it. If needed, trust the new public CA as described above and refresh any separate CA copies used by CLI profiles.
5. Start the normal WHAB service once. Startup can run due jobs. Check the local HTTPS connection using the new CA and the configured port, then verify the browsers and clients you use. Resume the original schedule and automatic restarts only after those checks pass. Refresh the protected backup and retire the old keys securely.

If verification fails, keep scheduled jobs paused and stop WHAB before changing files. Remove any new trust entry. If the previous certificates remain valid and the keys are uncompromised, restore the four original files together and restore the previous client trust settings. Otherwise keep WHAB stopped until a new certificate is verified.

## Budget addresses

The Accounts page is `/budgets/BUDGET/accounts`, with no month or currency suffix.
It lists all account currencies. Older Accounts bookmarks still work and adopt
the shorter address; transactions and budgets retain their own date/currency scope.

Browser addresses identify the saved budget and selected view:

```text
/budgets/<budget-slug>/<page>/<month>/<currency>
/budgets/<budget-slug>/transactions/<month>
/budgets/<budget-slug>/<account-slug>/transactions/<month>
/budgets/<budget-slug>/accounts
```

USD Transactions addresses omit the currency suffix; absence means USD. Non-USD registers keep an explicit suffix (for example `/eur`), and dated Budget, Insights and Subscriptions pages retain their currency suffix. Accounts omits both month and currency. Existing `/usd` transaction bookmarks remain supported and the browser replaces them with the shorter address. Every segment is lowercase, including an explicit currency code. Visible budget names and ISO currency labels keep their ordinary capitalization. API payloads and stored currencies continue to use uppercase ISO codes such as `USD`; lowercase is the browser address policy.

| View | Address |
| --- | --- |
| Original budget, current month | `/budgets/my-budget/budget/current-month/usd` |
| Original budget, current register | `/budgets/my-budget/transactions/current-month` |
| Original budget, fixed month | `/budgets/my-budget/transactions/2026-10/eur` |
| Fictional sample budget | `/budgets/demo/accounts` |
| Named budget | `/budgets/family-budget/budget/current-month/usd` |
| Account register | `/budgets/family-budget/daily-checking/transactions/current-month?all_dates=true` |

Budget and account names produce readable lowercase aliases. Accented Latin names are normalized, Cyrillic names are transliterated, and punctuation becomes hyphens. Duplicate names get short numeric suffixes; IDs provide a fallback when a name cannot produce a slug. The permanent IDs remain financial identities. The device-local `WHAB_HOME/budgets/routes-<environment>.json` registry retains previous aliases so a rename does not break bookmarks or let a duplicate name capture them. That registry is separate from portable `.whab` files. Legacy UUID budget addresses, the original budget's `home` alias, and `?account=<id>` links remain supported. The browser replaces them with the readable address without loading the page again.

`demo` identifies one separate **Demo Budget** backed by the startup runtime's fictional data. There is no `personal` or workspace segment, and choosing demo does not select a second dataset inside each real budget. The page is `budget`, `transactions`, `insights` or `accounts`.

`current-month` resolves to the current calendar month whenever the page loads. A bookmark with it follows the calendar; `2026-10` remains October 2026. On the Budget page the month is the first of the one to five displayed months (three by default). Page and currency changes retain `current-month`; moving the month arrows selects an explicit month. Optional view selections, such as a category, may remain query parameters.

The clean root address `/` opens the initial demo view or the selected saved budget. When launched with `--budget` or `WHAB_BUDGET`, it opens that budget's readable address even without a browser selection cookie. That launch starts the selected portable runtime; it does not also open the original local budget at `home`. Its one Demo Budget uses the startup runtime's sample data. Old `/?page=...&workspace=...&month=...&currency=...` view addresses are no longer supported and are not redirected. Use the canonical address shown in the browser for bookmarks. Plaid's OAuth continuation parameter remains supported for an in-progress connection.

Each open tab resolves its address to one permanent budget ID; API calls, plugin assets and downloads retain that ID scope. Switching a budget in another tab does not retarget its financial operations. Existing unscoped local API integrations remain available with their documented session and workspace behavior.

On the [household HTTPS listener](household-https.md#optional-household-name),
the optional `display_name` sets the label and readable address for the one
configured budget. For example, **Garden** opens Accounts at
`/budgets/garden/accounts`. Existing UUID or `home` bookmarks keep working.
Local budget names and the saved ledger are unchanged.

## Portable budgets

A `.whab` file is a portable container with a required plugin manifest and plugin-owned data. A local SQLite budget includes its database. Remote storage contributes its connection information alongside the manifest and saved plugin state, leaving financial records on the server; opening or saving that connection does not automatically download a financial snapshot. Plugin code is installed in WHAB, outside the container.

In the private owner interface, open **Settings → Budgets → Open budget** to see the current budget first, followed by the other saved budgets and the fictional **Demo budget**. When a saved file opens at startup, an existing original local ledger is also available as **My budget**. Browsing the list does not create a new ledger. Opening another budget changes this browser’s selection and leaves the shared startup budget alone. The signed-out household site has no installation list or plugin controls. Select a row and choose the red **Open selected budget** action, entering its password if required. Exactly one row is marked **Current budget**. Each row has a separate **Download** button that leaves the current selection unchanged. A demo download contains only fictional records and has a fresh identity when opened. The shared host remembers created/opened budgets in `WHAB_HOME/budgets/index-<environment>.json`; budgets do not discover one another. Each portable budget has its own storage and plugin context within that host.

Below the list, **Create new budget** contains **New budget name** and a red **Create budget** button. It creates an isolated SQLite budget and opens its dataset. **Add budget** follows another separator with a file chooser, an optional password and **Add as a separate budget**. Its red **Add budget** button adds the file to the list and opens it. All three red actions leave Settings after success; errors keep the dialog open.

The Budgets screen adds `.whab` files under **Add budget**. If a file's remote access credential is password-protected, enter the **Budget password** before adding it. A conflicting revision can be preserved using **Add as a separate budget**: the contents get a new budget identity without overwriting or merging the existing budget. Each row’s **Download** exports that budget with credentials kept on this device. Additional export and saved-copy controls appear under **Saved copies and export options** below creation and adding.

The container remembers its selected plugins, primary storage, settings and saved plugin data. Missing optional packages are reported without blocking opening, and their data stays preserved; required storage and the selected installation UI must be installed and compatible. Disabled or unavailable plugins’ payload files are retained. Version 2 uses namespaced files such as `plugins/sqlite/budget.sqlite` and `plugins/client/connection.json`; existing version 1 manifest/ledger JSON bundles remain supported. Installing missing plugin packages is a separate step.

To transfer a remote access credential, expand **Saved copies and export options**, use the additional export form, select **Include remote access credential**, enter a password, then choose **Export budget**. Use a password of 12–1,024 characters; the recipient enters it when opening or switching to that file. This option protects the remote credential; it does not encrypt all financial/plugin data in the container. Bank-provider tokens and token encryption keys are never carried. Without this option, configure credentials on the destination device and approve the matching remote URL and budget identity.

Open a container from the command line:

```sh
.venv/bin/python -m whab --budget /absolute/path/Household.whab
```

`WHAB_BUDGET` is the equivalent environment setting. Use `--create Household` with a new `--budget` path to create a budget named Household. Add `--copy /absolute/path/Backup.whab` for another saved copy. To unlock a password-protected remote credential, set a private environment variable and pass its name with `--budget-password-env VARIABLE_NAME`; the password itself stays out of command arguments.

Multiple destinations are copies of the same container. Successful saves are retained when another destination is unavailable; the status shows pending copies. In Settings, enter a **Saved copy name** and an absolute **Save location on this device**, then choose **Add saved copy**. Use **Save copies** to retry pending destinations after restoring access. Local financial data remains private even when the container contains no credentials, so store its copies accordingly.

## Private access from a trusted browser

Sign in at the household root with the passkey for one budget. The startup budget and read-only Demo each need their own key. Old multi-budget passkeys and browser sessions require new enrollment. For first setup, the installation owner issues a private one-time code in local **Settings → People** or from a private terminal. Choose **Set up with a code**, create the passkey and verify it. Use **Settings → Access → Switch budget** to sign out and select another key. Only an owner key for the open real budget can change its plugin selection. See [setup, operator commands and recovery](household-https.md#private-access-with-passkeys).

## Settings and plugin manager

Settings opens one window. Budgets, Plugins, plugin settings and About replace its visible section in place. Use Back to return to the previous section; Close, Escape or the backdrop closes the whole Settings window. Reopening starts at Settings.

Open the sidebar gear to use the Settings window. Its navigation provides **Budgets**, **Appearance**, **Plugins**, **Budget history**, and **About**; it opens at Plugins. Choose **Appearance** for browser-local Light or Dark. **Budgets → Open budget** shows the current budget in a unified list of saved budgets and **Demo budget**. Select a row and choose **Open selected budget**, or download any row without switching. **Create new budget** and **Add budget** follow in dedicated sections. Switching budgets keeps the page and month, loads that budget’s default currency, and clears the previous category selection. Budget selection lives in Settings on desktop and mobile. The top bar shows the budget name.

Open **Settings → Plugins** and check the budget name above the list. Search by name, description or plugin ID. Each row shows what the plugin does and its current state. Demo is read-only for plugin selection. Categories and plugin names are alphabetical, with separate category headings. Teaching example plugins are hidden from Settings, including Plugin Settings; use the [developer setup](plugins.md#install-the-working-example) to activate or remove them. Saving other choices preserves valid existing example selections. **All categories** is the default view; choose a category to narrow the list. Optional feature rows have a selection checkbox and **Settings**, which opens that plugin’s details and available controls. CLI is an installed management tool with no budget toggle. Primary storage is required and cannot be disabled. Visual interfaces, including Web, are optional; use their **Settings → Visual interface** controls to preview and apply a headless selection that disables browser views while preserving CLI access. Inactive plugins show enable/restart guidance without executing their settings hooks. Plugins without custom controls still have a details page. Use the switch to enable or disable an optional plugin. The status shows unsaved choices, even after filtering the list. Enable any required dependencies explicitly, or switch the dependent plugin off. For supported changes, choose **Review changes** and then **Apply reviewed change**. Choose **Save selection for restart** to save without applying live. Restart-only changes such as manual Subscriptions take effect when WHAB next starts. The saved status tells you which plugins will change. Select the installation's interface through `WHAB_UI` and the original workspace's storage through `WHAB_STORAGE`; existing portable budgets use the storage in their manifest, and Settings creates new SQLite budgets. Storage is required, and an empty `WHAB_UI` runs headlessly.

For a portable budget, saving updates its plugin manifest and preserves disabled plugins’ settings and saved state. Other budgets keep their own selections. The original local workspace retains its private runtime-home `plugins.json`; its validated optional selection takes precedence over `WHAB_PLUGINS` on the next start, with the environment setting used when no saved selection exists. Save loads and validates the selected descriptors without running their factories or hooks, then writes the file atomically. Plugin discovery reads package metadata without loading disabled code. The manager selects already-installed packages; package installation remains a separate local step. Unavailable selected optional plugins can be unchecked before saving. Missing optional packages in a portable budget are reported while preserving their data. Missing packages in the original workspace's selected list, invalid descriptors, required storage/UI failures, and invalid or unreadable saved local settings prevent startup; repair the file, or save a replacement through Settings while WHAB is still running.

Disabling a bank plugin takes effect on restart and retains imported history and saved connections. Saving a selection does not disconnect a bank or activate new connections. Portable budget downloads include the saved feature setup. For the original local workspace, back up `plugins.json` with the runtime configuration; removing it restores the environment default.

If plugin startup fails before Settings is available, run `python -m whab --recover-plugins`
with the affected runtime home and, when applicable, its `--budget` path. The
[minimal plugin recovery page](plugin-recovery.md) inspects metadata without opening
plugin factories, supports explicit optional-plugin disabling and worker-reference
archival, and retries the full application on the same local HTTPS listener.

### YNAB import

Enable **YNAB ZIP importer**, save and restart, then open its **Settings**. Choose the ZIP, enter a budget name (the filename supplies an editable suggestion), confirm USD and **Preview import**. **Create budget and import** creates a separate budget with that name, adds it to Settings → Budgets, and opens its Accounts page for classification. Preview creates nothing; retrying a failed commit opens the same new budget. The form is available in the plugin's settings from any page, including Demo. Imported account estimates appear in the sidebar with their source explained on hover and for screen readers; Accounts management still shows **Unavailable** for the unverified balance. Those estimates do not fund the budget or contribute to net-worth totals.

### Optional bank logos

The bundled **bank-logos** plugin is disabled by default. After upgrading a source checkout, refresh local package registrations with `.venv/bin/python scripts/install.py --dev`. In **Settings → Plugins → Installed**, enable **bank-logos**, save, and restart WHAB. When active it is named **Bank logos (Icon Horse)**. Without a saved selection, `WHAB_PLUGINS=plaid,bank-logos` selects it instead. Disable it through the same manager and restart to return to the existing icons and initials.

Logos appear beside accounts in the sidebar and Accounts page. A curated list matches institution names to public website domains, including Chase, Capital One, Bank of America, Wells Fargo, Citi, Fidelity, Robinhood and other common institutions. Unknown institutions, manual accounts and fictional demo/Sandbox banks keep their existing fallback. Logos are website icons and availability or artwork can vary; they do not establish a bank connection or institution support.

Icons come from [Icon Horse](https://icon.horse/), with no API key. In an account register, open **Account settings → Account logo**, enter a domain such as `robinhood.com` (HTTPS is optional in this field), then optionally choose **Retrieve logo**. The preview checks the source before saving metadata. Full URLs are reduced to their public hostname; unusable input or missing artwork never blocks saving an account. Saving without retrieving lets the sidebar image request resolve later.

WHAB sends only the public bank domain to Icon Horse, without account names, IDs, masks, balances, transactions, credentials or tokens. The service sees WHAB's server IP and the requested domain. Browsers load images from WHAB's guarded local endpoint. Fetches use a fixed source, reject redirects and unsupported content, and cap raster images at 128 KiB. Successful images are saved **indefinitely** under `WHAB_HOME/cache/plugins/bank-logos/`, including previously saved images and across app restarts. Saved artwork is not downloaded again because of age or memory eviction. Failed requests remain in memory for five minutes before retrying. Plugin Settings reports the policy and cached count. **Flush cache** deletes saved artwork and failed requests while preserving bank website addresses and account settings. Logos download again automatically when next requested. Page rendering, startup and plugin selection never fetch logos. The plugin works independently of bank ingestion.

## Connect Plaid Sandbox

1. Open the Plaid Dashboard's **Team settings → Keys** and find your Client ID and **Sandbox** secret.
2. Add them to your local `.env` as `PLAID_CLIENT_ID` and `PLAID_SECRET`. Keep `WHAB_ENV=sandbox` and `ALLOW_LIVE_PLAID=false`.
3. Restart WHAB. Open **Settings → Plugins → Plaid → Settings → Connect account**.
4. Connect a Plaid Sandbox test institution/account. The standard test credentials are `user_good` / `pass_good` where a credential-based Sandbox institution asks for them. Sandbox OAuth institutions have their own simulated flow.
5. After Link finishes, the server exchanges the public token, saves an encrypted access token, and starts a transaction sync. Use **Sync now** again if the initial import is still loading.

Sandbox uses test data. A successful Sandbox import does not prove that our app has live access to Chase, Capital One, Robinhood, or Fidelity.

### Going live

Enable your Plaid Trial/Production access in the Dashboard and confirm institution access. On a new US/Canada Trial plan, Plaid currently permits 10 created Items; deleting an Item does not restore a slot. An Item usually corresponds to one person's login at an institution, containing one or more authorized accounts. Avoid reconnecting by creating duplicate Items; use the existing connection's **Reconnect** action instead.

When ready, use the production secret and set `WHAB_ENV=production` and `ALLOW_LIVE_PLAID=true`, then restart. The SQLite plugin keeps Sandbox and production in separate databases so test transactions cannot become live transactions through that settings change. All storage backends must preserve environment and demo/personal isolation. `PLAID_ENV` remains a fallback for existing configuration.

Desktop web OAuth can use Plaid's popup flow without a redirect URI. If a redirect is configured, register the exact URI in the Dashboard; redirects must use HTTPS in Sandbox and production. The frontend keeps the short-lived Link token and, for update mode, the existing Item ID in session storage for an OAuth return; it also stores temporary error notices there. Access tokens and the Plaid secret stay on the server. Mobile/app-to-app and a hosted family deployment need further testing and configuration.

This prototype requests **Transactions**. Investments import is the next separate integration; Robinhood and Fidelity holdings are not imported yet. Enable additional products deliberately rather than requiring all products at every institution.

## Importing and data handling

- The selected storage backend persists categories, budgets, accounts, transaction annotations, and per-Item sync cursors; SQLite is the bundled implementation.
- Plaid changes are applied atomically with the cursor after all pages are fetched. A pagination mutation restarts from the original cursor.
- When Plaid matches a pending transaction to a posted transaction, category edits, notes, and review state are preserved. Pending transactions and detected transfers are excluded from income/spending reports. Transfer detection is based on Plaid's categories and may need correction in a later reconciliation workflow.
- User category changes are kept separate from automatic category suggestions. Reviewing a transaction does not create a category override.
- Explicit agent category changes show **Agent · LABEL** beside the category. External agents opt in with the [CLI agent label](../app/plugins/interface/cli/README.md#agent-category-labels). Reviews and memos preserve it; manually assigning a category clears the old label. A label is self-declared and separate from the original import source. Existing transactions are not attributed retrospectively.
- If a bank transfer suggestion is actually a purchase, assigning a category includes it in spending. Clearing that category restores the original transfer exclusion.
- Bank balances are imported snapshots. Removed/disconnected accounts retain their records with a stale label, and stale cash is excluded from assignable money.
- Manual transactions are accepted for every existing account, including YNAB imports and bank-connected accounts. Entries retain manual provenance, and later bank refreshes preserve them while updating the provider balance snapshot. Matching manual purchases to later bank imports is not implemented.
- Initial history requests up to 730 days. Institutions may provide less. Automatic bank checks are generally one to four times daily; a local manual sync fetches changes Plaid already has and does not force a fresh bank fetch.
- Optional `PLAID_WEBHOOK_URL` must be public HTTPS. Registered webhook paths bypass localhost Host/origin checks so Plaid can reach them; Plaid's ES256 signature, timestamp, and hash of the exact body must verify before scheduling a sync. TLS encrypts transport and does not replace that provider authentication. Without a webhook endpoint, use manual sync while working locally.
- Disconnect removes the remote Item before marking the local connection disconnected. Imported transactions remain.
- **Manage** uses Link update mode for existing healthy connections; **Reconnect** repairs expired authorization. The frontend checks institution/account name/mask before exchanging a likely duplicate connection. This is a practical safeguard, not complete joint-account deduplication across different logins.
- Core supports multiple currencies with separate totals and no conversion; the bundled Plaid and YNAB importers currently accept USD only. CSV exports retain `amount_cents` for compatibility, containing integer currency minor units, and append a `currency` column. Text cells are protected against spreadsheet formula injection.

## Property records

Enable **Properties** in **Settings → Plugins** for one personal budget. Under
**Accounts → Properties** add a home, choose its manual off-budget Home account
and record an occupancy period or valuation. The [Properties guide](../app/plugins/extension/property/README.md)
covers console commands, manual values, archiving and recovery. Choose
**Payments & projects** on a home to link posted transactions, reconcile
mortgage and escrow costs, track work and attach supporting PDFs. Review
allocations before saving. No additional cash transaction is posted.
Open **Annual portfolio** to compare currency totals, or **Annual report**
on a home to review a year, save sourced assumptions and calculate a
hypothetical sale. See the [annual reporting guide](../app/plugins/extension/property/README.md#annual-reports-and-sale-scenarios)
for exclusions, missing information and private accountant exports.

## Manual historical registers

Use an empty manual register when an old account is absent from an import and its
opening balance is unknown. No bank connection or opening transaction is created:

```sh
whab "My budget" account create "Example Savings" --type depository --subtype savings --off-budget --currency USD --agent Codex --dry-run
whab "My budget" account create "Example Savings" --type depository --subtype savings --off-budget --currency USD --agent Codex
whab "My budget" account show "Example Savings"
```

Savings uses `depository`; `deposit` means a fixed-term deposit such as a CD.
Account names, including spaces and Unicode, are checked for conflicts. The
created account has a stable ID and an explicit currency. Its recorded activity
starts at zero; that is not a verified opening or current balance. Manual debits
and credits accumulate activity while the balance remains unknown and excluded
from known account totals.

Use `trnx create --help` to record a historical counterpart, then
`trnx match-transfers --help` to preview and explicitly link the two transaction
IDs. Review remains an explicit decision. Keep the original transaction's
financial fields intact. See `account create --help` for saved-result
verification and exact-request recovery after an uncertain response; never retry
an uncertain write with a fresh request ID.

## Budget scope

Choose an individual account in the sidebar to open its transaction register. The account picker shows available bank logos and lets you search names and choose several accounts before Apply. **Select all** selects every available account, including accounts hidden by the search; **Select none** clears the draft for a new selection. The picker shows the selected count and requires at least one account before Apply. The period picker offers **All** for full history, month/year presets, and **Custom dates** with inclusive start/end dates; leave a custom bound blank to keep it open. Legacy All dates bookmarks select All. The top **R** filter cycles **Needs review → Reviewed → All**. Account, period and review choices stay in the address; switching currency clears the account selection. The main **Accounts** navigation manages account classifications; bank connections are managed in the provider plugin’s settings.

Choose the funnel beside a **Transactions** heading to filter that column. For example, search Category for a group, choose **Only matches**, then find another category and choose **Add matches**. A group checkbox includes every category in the group. Use **Uncategorized** for rows with no saved category, including rows showing a suggestion. Payee works the same way with exact names. Uncheck a few names from **Select all** to include other and future payees. Choose **Select none** to start over. An empty Category or Payee selection matches no rows.

Each row must match every filtered column. Several choices within a column match any selected value. Tag exclusions take priority. Amount uses the signs shown in the register, with spending negative. Receipt filters are available when the budget supports attachments. **Clear filters** restores all dates and accounts in the current currency and keeps the sort order. Filtered addresses can contain names, memo text and amounts. Treat them as private.

Select a heading label to cycle through ascending, descending and unsorted. Select another label to add the next numbered priority. **Tags** compares each row’s alphabetized tag names, with untagged rows last in either direction at that priority.

Accounts have a core `onBudget` flag, an account `type` and an optional `subtype`. On-budget checking, savings, cash and credit accounts participate in envelope funding, income and spending. Off-budget accounts track your wider finances: brokerage investments; retirement accounts such as traditional IRA, Roth IRA and 401(k); property such as a home or vehicle; mortgages, car loans and student loans; and fixed-term deposits such as CDs. You can also track other assets or liabilities and keep a cash or credit account off budget.

Choose **Accounts → Add manual account**, select the budget scope, then the account type and detail. Enter a positive amount owed for loans and credit accounts; assets use their signed value. Record manual value changes as inflows or outflows in Transactions. Off-budget transactions remain visible and editable, but never change envelope activity or budget income/spending trends. Current known balances contribute to the Accounts page's assets, liabilities and net worth in separate groups for each currency. Stale, unavailable and imported estimates are excluded; these totals are not a holdings valuation service. Web shows signed positions consistently in Accounts and the sidebar: money owned is positive and debt is negative, while manual liability entry still accepts the positive amount owed. Already-signed YNAB estimates keep their sign and remain explicitly unverified. A card overpayment is positive and an asset overdraft is negative. Displayed liability totals are negative; raw public balance fields keep their existing storage convention. Whole-unit display rounding and privacy masking never change exact amounts.

Use **Edit classification** beside any existing account to change scope, type or detail. This applies to its whole transaction history and may leave existing allocations unfunded when money moves off budget; check Ready to assign afterward. Classification does not change balances, transactions or categories, and bank refreshes retain the saved classification. Existing cash and credit accounts keep their on-budget scope; legacy loan, investment and unclassified accounts default off budget. YNAB exports omit account types and balances, so imported accounts remain unclassified off budget with unavailable balances until classified; classification alone does not recover an authoritative balance.

Transfer-pair suggestions require explicit confirmation. Existing transaction commands can match equal and opposite posted entries between accounts with different current budget scopes; review remains explicit. Confirmed pairs retain their financial fields and expose eligible dated transfer funding separately from income and spending. Unknown or stale cash balances do not create funding. Investment holdings imports remain outside the current model.

Amounts are stored as integer currency minor units (USD cents). Choose the budget default currency in **Settings → Budgets**. Accounts lists every account in its own currency, and selecting an account opens its register in that currency. Each manual account declares its currency; new categories use the selected currency. A transaction inherits its account currency and can use only a matching child category. Cash, credit debt, rollover, trends and ready-to-assign totals are calculated separately for each currency, without exchange rates or conversion.

Categories have exactly two levels: a parent group and a child category. Create a child under a new or existing parent name. Parent headings organize the budget; only children receive targets, transactions and allocations. Existing saved category IDs and group labels are preserved.

Core formats are fixed and locale-independent: dates `YYYY-MM-DD`, monthly periods `YYYY-MM`, and USD `$1,234.56` (negative `-$1,234.56`). Other currencies use a code, such as `EUR 1,234.56`, `JPY 1,234` or `KWD 1,234.567`, with ISO minor-unit precision. The selected UI plugin can override presentation; there are no locale-format settings in core.

The bundled web interface shows three consecutive months. Each compact month card shows its month, year and Carryover choice. The overview has **Income**, **Carried in**, **Assigned for next month**, **Assigned this month** and **Available to assign**, with one amount per month. Outlined fields with a pencil are editable: the next-month set-aside and leaf category assignments. Income, carry-in, monthly totals and parent groups are read-only. Detailed Carryover (when applicable), Assigned, Activity and Available headings sit within Spending categories. Use the month strip to move the window; parent chevrons collapse categories. Settings stays at the bottom left. Earlier planning rows show dashes while historical income remains visible; at `2200-12`, fewer months appear and next-month funding is unavailable.

Expand **Where it comes from** beneath any read-only overview amount to understand that month's number. Income explains received money and opens that month's transactions. Assigned this month lists the child-category assignments. Available to assign shows its four components with addition and subtraction signs. The next-month amount you enter remains editable.

Changing an assignment saves when you leave its field or press Enter. A small status beside the field confirms the save; errors stay beside the value for correction. You can continue entering other amounts while saves finish in order. Totals update in place without reloading the page, moving your focus or closing explanations and collapsed groups. Rollover choices also update in place. Core still validates every save before the displayed totals change.

**Carried in** means previously unassigned money plus the explicit amount set aside for this month and any overall category balance released by the previous month's rollover choice. Its **Where it comes from** disclosure shows the components. With **By category**, positive and negative category balances stay only in their category Carryover columns and do not enter the top row. With **Overall balance**, their signed net enters the top carry-in. Eligible existing opening funds appear in the first budget month's carry-in. The breakdown allocates existing funds; it does not add deposits or move money between accounts.

**Available to assign = Income + Carried in - Assigned for next month - Assigned this month.** Income is the core's received income for that month; Assigned this month is the sum of new category assignments. **Assigned for next month** is an independent amount taken out of this month's pool and carried into the following month. It does not have to cover that month's category plans, and editing it never changes those plans. For example, $5,000 income plus $1,000 carry-in, less a $500 next-month set-aside and $4,500 category assignments, leaves $1,000 available. Next month receives the $500 set-aside and the $1,000 left unassigned, plus any overall rollover. Reducing the set-aside changes that breakdown; money left unassigned still carries forward. All amounts stay in their own currency. Existing saved funding amounts are retained as explicit set-asides.

Category available money equals carried-over money plus assigned money minus cleared categorized activity; categorized refunds add back to the category. Analytics retain imported historical spending.

Choose **Carryover → By category** or **Overall balance** on each month card. The displayed source month and currency control the following month's transition. By category is the default and preserves individual positive and negative category balances. Overall balance starts next month's categories at zero and adds their signed net to that month's assignable carry-in. For example, +$100 Utilities and -$50 Groceries contribute +$50 only under Overall balance; under By category they stay in their categories. This applies to savings categories such as Travel too. Changing an earlier choice recalculates later months without changing account balances, transactions or saved category assignments. The choice still saves if a later month develops a funding shortfall. A red Funding shortfall note marks each affected month; signed balances remain visible, and Available to assign’s Where it comes from disclosure explains spending and account reserves when they constrain funding further. Earlier budgets without saved choices keep category rollover. Older remote servers leave unsupported controls read-only.

The personal budget starts in its initialization month. Pre-budget imports remain available for analytics and do not create old envelope deficits. Earlier months cannot receive assignments. The demo begins earlier to demonstrate rollover.

Core reconstructs monthly opening cash and credit reserves from current account snapshots and dated transactions. Imported history is not added to snapshots again, and pending purchases do not enter category activity. The monthly overview follows the allocation formula above; later category plans do not silently reduce an earlier month's displayed pool. Separate save validation also checks actual eligible cash, positive category commitments and credit reserves, and protects affected monthly budgets. Category overspending, uncategorized outflows or unavailable balances can make the safely assignable amount lower than the displayed monthly pool; the overview explains that situation and rejected saves preserve the ledger. Historical figures are reconstructed rather than frozen records of when budget edits happened. Past edits must fit the applicable monthly and cash headroom.

This is an initial planning model, not the complete YNAB credit-card payment system. Separate payment categories, debt payoff targets, splits, manual/import reconciliation, merchant rules, recurring bills, goals editing, and shared family authentication are not implemented yet.

## Local access and private files

The default Python server binds to `127.0.0.1` with TLS and accepts HTTPS only. Ordinary pages and API routes check localhost Host and browser origin. Two narrow exceptions bypass those local checks: explicitly enabled `/remote/v1` routes authenticate a bearer credential for permitted budgets, and registered bank-webhook routes authenticate provider signatures. All routes still require HTTPS. Neither TLS nor a machine bearer credential provides a family login system for the visual app. Keep visual/private banking routes on loopback when configuring remote protocol or webhook access. See the [remote plugin contract](plugins.md#remote-interface-and-client).

`.env`, `plugins.json`, `data/`, `tls/`, `cache/`, `work/`, and `.venv/` are ignored by Git. The runtime `budgets/` directories at the repository root, under `whab/` and under `whab/app/` are also ignored, along with saved `.whab` files and temporary `.whab-*` files or directories anywhere in the checkout. Runtime budget files include financial data, budget names and saved copy paths. These rules preserve the tracked application code under `whab/app/src/whab/budgets/` and its tests.

Database files and portable budgets contain private financial data even though Plaid tokens are encrypted. Back up the runtime home securely, including the active database, `budgets/` runtimes and recovery/copy records, `plugins.json`, provider credentials and token encryption key from `.env`, and TLS certificate/private-key files. Store an additional protected copy of keys separately from the data backup. Preserve custom certificate paths outside the home too. Stop WHAB before copying a runtime/database, or use SQLite's backup API for a live database. Do not replace the token encryption key after linking accounts without a migration: existing tokens will no longer decrypt.

A portable `.whab` export is not a complete runtime backup: it omits bank Items, provider access tokens, sync cursors, token encryption keys and TLS private keys. A fresh restore keeps imported bank history but needs device/server credentials and the original runtime for continuing those saved bank connections. A remote connection export leaves financial data on the server; its server still needs a separate data/credential backup. The optional password-encrypted remote credential export protects only that credential.

Default SQLite files:

- `data/whab-sandbox.sqlite` — demo and Sandbox personal data
- `data/whab-production.sqlite` — demo and production personal data
- `.env` — private local credentials and token encryption key
- `budgets/<id>/<environment>/data/` — isolated databases for opened portable SQLite budgets
- `budgets/<id>/<environment>/` — private container copies, plugin state and recovery/copy records
- `tls/ca.crt` and `tls/server.crt` — local CA and server certificates
- `tls/ca.key` and `tls/server.key` — private signing and server keys; never export or share

An existing compatible ledger may retain its earlier filename; back up the file WHAB reopens in the same runtime home's `data/` directory.

## Official references

- [Plaid Trial plan](https://support.plaid.com/hc/en-us/articles/39994173227159-What-is-the-Plaid-Trial-plan)
- [Transactions integration](https://plaid.com/docs/transactions/)
- [Transaction states](https://plaid.com/docs/transactions/transactions-data/)
- [Link Web SDK](https://plaid.com/docs/link/web/)
- [OAuth guide](https://plaid.com/docs/link/oauth/)
- [Webhook verification](https://plaid.com/docs/api/webhooks/webhook-verification/)
- [Institution coverage](https://plaid.com/docs/institutions/)

### Plugin Marketplace

Open Settings → Plugins for installed plugins, including disabled ones, grouped into Interfaces, Ingestion, Insights, Storage, Automation and Extensions. Empty categories remain visible. Each plugin's Settings shows its dependencies; selecting a plugin requires its dependencies to be installed and enabled for that budget.

Choose **Plugin Marketplace** to browse maintained plugins and their installation status. **Review installation** prepares the required plugin and Python package list; **Install reviewed packages** installs it on this device. Refresh the installed list, then enable optional plugins for the intended budget. Installing does not enable a plugin or change its saved data. Required plugins cannot be disabled while their dependents remain selected. See [the installation contract](plugins.md#plugin-dependency-manifests) for compatibility, failed installs and supported environments.


### Budget default currency and visible months

New budgets default to USD. Choose **Settings → Budgets → Default currency** or run `whab "My budget" settings currency EUR` to save a different default. Run `whab "My budget" settings currency` to read it. Monthly planning uses that currency unless you supply `--currency`. Enter `--amount 250.00` for 250 units. Each account displays and retains its own currency in Accounts. Accounts totals are listed separately per currency; changing this view default never converts, relabels or combines account balances, transactions or categories. Account settings can change currency only before transaction history exists.

On Budget, the red rounded frame marks the visible month range. Drag the bottom grip to move it and either side to resize from one to five months. The first month stays strong yellow and subsequent months pale yellow. The frame settles at month boundaries. Use Left/Right arrow keys on the focused grip for keyboard control. Wider budgets scroll horizontally below the month strip.


### Add a manual transaction

Open **Transactions → Add transaction** to record spending or an inflow in any account, including YNAB-imported and connected bank accounts. The account list uses the current currency view; an individual account’s sidebar link opens its currency. Date, currency, category and money validation remain in force. The action is unavailable only when there is no account in that currency view. Manual entries update the local balance and stay separate from bank-imported records; a future bank refresh supplies its current balance snapshot and preserves the manual entries.

## Insights reports

Open **Insights** to see previews of spending, categories, top payees, and the
Insights plugins enabled for this budget. Select a tile to open its full report.
Use **All insights** to return to the gallery. Report links keep the budget,
currency, and selected month. The gallery shows each preview's period. Open
a report to change its dates. The heading shows the selected currency.

Open **By category** to compare posted spending as ranked **Linear** bars,
a **Treemap** sized by share or a **Pie**. Switch between **Groups** and
**Categories** without resetting your choices. The gallery shows the selected
month's on-budget groups. The report starts there too.

Use **Period** for the selected month, this month, the last three or six
months ending in the selected month, this or last calendar year, or the full
year of your choice. Month and year menus appear when needed. For the last
three or six months, choose the month the range should end in.
**Custom dates** includes both days. Select entire
account sections or category groups, or expand them to pick individual items.
**Select none** in either picker gives an empty report. Use **Apply** to
update it and **Reset** to restore the defaults. Credits reduce spending.
Negative balances appear separately in the list and reduce the net total.
The chart shares use only positive balances.

The **Spending overview** tile shows **Share of spending** for the six
months ending in the selected month. Open it to change the period, accounts
or categories and choose **Apply**. Use **Custom dates** to span more than a
year. WHAB counts only the selected days in the first and last months.
**Select all** under accounts adds off-budget activity for this report only.
The net total and purchase count cover the filtered range. Income is shown
separately for the month named beside it. Scroll either plot to move both
timelines, or use the legend's month menu. **Monthly breakdown** gives the
exact amounts and shares. See the [Web guide](../app/plugins/interface/web/README.md)
for grouping and refund handling.

**Top payees** always previews this calendar month with all accounts,
including off-budget accounts, and all categories in the selected currency.
The five largest payees after refunds have their own slices. Gray **Other**
combines the remaining positive payees. Names appear inside the pie or
beside their slices. **Hide amounts** hides the names and chart as well.

Open the tile for full names, exact amounts, shares and net credits. Use
**Period**, accounts, categories and tags to filter the report. **All insights**
keeps your choices for reopening the report. The preview stays on this month.

For JSON data, start with `whab Practice insights list` and
`whab Practice insights overview --month 2024-02`. Replace Practice with
your budget name. See [Insights for agents](../app/plugins/interface/cli/README.md#insights-for-agents)
for monthly stacks, spending comparisons, calendar details and filters.

### Cash flow

Enable **Cash flow** in **Settings → Plugins** for this budget. The Insights
tile shows the current month’s income, spending and difference. Open the
tile to follow income sources into a shared total, then through each spending
group to its categories. Wider flows represent larger amounts. Read the
lists below for exact figures on any screen.

Choose a reporting month, a preset, a full year or inclusive calendar dates.
Start with on-budget accounts or select any combination of accounts, including
off-budget accounts. Choose groups or individual categories and **Apply**.
**Select none** in either filter clears the result. **All insights** preserves
your choices on return. **Reset** restores this report’s defaults.

A surplus or shortfall covers all posted activity in the selected accounts
and dates. Filtering categories puts other spending in a separate branch.
A $100 deposit and $70 in purchases leave $30 even if you hide $20 in
purchases. Refunds reduce their category. Net credits, income reversals and
uncategorized spending have separate labels. Transfers, credit card payments,
opening balances and pending entries are omitted. No payment is attributed to
a particular income source. See the [Cash flow guide](../app/plugins/insight/cash-flow/README.md).

### Subscriptions

Enable **Subscriptions** in **Settings → Plugins**, then restart WHAB.
In **Insights**, the Subscriptions tile shows posted charges for the selected
month and the five months before it, in the selected currency. Each bar uses
saved labels, including past charges from plans that have since ended. A month
without charges shows zero. The full-month estimate covers active plans.
A $120 yearly plan adds $10 to the estimate and $120 to the bar for its
billing month.

Open the tile to compare 12 months of charges. Choose a bar or use the month
and year menus to see that month's category and payee totals. Filter by
category, payee, account or billing frequency and choose **Apply**. **Reset**
includes all plans. Use **Manage subscriptions** to label payments or correct
the billing frequency. **Overview** returns to the cost report for the same
month. Both views stay in Insights. Opening either view never starts an AI scan.

In the CLI, run `whab Practice insights subscriptions` for the same estimate
and posted charges. Add `plans` to inspect recurring costs or `payments`
to review individual charges. Use `whab Practice insights subscriptions set-label --help`
for manual corrections. The [CLI guide](../app/plugins/interface/cli/README.md#insights-for-agents)
describes the filters and offline JSON examples.

## Monthly spending

Enable **Monthly spending** in **Settings → Plugins**, then open its tile in
**Insights**.
The graph has one column per month. Choose the first and last months to compare
an inclusive range of up to 24 months. Switch between **Groups** for the broad
breakdown and **Categories** for the individual budget categories.
Choose one or more values in **Accounts**, **Category groups**, and **Categories**,
then select **Apply**. Transactions can match any chosen value within a filter
and must match each filter in use. Use **Select all** or **Deselect all** in any
dropdown to change every option, including choices hidden by the dropdown search.
The default is all selected. Deselecting everything shows no matches after
you select **Apply**. Your selections stay in the address when you reload or
share the report link.

Stacks show net posted spending from on-budget accounts in the selected currency.
Refunds reduce their category's spending. Months with a net refund for a series
can show a segment below zero. Uncategorized outflows have their own series.
Income, transfers, opening balances, pending and off-budget activity are excluded.
Hover over a category or group segment to see its top five transactions,
including each transaction's account, payee, category and amount. The category
appears below the payee in the same popup. You can also focus a segment or tap it.
The preview ranks the largest contributions by magnitude and shows refunds as
negative. When amounts are hidden, the chart and its previews are hidden too.

The total line shows net spending for each month. Use the breakdown for the values
behind the chart.

## View investment positions

Open **Settings → Plugins → Plaid → Settings → Investments** on an existing
connection. Select an investment account to see positions, quantity, current
value, reported cost basis and unrealized return in money and percent. Expand
**Investment activity** for the available history. The date filters bound activity;
positions still represent the current snapshot. **Connections** returns in place.

Both interfaces provide the same report:

```sh
whab BUDGET bank investments plaid --item CONNECTION_ID
whab-cli PROFILE bank investments plaid --item CONNECTION_ID --bank-account PROVIDER_ACCOUNT_ID --since 2025-01-01
```

Use `bank connections plaid` to find the connection, and provider account IDs
from preview or the report. The default history window is two years through
today; your institution may return less. First recorded addition is an observed
buy/inbound transfer in that window, not an original tax-lot date. Missing basis,
acquisition history and realized returns stay unavailable. Totals keep currencies
separate and identify basis coverage. Investments must already be active and
consented on the Item. Reading this report does not import security trades into
your budget, change transaction cutoffs or force a fresh bank update.

## Budget history

### Trace a transaction or agent session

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

### Checkpoints and reversals

WHAB 2.62 with SQLite 1.16 or JSON 1.8 records financial changes permanently in
the same native commit as the change. Settings → Budget history shows the actor,
time, changed records and optional batch. Preview an entry or batch before applying
Undo or Redo. New snapshot creates a financial checkpoint; restoring a snapshot
creates another history event. The original entries remain unchanged.

History begins with a baseline on the first new financial change after upgrading;
earlier categorization and import sessions cannot be reconstructed. It records
accounts, categories, transactions, assignments and carryover/future-funding policy.
Bank credentials, sync cursors, plugin configuration and attachment bytes are
excluded. Provider/import/attachment changes are logged as barriers: full restore
cannot cross them. Entry/batch undo compares the complete affected records and
refuses conflicts or invalid references/currencies. Transaction annotations retain
disjoint later edits; other reversals require no later financial changes that
might depend on the earlier state. A complete reviewed snapshot restores the
whole financial state instead.
No external bank operation is replayed. Historical snapshot export is read-only.

CLI examples (replace fictional names/IDs and review the returned preview):

```sh
whab "My budget" history list
whab "My budget" history show ENTRY_OR_BATCH
whab "My budget" history export baseline
whab "My budget" history snapshot
whab "My budget" trnx categorize TRANSACTION --category "Food / Groceries" --agent Codex --batch october-review
whab "My budget" history undo october-review
whab "My budget" history undo october-review --apply PREVIEW_FINGERPRINT
whab "My budget" history redo october-review
whab "My budget" history restore SNAPSHOT_ENTRY
```

`undo`, `redo` and `restore` only preview unless `--apply` supplies the reviewed
fingerprint. Application also checks the ledger revision. Labels are self-declared
provenance, not authenticated identities; `--agent` is explicit. History is not
pruned when bounded retry receipts expire. Native and portable file size limits
still apply: reaching them refuses a new commit rather than dropping history.
Keep independent protected backups. After an unknown response, inspect history
and retain the exact original fingerprint, revision, request ID and labels. There
is no automatic write replay. The Web UI retains that original request in the
current browser session and offers an explicit retry of the same request.

## Reviewed transfer matching

In Web Transactions, open **Transfers** for suggested pairs. You can also select
two known rows and choose **Match transfer**, or select one to **Find transfer match**
across accounts. Compare both sides and confirm, then review the saved entries in
the register. If an entry is missing, record it with **Add transaction** before matching.

Use `whab "My budget" trnx transfers` to inspect suggestions. Merchant text and bank
hints do not prove a transfer. A valid transfer has exactly two reciprocal posted
legs, equal opposite amounts in different accounts of one currency, and
transaction dates no more than seven days apart. Review requires a valid pair.
Two existing posted zero-value records can also be explicitly selected as a pair;
their IDs, zero amounts and imported information stay unchanged. Suggestions do
not infer zero-value pairs. No new entries or financial direction are invented.
Closed historical accounts and different current budget scopes are supported
without changing the accounts. Income and expenses remain separate classifications.

For a few pairs, put explicit IDs in `pairs.json`:

```json
[
  {"outId": "fictional-out-1", "inId": "fictional-in-1"},
  {"outId": "fictional-out-2", "inId": "fictional-in-2"}
]
```

```sh
whab "My budget" trnx match-transfers --file pairs.json --reviewed --agent Codex --dry-run
whab "My budget" trnx match-transfers --file pairs.json --reviewed --agent Codex
cat pairs.json | whab "My budget" trnx match-transfers --file - --dry-run
whab "My budget" trnx transfer-audit --format table
```

Each batch supports 1–100 disjoint pairs in one commit/save. An invalid item rejects
every pair. Omit `--reviewed` to leave both legs unreviewed. For an exact approved
preview, retain the returned revision and fingerprint with `--revision` and
`--fingerprint`; retain `--request-id` too when resuming the same intent. Never change
those values to retry an uncertain save. Read command `--help` for full receipt,
retry, stdin and explicit repair examples. `--batch` remains history grouping.

The read-only audit includes unpaired zero-value imported hints and returns explicit
pagination. An incomplete hint stays unreviewed until explicitly paired with its
existing counterpart or deliberately reclassified. For a zero-value pair, put its
two existing IDs in the same `outId`/`inId` JSON fields; these keys identify the
two legs without assigning financial direction. `trnx repair-transfers ID... --dry-run` shows the exact proposed
cleanup; execution clears invalid review/Transfer classification and malformed
links only on the explicit selected records. It never invents a missing leg or
silently includes a counterpart. No automatic production cleanup runs on upgrade.

Confirmed dated movements can change **Transfer funding** when they cross a month
or the budget boundary; same-month moves between budget cash accounts cancel.
This does not count as ordinary income or spending. See the
[shared transfer and recovery contract](plugins.md#reviewed-transfer-matching).

## Income versus expense categories

A category can have explicit Income financial treatment, independent of its name
or parent. For example, Finance can contain Income Salary and Expense Fees. Create
with `whab BUDGET category create Salary --parent Finance --type income`. To change
an existing unused envelope, preview `whab BUDGET category classify "Finance / Salary"
--type income --dry-run`, inspect historical totals, then repeat without `--dry-run`.
Income cannot have a nonzero target or any monthly assignment rows; nothing is
erased to allow conversion. Income remains available in transaction pickers but not
expense envelope rows. Classification never automatically marks reviewed; clearing classification makes unreviewed.

Eligible posted Income in on-budget non-credit accounts funds Ready to Assign once.
Transfers, pending, deleted and off-budget transactions do not fund it. Income
reversals reduce Income; refunds in Expense categories reduce spending. Existing
categories and history are not automatically reclassified on upgrade. Legacy
uncategorized inflows retain their funding contribution, shown separately from
explicit Income in budget details and core/CLI summary fields. Inspect uncategorized
inflows before deciding; they can include refunds and unresolved transfers.

## Classification before review

WHAB 2.77 supports Expense, Income and Transfer child types (`kind` in public
records, `--type` in CLI). Missing kind remains Expense. Income and Transfer have
no expense target or assignment rows. Transfer is explicit account movement,
excluded from ordinary income/spending without changing account balances. Since
WHAB 2.81, Transfer classification requires a complete reciprocal pair: equal
opposite posted amounts (including two explicitly selected existing zero records), different same-currency accounts and dates within
seven days. Closed historical accounts and differing current scopes are supported.
Single matching leaves both unreviewed; atomic bulk matching can explicitly review
both legs with --reviewed.

A posted, nondeleted transaction needs Expense, Income or Opening Balance
classification, or a valid complete transfer pair, before explicit review. A bank
hint or orphan Transfer category is insufficient.
Assigning classification does not manufacture review. Clearing the last valid
classification makes the record unreviewed in the same native operation; an
explicit conflicting clear+review rejects the whole operation. A still-valid
matched pair remains explicitly Transfer when only its optional category label is
cleared, so its review eligibility remains. Mixed batches validate their final
proposed state atomically.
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

## Reversibly void an erroneous transaction

Use explicit IDs from `trnx list` and inspect the exact proposal:

```sh
whab "My budget" trnx void TX1 TX2 --agent Codex --dry-run
whab "My budget" trnx void TX1 TX2 --agent Codex --revision REV --fingerprint HASH
whab "My budget" trnx unvoid TX1 TX2 --agent Codex --dry-run
```

Each command accepts 1–100 IDs and makes one atomic commit and durable save; both
legs of a matched transfer must be supplied. Imported account snapshots stay
unchanged. Manual entries reverse/restore their existing balance effect, shown in
`balanceChanges`. Amounts, identities, memos, categories and source evidence remain
intact; unvoid leaves transactions unreviewed. Monthly assignments are preserved,
so removing false income can reveal a deficit. No bank synchronization is started.

A user void survives future refresh/import; provider-only removals cannot be
unvoided. Use the saved receipt and `history list/show` to inspect excluded rows,
which ordinary transaction search omits. Exact recovery retains the original
request ID, IDs, revision, fingerprint and attribution; never create a fresh
intent after an uncertain response. See `trnx void --help`, `trnx unvoid --help`
and the [public void contract](plugins.md#reversible-transaction-voids).

## Transaction tags

Open **Transactions** and click the Tags cell between Category and Memo. Pick a tag or use **Create & add** with a name and color. For a bulk edit, check the rows first and open the selection's Tags action. Changes save immediately. A partial count shows which tags apply to some of the selection. Use Remove to take a tag off the selected rows. The compact `+N` opens the same editor. Drag the column edge to resize it. The toolbar **Tags** dialog can hide or restore the column without deleting anything.

The small name beside Category credits the agent that chose the category. A manual category change clears that name. Tags describe the transaction itself and survive category, note and review changes. Color is optional and the text is always available in the editor.

In the toolbar or an Insights detail report, open **Tags**. Search, select all, exclude all or select none, then adjust individual choices and apply. Include matches any selected tag. Transactions without tags can be included alongside them or on their own. Exclude wins. Clearing every choice removes the filter. Share the resulting local URL only with people who can access the same budget. It can identify tags. Whole-budget summary fields and the Insights gallery stay independent of report filters.

**Subscription** reflects the Subscriptions plugin's classification for eligible posted expenses. Enable Subscriptions for the budget to edit it. AI is optional. Set a known cadence in Subscriptions or with the CLI. An unknown cadence contributes to posted charges only. A removal records an explicit negative decision. Tag edits apply to the selected transactions. Use the plan editor to correct a recurring payment pattern. Review the plan in Insights → Subscriptions.

See the [CLI guide](../app/plugins/interface/cli/README.md#transaction-tags) for bulk previews, audit history and offline examples.
