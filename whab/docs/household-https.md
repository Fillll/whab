# Household HTTPS on Linux

This optional surface gives **every client that can reach it full editing, history and download rights to one budget**. Passkeys can grant additional private access. Signing out leaves the shared budget editable. A hostname and a server certificate do not authenticate clients. PRODUCT must first restrict reachability to trusted LAN and home VPN clients, including guest, wireless and IPv6 isolation. Never expose this port on the Internet. Keep the normal administrative socket on loopback only. Never proxy, forward, publish or rewrite the local listener.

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

With the example above, opening `/` shows **Garden** at
`/budgets/garden/budget/current-month/usd`. A saved UUID bookmark or the
built-in budget's `home` bookmark still opens the same view. The Web interface
updates the address in place, preserving the selected account, month, currency
and filters. Generated API, asset and download links retain the permanent scope.

Without a signed-in session, only the current household name and the configured
budget's permanent address work here. A shared URL never resolves a name
through the installation catalog.
The saved ledger, its ID and its local name stay unchanged. To undo this
setting, remove the field at the next authorized restart. If you change or
remove the name, update bookmarks that used the previous custom name.

## Private access with passkeys

Keep the same trusted HTTPS origin, private network and single owner. Installing
this feature creates no people, invites or passkeys. The shared budget stays
editable and downloadable by everyone who can reach the household site.
Additional grants cannot restrict that existing access.

1. In the **local loopback interface**, open the configured startup budget and
   choose **Settings → People**. Use the person's name. Choose **Owner** for
   the installation owner, or choose each additional budget's **View only** or
   **Can edit** permission for a member. All other private budgets stay hidden.
2. Choose **Create invitation** and share the single-use code privately with the
   intended person. It expires in ten minutes. Keep it out of URLs, logs, chat,
   screenshots and shell history. A fresh code is needed if setup is canceled.
3. On the Mac, visit the usual household URL with a trusted certificate. Open
   **Settings → Access → Use an invitation or recover access**. Enter the code,
   create a passkey, then choose **Verify new passkey** and complete device
   verification. Never create someone else's passkey for them.
4. For later visits, choose **Sign in with a passkey**. Select **Stay signed in**
   only on a trusted browser. This keeps the session for 30 days. Otherwise a
   browser session lasts at most 12 hours. Under **Signed-in browsers**, sign out
   here or revoke another session. An expired or revoked session loses private
   access on its next request. Return to the household home page to sign in.
5. Under **Your budgets**, select a budget, enter its password when needed and
   choose **Open selected budget**. Private browsing leaves the shared startup
   budget and local selection alone. Existing local Web budgets using SQLite
   or JSON are supported. Reopen a dormant budget from this list after restart.
   Opening a budget starts its usual services, including any configured due work.
   Owners also see the fictional Demo in view-only mode.
6. For an owner, **Manage plugins for current budget** shows installed choices
   for the open personal budget. Check dependencies and choose **Save selection
   for restart**. Storage, visual and server controls, package installation,
   provider setup, secrets and service operations remain local. This does not
   restart the service. Viewers of a private budget can read reports, including
   Subscriptions. Manual labels follow the same editing grant as other changes.

**Recovery and revocation.** The loopback owner interface remains available
without a passkey. Under **People**, use **Sign out all** to revoke a person's
sessions or **Remove access** to remove their key and grants. **Recover** issues
a replacement invitation. The old key works until the new passkey is verified,
then the previous sessions and key are invalidated. For suspected compromise,
remove access immediately before inviting the person again.

The host stores public passkey records, grants and hashed session tokens in a
private file under `WHAB_HOME/access/`, separate from budget files. Treat
that directory as sensitive. The environment, household HTTPS origin and
startup ID scope these records. Changing any of those requires new invitations
on that scope. Display-name changes preserve them. Pending challenges expire
in two minutes. Pending invitations and challenges disappear on restart.
The browser cookie is Secure, HttpOnly, host-only and SameSite Strict.
Private keys stay with the authenticator. No device trust settings change.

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
The shared household URL and anonymous permissions stay fixed to the startup budget.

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

Choose bank websites, preview artwork and manage plugins or their caches on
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
2. On macOS and iOS Safari, test both trusted LAN and VPN. Open `https://house.example.test:9443/`. Require normal certificate validation. Check the configured name in the address and page header. Without `display_name`, expect the chosen UUID or `home` in the address. Reopen a permanent bookmark with a dated, filtered account register and confirm the same selections. Bookmark Budget, Transactions, Insights and Accounts. Exercise history, theme, a manual account, a category and transaction, a receipt, CSV and ledger export. Check persistence from the local admin. Downloads are limited to this personal ledger. The portable export creates a fresh budget identity and omits private plugin state and connection credentials.
3. With no signed-in browser session, verify that the same links from untrusted networks are unreachable. An alternate TLS name, missing SNI, foreign Origin, missing write Origin, forwarded headers, other budget UUID, name or cookie, Demo, unscoped APIs, switching and credential export must all fail or remain pinned. The anonymous surface has no budget catalog, plugin administration, arbitrary plugin routes, imports, provider enumeration, shared connection operations, revocation, schedule changes, local administration, remote protocol or webhook handlers. Those interfaces retain their existing local or signed access requirements on their original routes. Check the fictional shared registry is unchanged.
4. The isolated regression suite is `python -m pytest tests/web/test_household.py tests/web/test_household_access.py tests/test_host_lifecycle.py tests/test_bank_jobs.py`. It requires no private DNS or banking traffic. For reversal after any write, stop all owners, perform a new [offline transfer](offline-transfer.md) to a fresh home, then repeat acceptance. Never boot the old stale copy alongside it.
