# Household HTTPS on Linux

**Every household budget requires its own verified passkey.** This includes the configured startup budget and the read-only fictional Demo. An owner key can manage optional plugins for its one real budget. The installation catalog, invitations and recovery stay local. PRODUCT must first restrict reachability to trusted LAN and home VPN clients, including guest, wireless and IPv6 isolation. Never expose this port on the Internet. Keep the normal administrative socket on loopback only. Never proxy, forward, publish or rewrite the local listener.

## Prepare offline

- Follow the [stopped transfer guide](offline-transfer.md) on a dedicated local filesystem under a single unprivileged service user. Finish offline verification while both services and all job triggers are stopped. Use an isolated fictional Sandbox for acceptance. Keep live bank credentials, external traffic and real budgets out of the rehearsal.
- Use one matching WHAB installation with the bundled Web plugin and local SQLite or JSON storage. Keep its existing loopback TLS certificate and CA for local clients. Enable Web for the **startup** budget through local administration before enabling household mode. Obtain its permanent ID locally. Use the literal `default` only for the built-in home budget. Saved budgets require their actual UUID and an existing primary budget file. Never use a display name, alias, path or demo ID as `budget_id`.
- PRODUCT supplies private DNS for one lowercase ASCII hostname, a dedicated TLS server certificate with this exact DNS SAN and chain, and a matching owner-only key. Use a certificate issuer trusted on the intended Apple devices. Never bypass trust warnings. Resolve the same DNS name over LAN and VPN to the same private IPv4 address. Scope the firewall to that address and port and specific trusted sources. DNS, firewall, VPN, service management and device trust are separate administrator steps.
- Keep policy and keys outside the web root, Git, command history and logs. An example owner-only configuration file at `/srv/whab-lab/household.json` follows. All values are fictional.

```json
{
  "hostname": "house.example.test",
  "address": "192.168.10.15",
  "port": 9443,
  "budget_id": "12345678-1234-4567-89ab-123456789abc",
  "display_name": "Garden",
  "certificate": "/srv/whab-lab/tls/house.crt",
  "private_key": "/srv/whab-lab/tls/house.key"
}
```

Use mode 0600 on the policy and key. Use absolute paths, exactly one object, no duplicate fields or proxy headers. The configured address must be a specific RFC 1918 address. A missing address, mismatched identity, unacceptable certificate or wrong startup budget prevents service. If the visual interface changes away from Web, household requests are refused.

## Optional household name

To give the household a readable address, add `"display_name": "Garden"` to the
existing owner-only JSON file passed to `--household-config`. Pick a name
suitable for bookmarks and browser history. Leave `budget_id`, the startup
budget, TLS files and network settings unchanged. Preserve the service user's
ownership and mode 0600. The service reads the file at startup. Apply changes
only at an authorized restart.

Use 1–64 ASCII letters or digits with single spaces or hyphens between words.
The label keeps its spelling. Spaces become hyphens and letters become lowercase
in the address. UUIDs and reserved names such as `home`, `default`, `demo`,
`personal`, page names and administrative routes are rejected even with different
capitalization. Omit the field entirely to keep the existing label and address.
An empty, null, invalid or duplicate value prevents startup.

After sign-in with its passkey, opening `/` shows **Garden** at
`/budgets/garden/budget/current-month/usd`. A saved UUID bookmark or the
built-in budget's `home` bookmark still opens the same view. The Web interface
updates the address in place, preserving the selected account, month, currency
and filters. Generated API, asset and download links retain the permanent scope.

A signed-out page bookmark displays the same sign-in form for any budget name.
The browser keeps the requested address for the matching key. The host never
searches the installation catalog to interpret a household name.
The saved ledger, its ID and its local name stay unchanged. To undo this
setting, remove the field at the next authorized restart. If you change or
remove the name, update bookmarks that used the previous custom name.

## Private access with passkeys

**Upgrading to WHAB 2.115, Web 1.96 and CLI 2.36 requires new household
passkeys.** Older browser sessions, shared access and multi-budget passkeys
stop granting access. The previous private store remains untouched. WHAB
does not infer a budget or grant from it. Each person needs a new invitation
for each budget they use. Browser enrollment is separate from service startup,
ledger encryption, local CLI access, scheduled work and remote API credentials.

### Before enforcing the change

Confirm the installation owner can use an unrecorded private terminal as the
runtime user or reach its local People interface. Use the staged installation's
absolute executable path when a shell wrapper selects a different version.
The following examples use a fictional Sandbox home. Supply the actual
installation's absolute home and explicit environment in its own terminal.

```sh
whab --home /srv/whab-lab/fresh --environment sandbox runtime household-access check
```

The host launcher also supports the same actions through a separate parser.

```sh
python -m whab --home /srv/whab-lab/fresh --environment sandbox --household-access check
```

Expect exit zero and **Ready. Private terminal, authenticated local host and
household People are available. No invitation issued.** This uses the running
host's same-user rendezvous and verified loopback HTTPS. It checks the prior
People route before upgrade and can be repeated after startup. It never starts
a host. Verify the owner can actually use the terminal. If the route cannot be
confirmed, keep the upgrade staged and resolve private operator access first.
Do not publish the local listener or restore anonymous access as a workaround.
Close previous household tabs before upgrading. Pages already loaded in older
browsers and existing downloads cannot be recalled by the server.

### Request setup in your browser

With WHAB 2.116, a first owner or member can complete setup in Safari or
another passkey browser without using Terminal. The installation owner or
their authorized agent must be able to approve the request privately.
Existing 2.115 per-budget keys and sessions keep working.

1. Open **/** or **/access** over trusted HTTPS. If already signed in, use
   **Settings → Access → Switch budget**. Choose **Request a setup code**.
2. Choose **Copy reference**. Keep this tab open. Send the installation owner
   or their authorized agent this exact reference, your name, the intended
   budget and the requested role. **Only send a reference you generated
   yourself. Never send one forwarded to you.** It identifies the request
   and cannot sign you in. Never send a private invitation code.
3. After the operator confirms approval, choose **Check approval** in the same
   tab. Read the name, budget and access level. If anything differs, choose
   **Cancel request**. For a trusted device you may select the 30-day option.
4. Choose **Confirm budget and role**, **Create passkey**, then **Verify and
   open budget**. Device verification is required. Approval or creation alone
   gives no access. A different budget requires its own new request and key.

A request lasts ten minutes including verification. A refresh in the same tab
before confirmation keeps the original deadline when tab storage is available.
Choose **Check approval** again. The tab retains only the shareable reference,
deadline and setup phase. After confirmation, an interrupted setup requires a
fresh request. Cancel, expiry, replacement in the same browser or a host restart
ends the pending request. If tab storage or cookies are unavailable, keep the
original tab open and allow cookies before starting. Never forward a link or
copy browser storage to continue on another device.

### Local approval

The installation owner can authorize a trusted operator to approve **one**
specific request. Verify the instruction and the intended requester through a
trusted channel. Reject any forwarded reference. Confirm the exact person,
budget and role. A request alone is never authorization. Keep the service and
operator boundary unchanged. Never expose the local interface, grant new
system rights or use a remote CLI profile.

Run the packaged console as the existing protected operator. The following
fictional Sandbox example checks readiness without issuing or approving access.

```sh
whab --home /srv/whab-lab/fresh --environment sandbox runtime household-access check-approval
```

Expect exit zero and `ready`. Only after explicit owner authorization, use
`approve-request` in place of `check-approval`. Supply a single JSON object
through protected standard input and close the input. Keep personal details out
of command arguments, shell history and logs. The following values are fictional.

```json
{"reference":"ABCD-EFGH-JKLM","name":"Fern","target":"startup","role":"owner"}
```

Use `startup` for the configured budget, `demo` with `view` for the fictional
Demo, or `named` with an additional `budgetName` for one exact, unique budget
name. A missing or ambiguous target fails. Valid roles are `view`, `edit` and
`owner`. Only the last allows managing plugins on a real budget. Success returns
`approved`. Tell the person to choose **Check approval** in the original tab.
There is no code to paste or send. After an uncertain result ask the person
to check that tab. Never automatically retry an approval.

WHAB binds the request to a Secure, HttpOnly, SameSite Strict cookie and stores
only its hash in bounded, expiring memory. The reference is separate from the
cookie. The operator receives no catalog, sign-in credential or setup code.
Approval can create a new key only. Recovery, removal and explicit revocation
remain separate local actions.

### Private terminal setup for the first owner and additional keys

1. In the private terminal after upgrade, issue a code for the first budget.

   ```sh
   whab --home /srv/whab-lab/fresh --environment sandbox runtime household-access invite-owner
   ```

   Select the numbered **startup** row, enter your name and confirm the displayed
   budget and role. The configured household display name identifies this budget
   when set. The code appears in the controlling terminal until you press Enter.
   Keep codes out of arguments, command histories, URLs, logs, recordings, chat
   and screenshots. Avoid terminals with session recording or output capture.
   Each code expires after ten minutes and is consumed when setup begins.

2. On the intended device, open the household **/** or **/access** over trusted
   HTTPS. Choose **Set up with a code**, enter the code, choose **Continue**,
   **Create passkey**, then **Verify new passkey**. Complete device verification
   for both prompts. Only verified proof activates the key. A canceled setup
   needs a fresh invitation. Visitors cannot request codes here.
3. To add another budget for this owner, repeat **invite-owner** and choose its
   number. In **Settings → Access**, choose **Switch budget** and set up the new
   code. Each passkey picker label identifies the budget, person, role and a
   short key reference. The fictional **Demo** always creates a view-only key.
4. For another person use **invite-member** in place of **invite-owner**. Select
   one budget, including the startup row if appropriate, then **View only** or
   **Can edit**. Deliver the code privately to the intended person. Each person
   enrolls their own device. Giving a member access to the startup budget
   requires no owner rights. Repeat for any further budget.
5. With a local browser the alternative is **Settings → People** on the startup
   budget at the loopback interface. Enter a name, choose exactly one budget
   and role, then **Create invitation**. The same verification steps apply.

### Sign-in, switching and recovery

Use **Sign in with a passkey** at the root or at a saved page bookmark. The
matching key restores the requested account, date, currency and filters. A link
for a different budget offers **Switch budget**. This signs out the current
session before you select a different credential. There is no household budget
catalog. A saved budget may also prompt for its file password when reopened.
Opening a dormant budget starts its ordinary services, including due work.
Household navigation leaves the startup selection unchanged.

A browser session lasts up to 12 hours. **Stay signed in for 30 days** is for
trusted browsers. Under **Settings → Access**, sign out here or revoke another
session for the same passkey. Expiry and revocation deny the next server
request. The Web interface clears the old view on sign-out, checks for session
changes on return and polls visible pages every 15 seconds. Leave the signed-out
screen visible before handing over a device.

Only an owner passkey for the current real budget provides **Manage plugins
for current budget**. Check dependencies and choose **Save selection for
restart**. Installation, storage, server and visual configuration, banks,
credentials, providers and service controls remain local. Viewers can read
reports, including Subscriptions. Labels and other edits require edit permission.
Demo has no edits, downloads or plugin controls.

For a lost key use **recover-owner** or **recover-member** in the same terminal,
or **Recover** beside the key in local People. Select the exact person, budget
and key reference. Recovery preserves that role and scope. The old key stays
valid until verification replaces it and revokes its sessions. For a suspected
compromise, use **remove-key** and confirm the selected key, or **Remove access**
locally, then issue a fresh code. Use **Sign out all** locally to revoke only
that key's sessions. Other budgets and keys are unaffected. A Demo key is a
view-only member key for recovery.

WHAB stores public passkey records, roles and hashed session tokens under
`WHAB_HOME/access/`. Protect that directory separately from the ledger.
The environment, household HTTPS origin and startup ID scope the store. Changing
any of those requires new invitations. A display-name change keeps existing
keys usable. Challenges expire in two minutes. Restarting clears pending
invitations and challenges. Cookies are Secure, HttpOnly, host-only and SameSite
Strict. Private keys stay with the authenticator.

## One service and one schedule

For a fictional saved budget, a systemd unit template is shown below. Replace fixture paths and the ID together. Leave it disabled through offline validation. Keep its private environment separate from interactive shells and unset inherited overrides. Never log key material or policy contents. Use the exact same home and environment for the administrator CLI.

```ini
[Unit]
Description=WHAB private Sandbox
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=whab-lab
Group=whab-lab
UMask=0077
WorkingDirectory=/srv/whab-lab
Environment=WHAB_ENV=sandbox
Environment=ALLOW_LIVE_PLAID=false
ExecStart=/opt/whab-lab/bin/python -m whab --serve --environment sandbox --home /srv/whab-lab/fresh --budget /srv/whab-lab/fresh/practice.whab --household-config /srv/whab-lab/household.json
Restart=on-failure
RestartSec=10
TimeoutStopSec=180
KillMode=mixed
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
```

Use the restored primary path for `--budget`. For the legacy home omit that option and ensure no startup file is selected. Never use two services, multiple ASGI workers, a development reloader, or a second writer with the same data. Stop the old launcher and its timers before enabling the new unit. Check permissions and paths, validate the unit, start once, run the acceptance checks, then enable at boot only after acceptance. Stop the unit and wait for clean shutdown before backup or rollback.

**Starting the owner can immediately run due work.** The persistent owner starts one bank job loop per open budget. It checks policies on startup and every minute, honors manual and scheduled intervals and persists attempts before contacting providers. The private HTTP listener has no lifespan of its own. For only the open budget set, no external timer is needed. If dormant saved budgets also need due checks, use one administrator-only, non-overlapping systemd oneshot invoking `/opt/whab-lab/bin/python -m whab --home /srv/whab-lab/fresh --environment sandbox --run-jobs` with the same user and environment. Bind the timer to the service lifecycle and require the owner to be running. This is an all-budget local command and can start a temporary owner when none is present. Disable it before stopping the owner. Do not duplicate macOS scheduling. Never run it during offline acceptance.

## Local access to the original budget

Starting with `--budget` keeps the chosen saved budget active on the household
listener. On the same machine, the authenticated CLI can also address the
original **My budget** by its permanent ID `default`. Run these examples
only against a fictional Sandbox home with a running owner.

```sh
whab --home /srv/whab-lab/fresh --environment sandbox budget list
whab --home /srv/whab-lab/fresh --environment sandbox "My budget" settings currency
whab --home /srv/whab-lab/fresh --environment sandbox default trnx uncategorized --limit 5
```

Listing checks the configured local storage worker for an existing primary
in that environment. It does not start the original budget's services.
The first command targeting it checks the same native identity and opens it
under the existing owner with its own storage, plugins and job policies.
Due work can start at that point. Use the ID if names are ambiguous.
The household startup URL stays fixed. Opening the original budget over household HTTPS requires its own passkey.

If the original is absent, remote, or cannot be verified read-only, it is
omitted from the local catalog. A changed or missing ledger cannot be
replaced by selecting it. Check the home, environment, configured storage
and recovery status before retrying. Keep the single owner running.

## Account and payee artwork

Household pages show bank and merchant logos when the selected budget has
matching artwork and the relevant plugin is enabled locally. The browser
requests images from the same household HTTPS address. Each image reference
belongs to this listener and comes from a saved account or transaction.
Missing images leave account marks and payee text in place.

Choose bank websites, preview artwork and manage artwork caches on
loopback. Household account edits and history restores cannot change a bank
website. The existing portable ledger download still includes ordinary saved
account metadata. It does not include the logo cache or plugin configuration.

## Insights

The household gallery shows built-in reports and enabled plugins that render
reports from the selected budget's snapshot. The same restriction applies to
streamed previews and direct report links. Plugin exports remain on loopback.

When the owner enables [Cash flow](../app/plugins/insight/cash-flow/README.md)
for this budget, **Insights → Cash flow** shows the current-month miniature
and the filtered Sankey report under the ordinary Insights grant. Plugin
selection stays private. Disable just this plugin to remove the report
without changing stored transactions or any other budget’s selection.

With Subscriptions 1.8+ enabled on this budget, open **Insights → Subscriptions**.
The tile and Overview use the selected month and currency. Choose **Manage
subscriptions** to review payments, select a label and billing frequency, and
save. Like other budget edits, a correction is shared. It applies to matching
payments in the same account. The next report uses the saved labels.

The household serves only three subscription operations under its existing
budget address. POST to `api/subscriptions/insight` for preview or filtered
totals, `api/subscriptions/report` for the payment review and
`api/subscriptions/label` to save a manual decision with its observed payment
fingerprint, budget revision and request ID. These use the personal workspace
of the selected authorized budget. Classification mode, provider connections,
job controls and scans remain local. Stored settings are preserved.

## Acceptance and reversal

1. Before startup require a verified receipt. In the synthetic fixture only, prove that a second owner is refused and that stopping and restarting preserves a manual edit. With the service stopped, removal of the opt-in flag on the next start restores loopback-only mode. Firewall isolation must be in place throughout.
2. On macOS and iOS Safari, test both trusted LAN and VPN. Open `https://house.example.test:9443/`. Require normal certificate validation. Sign in with the dedicated startup key. Check the configured name in the address and page header. Without `display_name`, expect the chosen UUID or `home` in the address. Reopen a permanent bookmark with a dated, filtered account register and confirm the same selections. Bookmark Budget, Transactions, Insights and Accounts. Exercise history, theme, a manual account, a category and transaction, a receipt, CSV and ledger export. Check persistence from the local admin. Downloads are limited to this personal ledger. The portable export creates a fresh budget identity and omits private plugin state and connection credentials.
3. Verify that signed-out bookmarks show only sign-in and private setup. Deny all budget data, assets and queries including Demo. Test two separate owner keys and a member key in separate browsers, switching, revocation, back navigation, expiration, Demo read-only access and plugin isolation. Reject alternate TLS names, missing SNI, foreign Origin, missing write Origin, forwarded headers, other-budget cookies, unscoped APIs and credential exports. Verify untrusted networks remain unreachable. Keep loopback administration, remote protocols, bank connections and webhooks on their original protected routes.
4. The isolated regression suite is `python -m pytest tests/web/test_household.py tests/web/test_household_access.py tests/web/test_household_setup.py tests/test_household_operator.py tests/test_host_lifecycle.py tests/test_bank_jobs.py`. It requires no private DNS or banking traffic. For reversal after any write, stop all owners, perform a new [offline transfer](offline-transfer.md) to a fresh home, then repeat acceptance. Never boot an old copy alongside it. Keep household HTTPS disabled on a reversal to an earlier anonymous version.
