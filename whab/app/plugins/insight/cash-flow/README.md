# Cash flow

Enable **Cash flow** under **Settings → Plugins** for the budget, then open
**Insights → Cash flow**. The gallery shows this calendar month. The report
starts with on-budget accounts in the selected currency. Choose a month,
year, preset or inclusive dates and select accounts and expense categories.
Use **Apply** to redraw the diagram. Account and category sections support
partial selection. Selecting none in either list gives an empty report.

The chart pools income by payer before it branches into expense groups and
their categories. Width represents the amount. The accompanying lists show
the same figures in reading order. They do not attribute a purchase to a
particular payer. **Hide amounts** conceals the diagram and the figures.

The balance covers all posted activity in the selected accounts and dates.
Category filters move the remaining net spending into **Excluded spending**
so that filtering cannot inflate the surplus. Account and tag filters change
the scope of the balance itself. Surplus is the difference for this period,
independent of opening balances, envelope availability and savings targets.

Posted expense refunds reduce their own category. A net credit appears on the
incoming side. Income corrections reduce their payer's total. Unclassified
deposits count as income except on credit accounts. Uncategorized purchases
have a separate branch. Each saved split posting counts once. Pending entries,
opening balances and transfers, including card payments, are omitted.
**Shortfall** shows spending in excess of inflows without guessing its source.

This optional read-only plugin needs WHAB 2.113+ and Web 1.94+ for the chart.
No storage, provider, credentials or additional access grants are required.
Disabling it removes the report for this budget without altering the ledger.

## Operation documentation

The [packaged operation contract](src/whab_plugin_cash_flow/operations.json)
describes the aggregate input and balanced output of `reporting.insights` v6.
Use `whab Practice insights plugin cash-flow --month 2026-01` for the selected
month's structured result in an enabled budget.
