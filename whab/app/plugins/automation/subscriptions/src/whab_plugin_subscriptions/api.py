"""Public v1 subscription tools and optional in-process inference integration."""

from dataclasses import replace
from datetime import date

from whab.plugins import FeatureOperations, StoreError

from .engine import (
    CADENCES,
    DEFAULTS,
    digest,
    excluded,
    fingerprint,
    pattern,
    positive,
    valid_decision,
)
from .engine import (
    Engine as LabelStore,
)
from .insight import project

__all__ = ["CADENCES", "DEFAULTS", "LabelStore", "Subscriptions", "digest", "excluded",
           "fingerprint", "install_ai", "pattern", "valid_decision"]


def scope(parameters):
    if type(parameters) is not dict or not {"month", "currency"} <= parameters.keys():
        raise StoreError("Choose a month and currency.")
    month, currency = parameters["month"], parameters["currency"]
    try:
        if (type(month) is not str or len(month) != 7
                or not "1900-01" <= month <= "2200-12"
                or type(currency) is not str or len(currency) != 3
                or not currency.isascii() or not currency.isupper() or not currency.isalpha()):
            raise ValueError()
        date.fromisoformat(month + "-01")
    except ValueError:
        raise StoreError("Choose a valid month and currency.") from None
    return month, currency


class Subscriptions:
    """Budget-scoped labels/reports; inference can attach through install_ai only."""

    def __init__(self, context):
        self.context, self.ai = context, None
        self._tag_cache = {}
        context.service.register_feature("subscriptions", FeatureOperations(
            queries=("report",), commands=("set_label",),
            query=self.query, command=self.command, adapter=self,
        ))

    def budget(self, workspace):
        base = self.context.budget
        if base is None:
            raise StoreError("Open subscriptions on the local budget host.")
        return replace(base,
            read_file=lambda name: base.read_file("demo/" + name),
            write_file=lambda name, raw: base.write_file("demo/" + name, raw),
        ) if workspace == "demo" else base

    def snapshot(self, workspace):
        # Subscription labels only need public ledger rows. A portable export
        # also serializes unrelated budget data and can exceed transfer limits.
        service = self.context.service
        with service.operation_lock:
            data = {key: service.query(key, workspace)["data"]
                    for key in ("accounts", "categories", "transactions")}
            snapshot = {"revision": service.revision, "data": data}
        accounts = {row["id"]: row for row in data["accounts"]}
        categories = {row["id"]: row for row in data["categories"]}
        rows = [{**row, "currency": accounts[row["accountId"]]["currency"],
                 "categoryKind": categories.get(row.get("categoryId"), {}).get("kind", "expense")}
                for row in data["transactions"] if not row.get("deleted")]
        return snapshot, rows

    def transaction_tags(self, workspace, *, ids=(), adding=False, actor=None, cadence=None, save=False, history=False, audit=None):
        """Local adapter. Resolve labels and edits with the same matching rules as the report."""
        budget = self.budget(workspace)
        if not ids and not history:
            key = self.context.service.revision, budget.read_file("subscriptions.json")
            cached = self._tag_cache.get(workspace)
            if cached and key == cached[0]:
                return cached[1]
        engine = LabelStore(budget)
        if history:
            return engine.saved.get("tagHistory", [])
        labels = engine.saved["labels"]
        if not labels and not ids:
            return []
        if ids and self.ai is not None:
            self.ai.require_idle(workspace)
        # Query a narrow payment projection. No merchant or ledger dump crosses
        # the adapter boundary and no inference provider is consulted.
        rows = self.context.service.tag_rows(workspace, list(labels.keys() | set(ids)), True)
        manual = engine.manual_index(rows)
        if not ids:
            active = [row["id"] for row in rows if not excluded(row) and positive(engine.label(row, manual))]
            self._tag_cache[workspace] = (key, active)
            return active
        wanted = set(ids)
        targets = {row["id"]: row for row in rows if row["id"] in wanted}
        if len(targets) != len(ids) or any(excluded(row) for row in targets.values()):
            raise StoreError("Choose posted expenses for Subscription.")
        start = len(engine.saved.get("tagHistory", []))
        for row in targets.values():
            current = engine.label(row, manual)
            interval = cadence or (current["decision"]["cadence"] if current else "unknown")
            decision = {"isSubscription": adding, "cadence": interval, "score": 1}
            if not valid_decision(decision):
                raise StoreError("Invalid subscription billing interval.")
            engine.put(row, decision, "manual", actor=actor, manual=manual, audit=audit)
        if save:
            engine.write()
        return engine.saved.get("tagHistory", [])[start:]

    def subscription_insight(self, workspace, month, currency, filters, tags, *, preview=False):
        """Aggregate-only read for the local interface and the fixed household budget."""
        if preview and (filters or tags):
            raise StoreError("Preview uses all plans. Open the report to filter.")
        with self.context.service.operation_lock:
            engine = LabelStore(self.budget(workspace))
            # An unlabelled budget has no plan candidates. Opening Insights
            # should not scan the entire register to display an empty tile.
            if engine.saved["labels"]:
                snapshot, rows = self.snapshot(workspace)
                accounts, categories = snapshot["data"]["accounts"], snapshot["data"]["categories"]
            else:
                rows, accounts, categories = (), (), ()
            revision = self.context.service.revision
        report = engine.report(rows, accounts, categories, month, currency, insight=True)
        if tags:
            plans = report["subscriptions"]
            ids = [charge["id"] for plan in plans for charge in plan["charges"]]
            matched = set(self.context.service.tagged_subscriptions(workspace, tags, ids))
            for plan in plans:
                plan["charges"] = [charge for charge in plan["charges"] if charge["id"] in matched]
        return {"budgetId": self.context.budget_id, "revision": revision,
                "data": project(report, month, currency, filters, preview=preview)}

    def query(self, workspace, action, parameters):
        if set(parameters) != {"month", "currency"}:
            raise StoreError("Invalid subscription report fields.")
        month, currency = scope(parameters)
        snapshot, rows = self.snapshot(workspace)
        report = LabelStore(self.budget(workspace)).report(
            rows, snapshot["data"]["accounts"], snapshot["data"]["categories"], month, currency,
        )
        # Provider settings are local, separate from the agent-facing report.
        return {key: value for key, value in report.items() if key != "config"}

    def command(self, workspace, action, parameters):
        if (set(parameters) != {"transactionId", "fingerprint", "isSubscription", "cadence"}
                or type(parameters["transactionId"]) is not str
                or type(parameters["fingerprint"]) is not str):
            raise StoreError("Invalid subscription label fields.")
        if self.ai is not None:
            self.ai.require_idle(workspace)
        _, rows = self.snapshot(workspace)
        store = LabelStore(self.budget(workspace))
        store.override(rows, parameters["transactionId"], parameters["fingerprint"], {
            "isSubscription": parameters["isSubscription"], "cadence": parameters["cadence"], "score": 1,
        })
        return {"saved": True, "scope": "matching-payments-in-account"}


def install_ai(service, factory):
    """Attach an explicitly selected companion to the existing saved namespace.

    The companion receives the public budget context through this API, preserving
    historical profiles, connection references, labels and job receipts in place.
    """
    subscriptions = service.feature_adapter("subscriptions")
    if subscriptions.ai is not None:
        raise StoreError("A subscription classifier is already enabled.")
    subscriptions.ai = factory(subscriptions.context)
