# WHAB

[Private household HTTPS](../docs/household-https.md) is opt-in with `python -m whab --serve --household-config FILE` and explicit home and environment. Each budget, including the fictional Demo, requires a separate [verified passkey](../docs/household-https.md#private-access-with-passkeys). Sign-ins from before 2.115 require re-enrollment. Keep the network private. [Request setup in the same browser](../docs/household-https.md#request-setup-in-your-browser) with an authorized approver. Private invitations and recovery remain available in local People and the operator terminal.

**We Have A Budget**

A Python budgeting app with monthly envelopes and rollover, transaction review, spending analytics and manual accounts. Independently packaged plugins supply interfaces, storage, imports, reports and automation. See the [product overview](../../README.md), [architecture](../docs/architecture.md) and [changelog](CHANGELOG.md). The host version comes from [`src/whab/__init__.py`](src/whab/__init__.py); installed plugin versions come from their distribution metadata.

Moving a stopped installation or replacing a disk? Use the [offline transfer guide](../docs/offline-transfer.md) and `python -m whab offline --help`. For a legacy checkout that also holds runtime data, preview `python -m whab offline export --runtime-only` with the documented paths and key.

## Command line

The CLI plugin installs `whab`. Start with `whab --help`, then
`whab budget create --help`. Name-addressed commands create budgets, manage
plugins, read reports, categorize transactions and atomically edit/create records through the existing local host. CLI commands default
to production; choose `--environment sandbox` explicitly for tests. See the
[CLI guide](plugins/interface/cli/README.md#simple-console) for default profiles
and examples. The detailed `whab-cli` interface remains available.

## Run locally

For CLI-only operation, install the host, CLI and storage packages, then run
`whab-cli --home /absolute/path/to/private/runtime query accounts`. A fresh home
is initialized privately and its temporary HTTPS host exits after the command.
Use `plugins enable web` with the same home to request a persistent browser
interface. See [local CLI profiles and scheduled bank jobs](plugins/interface/cli/README.md#local-operation).

Use the [macOS launcher](../launchers/macos/README.md) for native installation and process controls. Source development requires **Python 3.15.x**. [Existing checkouts must preserve their runtime home](../README.md#existing-development-checkouts) before running setup from the new location. Run application commands from `whab/app/`:

```sh
python3.15 -m venv .venv
.venv/bin/python scripts/install.py --dev --example
.venv/bin/python scripts/preview.py
```

The preview uses a disposable fictional runtime on port 5174. See [preview and verification](../docs/development.md#isolated-preview), including the bounded `--check` mode. For a persistent local runtime, choose a separate absolute `WHAB_HOME`, run `scripts/setup.py`, then `python -m whab` using this environment. Setup creates missing private configuration, a token encryption key and localhost HTTPS certificates without changing OS trust. [Trust the chosen runtime's CA explicitly](../docs/usage.md#local-https). The ordinary listener defaults to [127.0.0.1:5173](https://127.0.0.1:5173); use `--port` to change it and `--reload` for source development.

Keep each existing runtime home, its data and keys together across upgrades. Restart after configuration changes. Manual budgeting needs no Plaid credentials; browser checks use fictional or Sandbox data.

## Configuration and plugins

The `whab` wheel contains the host/core and public SDK. The [supported plugin inventory](plugins/README.md#supported-plugins) defines the independently packaged plugin set, versions' ownership and default selections. `pip install 'whab[bundled]'` selects that set when compatible distributions are available in the chosen package index or wheelhouse. The source installer installs local packages together without requiring unpublished releases from an index; `--example` also installs the teaching plugin.

Installing a plugin does not enable it. Settings selects installed optional plugins for the active budget; portable containers keep their own selections and data. Installed plugin code runs in [host-managed child processes](../docs/plugin-processes.md), including discovery, settings and rendering, and communicates with the core over authenticated loopback HTTPS. Plugins remain trusted code with the current user's OS access. See [plugin management](../docs/usage.md#settings-and-plugin-manager), [folder ownership](plugins/README.md) and the [public SDK](../docs/plugins.md).

| Setting | Default | Purpose |
| --- | --- | --- |
| `WHAB_HOME` | Launch directory | Private device configuration and runtime data; choose a separate directory for source development |
| `WHAB_BUDGET` | Unset | Portable `.whab` file to open; also available as `--budget` |
| `WHAB_ENV` | `sandbox` | Sandbox or production data; `PLAID_ENV` is the legacy fallback |
| `WHAB_STORAGE` | `sqlite` | Primary storage for the original workspace and CLI budget creation; existing portable budgets use their manifest |
| `WHAB_UI` | Empty for a fresh home | Optional visual interface; existing homes retain their selection/legacy `web` default |
| `WHAB_PLUGINS` | Empty for a fresh home | Optional extensions; existing homes retain saved selections/legacy defaults and portable budgets use their manifest |
| `WHAB_TLS_CERT_FILE` / `WHAB_TLS_KEY_FILE` | `tls/server.crt` / `tls/server.key` | HTTPS certificate and key; override both together, with absolute paths or paths relative to the runtime home |

<a id="limits-and-data-safety"></a>

## Behavior and limits

- **Budgeting:** core owns integer-money calculations, currency isolation, assignments and rollover; Web owns presentation. See [budget scope](../docs/usage.md#budget-scope) for category carryover, overall carryover, opening funds and next-month set-asides.
- **Accounts:** on-budget accounts participate in envelopes; off-budget assets and debts contribute to tracking. Totals stay separate by currency and exclude stale/unavailable snapshots. Investment holdings, live prices and property valuations are not imported. The optional [Properties extension](plugins/extension/property/README.md) tracks homes and sourced manual valuations.
- **Transactions:** edits save in place. Filter by column and sort by multiple headings, including Tags. Counts and ordering cover the selected range as Web loads larger registers continuously. See the [current Web contract](plugins/interface/web/README.md) for navigation, review controls, receipts, account settings and balance presentation.
- **Imports:** Plaid history/refresh timing depends on the institution. Plaid and the YNAB importer currently accept USD only. Follow [Sandbox setup](../docs/usage.md#connect-plaid-sandbox), [YNAB migration limits](plugins/ingestion/ynab/README.md) and [import handling](../docs/usage.md#importing-and-data-handling). Production access needs deliberate configuration; Sandbox success does not establish live access.
- **Transfer suggestions:** read-only possible pairs require explicit confirmation and subsequent ordinary review. See [transfer matching](plugins/interface/web/README.md#reviewed-transfer-matching).
- **Category suggestions:** the optional [Random Forest plugin](plugins/automation/random-forest-categorization/README.md) trains on reviewed, categorized records from its own budget. Suggestions remain provisional until manual review. Models and training state remain budget-local.
- **Compatibility:** category groups have two levels; children receive transactions; Expense children receive targets and assignments, while explicit Income children fund eligible inflows without expense envelopes. Review is explicit and requires Expense, Income or Transfer classification. There is no currency conversion. The CLI can split an amount into ordinary records in one balance-preserving edit/create batch; linked split records, payment categories, manual/import reconciliation, merchant rules, recurring bills and goals editing are not implemented.
- **Performance:** paged register reads and atomic edits bound routine work. SQLite reuses verified state and stores audited changes incrementally, while every acknowledged edit remains in a complete durable budget file. Cold opening, compaction and physical archive writes still grow with budget size. See [performance verification](../docs/development.md#performance-changes).
- **Access:** every route requires HTTPS. Ordinary routes retain loopback Host/origin checks; explicitly enabled remote operations require bearer authorization and bank webhooks require signatures. Private household permissions require a verified passkey session.
- **Private files:** keep configuration, databases, saved budgets, caches, work directories and keys out of Git. Back up the whole runtime securely; portable exports omit bank connections and encryption/TLS keys. An optional password-protected remote-credential export does not encrypt every financial record. See [portable budgets](../docs/usage.md#portable-budgets) and [backup guidance](../docs/usage.md#local-access-and-private-files).

## Development

Install Node.js 22 or newer for the browser tests; the application has no Node build or React runtime. During iteration run focused regression tests and:

```sh
.venv/bin/python scripts/check_pr.py local --base origin/main
```

Required PR CI runs the complete source suite in parallel on Python 3.15 and 3.15, verifies 100% plugin statement/branch coverage and checks installed wheels. Run exhaustive certification manually when needed:

```sh
.venv/bin/python scripts/check.py
```

The exhaustive command also validates toolkit wheels, genuine historical hosts and generated-plugin configuration/replay matrices. It runs after merge and nightly; local focused checks are sufficient before pushing, with required PR CI providing comprehensive source validation. Use `scripts/check.py --docs` for documentation links and inventory only. See [contributing](CONTRIBUTING.md#tests-and-checks) for the timing target and validation policy, [development verification](../docs/development.md) for previews and troubleshooting, and [usage](../docs/usage.md) for user workflows.

Successful scheduled certification can publish a new declared app version as a stable source release. Existing versions are immutable; push/manual runs do not publish. See the [nightly stable release policy](CONTRIBUTING.md#nightly-stable-releases).

## License

WHAB's code, SDK, bundled plugins, example, documentation and assets use the [MIT License](LICENSE). Commercial use, proprietary plugins and forks are permitted with the required notices. Third-party dependencies, services and institution logos retain their own licenses or terms.

## Transaction tags

[Edit and filter transaction tags](../docs/usage.md#transaction-tags) from the register, Insights or [CLI](plugins/interface/cli/README.md#transaction-tags). Existing budgets need no conversion. An empty catalog starts with the reserved Subscription label. Only explicit changes write custom membership. Keep the whole budget, including its plugin state, together when moving or backing it up.
