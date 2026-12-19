"""Two homes, real ledger commands and deliberately interrupted portable saves."""

import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from whab_plugin_property import homes, portfolio
from whab_plugin_property.plugin import register

from whab.plugins import (
    BudgetContext,
    InterfaceContext,
    LedgerService,
    RevisionConflict,
    StoreError,
)


class Fixture:
    def __init__(self, store):
        self.store = store
        self.files = {}
        self.fail = 0
        self.start()

    def start(self):
        self.service = LedgerService(self.store, budget_id="orchard")
        self.budget = BudgetContext("orchard", {}, {}, None, self.files.get, self.write)
        self.context = InterfaceContext(self.service, {}, "sandbox", "orchard", self.budget)
        register(self.context)

    def write(self, key, raw):
        self.fail -= 1
        if self.fail == 0:
            raise StoreError("Injected write failure")
        self.files[key] = raw

    def read(self, which="list", **fields):
        return self.service.query("feature", "personal", parameters={
            "pluginId": "property", "action": which, "parameters": fields})["data"]

    def save(self, action, *, request=None, revision=None, retry=None, **params):
        request = request or str(uuid4())
        fields = {"requestId": request, "budgetId": "orchard", "currency": "USD", **params}
        return self.service.command("feature", "personal",
            {"pluginId": "property", "action": action, "parameters": fields},
            request_id=retry or request, expected_revision=revision or self.service.revision)["data"]["property"]

    def new(self, name="Maple", **fields):
        return self.save("create", name=name, newAccount=name, openingBalance=250000, **fields)

    def get(self, home):
        return self.read("get", propertyId=home["propertyId"])


@pytest.fixture
def sample(store):
    return Fixture(store)


def ref(home):
    return {k: home[k] for k in ("accountId", "propertyId")}


def estimate(home, **overrides):
    return {**ref(home), "date": "2024-12-01", "value": 302501, "author": "Sam",
            "source": "Local appraisal", "rationale": "Recent sales", "link": "https://example.test/estimate", **overrides}


def test_two_homes_bind_once_and_only_apply_deltas(sample, store):
    original = store.workspace("personal", "2024-12")
    first = sample.new(address="Fictional Way", state="WA", purchasePrice=230000, purchaseDate="2021-01-01")
    assert not sample.read()["availableAccounts"]
    second_id = store.add_account("personal", dict(type="property", subtype="home", name="Birch", currency="EUR", balance=5555, onBudget=False))
    assert sample.read()["availableAccounts"][0]["id"] == second_id
    b = sample.save("create", currency="EUR", name="Birch", accountId=second_id)
    assert not store.transactions("personal")
    assert sample.read(search="wAy")["properties"][0]["name"] == "Maple"
    with pytest.raises(StoreError, match="already bound"):
        sample.save("create", name="Duplicate", accountId=second_id, currency="EUR")
    observed = sample.service.revision
    sample.save("edit", **ref(first), county="Practice County", parcelId="M-12")
    with pytest.raises(RevisionConflict):
        sample.save("value", revision=observed, **estimate(first))
    for fields in ({"accountId": second_id}, {"currency": "EUR"}, {"budgetId": "other"}, {"propertyId": "absent"}):
        with pytest.raises(StoreError):
            sample.save("value", **estimate(first, **fields))
    proposal = sample.read("preview", action="value", parameters={"budgetId": "orchard", "currency": "USD", "requestId": "price", **estimate(first)})
    assert proposal["ledgerPayload"]["amount"] == -52501
    assert not store.transactions("personal")
    original_revision = sample.service.revision
    saved = sample.save("value", request="price", **estimate(first))
    assert sample.save("value", request="price", revision=original_revision, **estimate(first)) == saved
    assert saved["valuations"][0]["transactionId"] == store.transactions("personal")[0]["id"]
    without_link = estimate(first)
    del without_link["link"]
    sample.save("value", **without_link)
    assert len(store.transactions("personal")) == 1
    sample.save("value", **estimate(first, value=299000))
    assert sorted(row["amount"] for row in store.transactions("personal")) == [-52501, 3501]
    assert sample.get(b)["balance"] == 5555
    assert sample.read()["totals"] == {"USD":{"balance":299000, "unavailable":0},"EUR":{"balance":5555, "unavailable":0}}
    after = store.workspace("personal", "2024-12")
    assert after["categories"] == original["categories"]
    assert after["summary"] == original["summary"]
    sample.save("archive", **ref(first))
    assert sample.read()["properties"][0]["name"] == "Birch"
    assert len(sample.read(includeArchived=True)["properties"]) == 2
    assert sample.get(first)["valuations"][1]["delta"] == 0
    with pytest.raises(StoreError, match="Archived"):
        sample.save("edit", **ref(first), name="Cannot change")
    with pytest.raises(StoreError, match="already bound"):
        sample.save("create", name="New", accountId=first["accountId"])


def test_periods_and_corrections_preserve_unknowns_and_history(sample):
    home = sample.new(purchaseDate="2020-01-01")
    def period(**fields):
        return sample.save("period_set", **ref(home), **fields)
    record = period(status="owner-occupied", end="2022-01-01")
    first = record["periods"][0]
    assert first["start"] is None
    period(periodId=first["periodId"], status="owner-occupied", start="2021-01-01", end="2022-01-01")
    period(status="moved-out", start="2022-01-02", end="2022-01-03")
    period(status="available", start="2022-01-04", end="2023-03-31")
    period(status="rented", start="2023-04-01", current=True)
    for fields in (dict(start="2022-01-01"), dict(start="2019-01-01"), dict(current=True),
                   dict(start="2024-03-31",end="2024-02-01"), dict(periodId="other"), dict(start="2023-07-01")):
        with pytest.raises(StoreError):
            period(status="rented", **fields)
    assert sample.get(home)["currentStatus"] == "rented"
    sample.save("period_remove", **ref(home), periodId=first["periodId"])
    period(status="owner-occupied")
    saved = sample.save("edit", **ref(home), purchaseDate=None)
    assert len(saved["periods"]) == 4 and len(saved["history"]) == 9
    assert saved["history"][1]["fields"]["end"] == "2022-01-01"
    with pytest.raises(StoreError):
        sample.save("period_remove", **ref(home), periodId=first["periodId"])


@pytest.mark.parametrize("stage", [1, 2])
def test_partial_save_and_reopening_recover_one_exact_change(sample, store, stage):
    sample.fail = stage
    with pytest.raises(StoreError, match="Injected"):
        sample.new(request="one")
    sample.start()
    assert len(sample.read()["properties"]) == len(store.accounts("personal")) == stage - 1
    home = sample.new(request="one")
    assert len(store.accounts("personal")) == 1
    sample.fail = stage
    with pytest.raises(StoreError):
        sample.save("value", request="price", **estimate(home))
    sample.start()
    assert len(sample.get(home)["valuations"]) == len(store.transactions("personal")) == stage - 1
    sample.save("value", request="price", **estimate(home))
    sample.start()
    assert sample.get(home)["balance"] == 302501 and len(store.transactions("personal")) == 1
    with pytest.raises(StoreError, match="different"):
        sample.save("value", request="price", **estimate(home, value=400000))
    sample.fail = 1
    with pytest.raises(StoreError):
        sample.save("edit", **ref(home), address="Uncommitted")
    assert not sample.get(home).get("address")


def test_interrupted_before_ledger_and_corrupt_history(sample, store, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(store, "add_account", lambda *a: (_ for _ in ()).throw(StoreError("Unavailable")))
        with pytest.raises(StoreError):
            sample.new()
    assert not sample.read()["properties"]
    sample.fail = 2
    with pytest.raises(StoreError):
        sample.new()
    pending = json.loads(sample.files[portfolio.FILE])["pending"]
    history = sample.service.query("history", "personal")["data"]
    for change in ({"operation":"add_transaction"}, {"payload":{"name":"Another home"}}):
        with pytest.raises(StoreError, match="verify"):
            portfolio.recovery_result(sample.service, pending | change)
    # More than one page of history between interruption and reopen.
    page = iter([{"entries":[{"requestId":"unrelated"}],"next":"prior"}, history,
                 sample.service.query("history", "personal", parameters={"target":history["entries"][0]["id"]})["data"]])
    stub = SimpleNamespace(query=lambda *args, **kw: {"data": next(page)})
    assert portfolio.recovery_result(stub, pending) == store.accounts("personal")[0]["id"]


def test_reject_invalid_data_and_ineligible_bindings(sample, store, monkeypatch):
    home = sample.new(purchaseDate="2021-01-01")
    with pytest.raises(StoreError, match="nonnegative"):
        homes.amount(-1, "USD")
    original = deepcopy(sample.files)
    for field, value in (("link","http://example.test"),("link","https://user@example.test"),
                         ("link","https://bad:99999"),("date","2022-02-29"),("date","2200-01-01"),
                         ("date","2020-01-01"),("value", -1),("value",True),("value",1.5),("author"," ")):
        with pytest.raises(StoreError):
            sample.save("value", **estimate(home, **{field:value}))
    with pytest.raises(StoreError):
        sample.save("edit", **ref(home), state="XX")
    with pytest.raises(StoreError):
        homes.facts({}, {})
    for flag in ({"source":"imported"}, {"type":"depository"}, {"subtype":"vehicle"}, {"onBudget":True}, {"closed":True}, {"balanceUnknown":True}):
        assert not homes.eligible(store.accounts("personal")[0] | flag)
    with pytest.raises(StoreError):
        sample.save("create", name="Wrong", accountId="unknown")
    assert sample.files == original
    sample.save("value", **estimate(home, link="https://example.test"))
    with pytest.raises(StoreError, match="latest"):
        sample.save("value", **estimate(home, date="2024-11-30"))
    with pytest.raises(StoreError, match="precede"):
        sample.save("edit", **ref(home), purchaseDate="2025-01-01")
    store.update_account("personal", home["accountId"], {"closed":True})
    assert sample.read()["totals"]["USD"]["unavailable"] == 1
    with pytest.raises(StoreError):
        sample.save("value", **estimate(home))
    with pytest.raises(StoreError):
        sample.service.query("feature","demo",parameters={"pluginId":"property","action":"list","parameters":{}})
    monkeypatch.setattr(portfolio,"MAX_BYTES",1)
    with pytest.raises(StoreError, match="limit"):
        sample.save("archive", **ref(home))
    for bad in (b"{",b'{"version":11}', b'{"version":1,"receipts":{},"homes":{"a":{"propertyId":"b"}}}'):
        sample.files[portfolio.FILE] = bad
        with pytest.raises(StoreError, match="Cannot read"):
            sample.read()
