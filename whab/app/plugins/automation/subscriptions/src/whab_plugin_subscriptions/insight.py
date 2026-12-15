"""Aggregate-only reads for Web and CLI. Use plan recency before applying filters."""

from collections import Counter

from whab.plugins import currency_minor_units

from .engine import equivalent


def project(report, month, currency, filters, *, preview=False):
    """Rank estimates and posted charges independently for one currency."""
    result = {"report": "subscriptions", "currency": currency, "currencyMinorUnits": currency_minor_units(currency),
              "month": month, "asOfDate": report["asOfDate"]}
    if preview:
        return {**result, **{key: report[key] for key in ("estimatedMonthly", "actualMonth")},
                "months": [{"month": row["month"], "amount": row["amount"]} for row in report["months"][-6:]],
                "activePlans": sum(plan["active"] for plan in report["subscriptions"]),
                "unknownPlans": sum(plan["active"] and plan["cadence"] == "unknown" for plan in report["subscriptions"])}

    months = {row["month"]: 0 for row in report["months"]}
    choices = {key: set() for key in ("category", "payee", "account", "cadence")}
    selected = {key: set(values) for key, values in filters.items()}
    estimates, actuals = ({"category": Counter(), "payee": Counter()} for _ in range(2))
    annual = active = unknown = 0
    for plan in report["subscriptions"]:
        counted = False
        for payment in plan["charges"]:
            period = payment["date"][:7]
            latest = plan["active"] and payment["date"] == plan["date"]
            if not latest and period not in months:
                continue
            labels = {"category": payment["category"], "account": payment["account"],
                      "payee": payment["merchant"] or "(No payee)", "cadence": plan["cadence"]}
            for key, values in choices.items():
                values.add(labels[key])
            if any(labels[key] not in values for key, values in selected.items()):
                continue
            if period in months:
                months[period] += payment["amount"]
            if period == month:
                for key, totals in actuals.items():
                    totals[labels[key]] += payment["amount"]
            if latest:
                counted = True
                if plan["cadence"] != "unknown":
                    monthly = equivalent(payment["amount"], plan["cadence"])
                    annual += equivalent(payment["amount"], plan["cadence"], 12)
                    for key, totals in estimates.items():
                        totals[labels[key]] += monthly
        active += counted
        unknown += counted and plan["cadence"] == "unknown"

    def ranked(key):
        rows = [{"name": label, "estimatedMonthly": estimates[key].get(label), "actualMonth": actuals[key][label]}
                for label in estimates[key].keys() | actuals[key].keys()]
        return sorted(rows, key=lambda row: (-(row["estimatedMonthly"] or 0), -row["actualMonth"], row["name"]))

    return {
        **result, "activePlans": active, "unknownPlans": unknown,
        "estimatedMonthly": sum(estimates["category"].values()), "estimatedAnnual": annual,
        "actualMonth": months[month], "byCategory": ranked("category"), "byPayee": ranked("payee"),
        "months": [{"month": key, "amount": value} for key, value in months.items()],
        "choices": {key: sorted(values, key=lambda s: (s.casefold(), s)) for key, values in choices.items()},
    }
