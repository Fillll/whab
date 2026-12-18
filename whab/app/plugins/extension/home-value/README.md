# Home value

Keep one US home's value current in net worth, using [RentCast](https://www.rentcast.io/api) estimates or a value you type in. Installed with the supported plugin set, disabled by default. Enable it in **Settings → Plugins → Installed**, then restart when asked.

## Set it up

1. Create a RentCast account and an API key. RentCast currently includes 50 free requests a month and charges for more; check its pricing first.
2. Open **Home value → Settings**. Choose a manual Home account in US dollars, or name a new one.
3. Enter the address on one line (street, city, state and ZIP code) and the key, then choose **Save details**.
4. Choose **Update value**, check the first estimate, then choose **Use this value**.

To track a value without RentCast, choose an account and enter the value yourself.

## What happens next

- When you open the budget and the last lookup is more than 30 days old, WHAB asks RentCast for a new estimate. **Update value** asks at any time. A value you typed in also waits 30 days.
- The difference is recorded as one reviewed **Home value update** entry in the **Value changes** category. The account is off budget, so income, spending and assignments don't change. No difference means no entry.
- A change above 25% waits until you confirm it. WHAB reminds you each time you open the budget.
- If RentCast can't answer, the last value and date stay, and the settings page shows what went wrong. WHAB doesn't try again automatically that day.
- If RentCast refuses the key or finds no estimate for the address, automatic lookups pause until you save the details again or **Update value** works.
- WHAB makes at most 10 requests a month for each budget. Failed requests count.
- **Turn off lookups** removes the address and key. The account, its value and its history stay.

An estimate is not an appraisal. RentCast gives a likely range, which the settings page shows beside the value.

## Privacy

The address and key are sent to `api.rentcast.io` over HTTPS for each lookup, directly from this computer and never from the browser page. Both are kept in `~/.config/whab/home-value/`, or in the folder named by `HOME_VALUE_DIR`. Only your user account can read that file, but it is not encrypted. Keep the folder out of source control and shared backups.

The budget file holds the chosen account, the value, its range and dates. It never holds the address or key, so `.whab` exports don't either. On another computer, enter both again. Errors and logs leave them out. The sample budget never makes a request.

## Ownership

The plugin owns the request, its private file and the rules above. It uses public ledger commands to create the account, category and entry. Run its tests from `whab/app/` with `.venv/bin/python -m pytest plugins/extension/home-value/tests`. They use fictional addresses and replies.

## Operation documentation

The packaged [operations.json](src/whab_plugin_home_value/operations.json) documents each settings action with fictional examples, effects, access and retries. Read it offline with `whab-cli describe --plugin home-value`, or add `--json` for structured metadata.
