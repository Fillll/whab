# Spending pace

Open **Insights → Spending pace** to compare how spending builds up day by day. Choose a focus month and a previous or specific month, or average several months. You can use a trailing average, overlay up to six individual months, average up to 24 individually selected months, or choose an inclusive range of up to 24 months.

The chart compares posted on-budget expenses in one currency. Uncategorized outflows count, and expense refunds reduce spending on their posting day. The current month stops at today. The totals and difference compare the same day in both series. A completed shorter month carries its final total through the remaining days of a longer month. Averages include every selected month, including months with zero spending. The register read is bounded to 30,000 transactions across the requested months. Enable **Spending pace** in the budget’s plugin settings.

## Operation documentation

Read the [packaged operation contract](src/whab_plugin_spending_pace/operations.json) for the read-only Insights hook.

Hover or tap the chart to see cumulative spending for the same calendar day on every line, including cents for USD. Keyboard users can focus the chart, use the arrow keys to change days, and press Home or End to jump. Days beyond a month’s observed activity show **No data yet**.

Use **Accounts** and **Categories** below the chart, then **Apply filters**. All on-budget accounts and expense categories are selected by default, including **Uncategorized**. In Web 1.76, you can clear a whole category group or open its arrow to adjust individual categories. For example, to compare only Food spending, choose **Select none**, check **Food**, then choose **Apply filters**. **Select all** restores every category. Search by group or category name. A group checkbox always changes all its children, even during a search. Selections apply to the focus and comparison months before any average is calculated. A link to the report preserves the selections.
