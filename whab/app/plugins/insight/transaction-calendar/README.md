# Transaction calendar

Open **Insights → Transaction calendar** to review cash flow one day at a time. The gallery previews the selected month and the three preceding months. Open a mini calendar to jump straight to that month.

Each calendar day has two bars. Money in includes deposits and refunds. Money out includes purchases and other debits. Both use the largest daily flow in that month as their scale. Only posted transactions on on-budget accounts in the selected currency contribute. Internal transfers and opening balances are excluded.

Select a day to see spending by category and every contributing transaction with its payee, account, category and signed amount. Transactions appear in descending order of absolute amount. Use the arrows beside the date to review adjacent days, including across a month boundary. The report opens on the latest day with activity, or the first day of an empty month. **Open day in Transactions** opens the full register filtered to that date for editing or review. Amount privacy conceals values and bar heights.

The plugin uses the read-only `reporting.insights` v5 contract and needs WHAB 2.97+ and Web 1.78+ for its visual report. Enable **Transaction calendar** in the budget’s plugin settings or run `whab BUDGET plugin enable transaction-calendar` after installation.

## Operation documentation

The [packaged operation contract](src/whab_plugin_transaction_calendar/operations.json) describes the request and output.
