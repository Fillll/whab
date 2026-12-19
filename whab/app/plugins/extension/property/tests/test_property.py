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
        self.budget = BudgetContext("orchard", {}, {}, None, self.files.get, self.write, self.files.pop)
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


def posted(sample, amount=10000, *, name="River", currency="USD", memo="Maple road", **extra):
    account = sample.store.add_account("personal", dict(type="depository", subtype="checking",
        name=name, currency=currency, balance=500000, onBudget=True))
    return sample.store.add_transaction("personal", dict(accountId=account, date="2024-03-02",
        amount=amount, merchant="Practice lender", note=memo, categoryId=None, **extra))


def allocation(sample, home, transaction, amount, kind="repair", *, preview=False, **fields):
    request = str(uuid4())
    params = {**ref(home), "amount":amount, "transactionId":transaction, "review":"confirmed",
              "lines":[{"kind":kind, "amount":amount}], **fields}
    result = sample.read("preview", action="payment_set",
        parameters={"budgetId":"orchard", "requestId":request, "currency":"USD", **params})
    if preview:
        return result
    return sample.save("payment_set", request=request, confirm=result["review"]["confirm"], **params)["payments"][-1]


def test_register_candidates_refunds_projects_mortgage_and_escrow(sample):
    maple, birch = sample.new(address="Maple road"), sample.new("Birch")
    loan = sample.store.add_account("personal", dict(type="loan",subtype="mortgage",
        name="Practice loan",currency="USD",balance=110000,onBudget=False))
    tx = posted(sample)
    rent = posted(sample, -80000, name="Resident")
    repair = posted(sample, 5000, name="Materials")
    refund = posted(sample, -1000, name="Return")
    bill = posted(sample, 3000, name="Policy")
    posted(sample, 2000, name="Foreign", currency="EUR")
    before = sample.store.transactions("personal")
    assert sample.read("activity",**ref(maple))["equity"] is None
    sample.save("mortgage_set", **ref(maple), mortgageId=loan)
    with pytest.raises(StoreError,match="available mortgage"):
        sample.save("mortgage_set", **ref(birch), mortgageId=loan)
    assert sample.read("candidates",**ref(maple),address=True, memo="MAPLE")["total"] == 5
    for filters in ({"category":"another"},{"tag":"Skip"},{"memo":"else"},{"offset":50}):
        assert not sample.read("candidates",**ref(maple), **filters)["matches"]
    with pytest.raises(StoreError,match="address"):
        sample.read("candidates",**ref(birch),address=True)
    base = {"name":"Kitchen","kind":"improvement","date":"2024-01-01","review":"pending","cost":4500}
    project = sample.save("project_set",**ref(maple),**base)["projects"][0]["projectId"]
    sample.save("project_set",**ref(maple),**base,projectId=project,inService="2024-03-01")
    with pytest.raises(StoreError,match="in-service"):
        sample.save("project_set",**ref(maple),**base,inService="2022-01-01")
    parts = [dict(kind=k,amount=n) for k,n in (("principal",4000),("extra-principal",500),
             ("interest",3000),("escrow",2000),("fees",500))]
    assert allocation(sample,maple,tx,10000,lines=parts)["mortgageId"] == loan
    allocation(sample,maple,rent,80000,"rent")
    charge = allocation(sample,maple,repair,4100,projectId=project)
    allocation(sample,maple,repair,4000,projectId=project,paymentId=charge["paymentId"])
    allocation(sample,birch,repair,1000)
    reversal = allocation(sample,maple,refund,1000,refundOf=charge["paymentId"], projectId=project)
    fields = dict(payee="County",period="2024",source="Practice statement",reference="Maple tax 24")
    entry = sample.save("disbursement_set", **ref(maple),kind="county-tax",amount=1245,
                        date="2024-02-01",**fields)["disbursements"][0]
    with pytest.raises(StoreError, match="already recorded"):
        allocation(sample,maple,bill,3000,"county-tax", **fields)
    allocation(sample,maple,bill,3000,"insurance", **(fields|dict(reference="Policy A")))
    report = sample.read("activity", **ref(maple))
    assert report["equity"] == 140000 and report["principalReduction"] == 4500
    assert report["actualTaxes"] == 1245 and report["actualInsurance"] == 3000
    assert report["escrowDeposits"] == 2000 and report["cashFlow"] == 64000
    assert report["projects"][0]["netPaid"] == 3000 and report["projects"][0]["cost"] == 4500
    assert sample.read("candidates",**ref(maple),transactionId=repair)["matches"][0]["remaining"] == 0
    assert sample.store.transactions("personal") == before
    for action, fields in (("project_remove",dict(projectId=project)),("payment_remove",dict(paymentId=charge["paymentId"]))):
        with pytest.raises(StoreError,match="linked"):
            sample.save(action,**ref(maple),**fields)
    for payment in (reversal,charge):
        sample.save("payment_remove", **ref(maple), paymentId=payment["paymentId"])
    sample.save("project_remove", **ref(maple), projectId=project)
    sample.save("mortgage_set",**ref(maple),mortgageId=None)
    sample.save("disbursement_remove",**ref(maple),disbursementId=entry["disbursementId"])
    assert sample.read("activity",**ref(maple))["actualTaxes"]==0


def reject_payment(sample, home, message, transaction, amount, kind, **fields):
    params = {**ref(home), "amount": amount, "transactionId": transaction, "review": "confirmed",
              "lines": [{"kind": kind, "amount": amount}], **fields}
    with pytest.raises(StoreError, match=message):
        sample.read("preview", action="payment_set", parameters={
            "budgetId": "orchard", "requestId": "rejected", "currency": "USD", **params})
    with pytest.raises(StoreError, match=message):
        sample.save("payment_set", confirm="f" * 64, **params)


def test_cannot_turn_a_payment_with_refunds_into_a_refund(sample):
    home = sample.new()
    first = allocation(sample, home, posted(sample, 4000), 4000)
    second = allocation(sample, home, posted(sample, 4000, name="Tools"), 4000)
    allocation(sample, home, posted(sample, -2000, name="Return"), 2000, refundOf=second["paymentId"])
    replacement = posted(sample, -4000, name="Credit")
    before = sample.get(home)
    activity = sample.read("activity", **ref(home))
    assert activity["breakdown"] == {"repair": 6000}
    reject_payment(sample, home, "already has refunds", replacement, 4000, "repair",
                   paymentId=second["paymentId"], refundOf=first["paymentId"])
    sample.start()
    assert sample.get(home) == before
    assert sample.read("activity", **ref(home)) == activity


def test_rent_and_refunded_rent_stay_out_of_project_costs(sample):
    home = sample.new()
    project = sample.save("project_set", **ref(home), name="Roof", kind="improvement",
                          date="2024-02-01", review="confirmed", cost=9000)["projects"][0]["projectId"]
    rent = posted(sample, -7000)
    returned = posted(sample, 2000, name="Rent credit")
    reject_payment(sample, home, "separate from projects", rent, 7000, "rent", projectId=project)
    original = allocation(sample, home, rent, 7000, "rent")
    reject_payment(sample, home, "separate from projects", returned, 2000, "rent",
                   projectId=project, refundOf=original["paymentId"])
    allocation(sample, home, returned, 2000, "rent", refundOf=original["paymentId"])
    sample.start()
    report = sample.read("activity", **ref(home))
    assert report["cashFlow"] == 5000 and report["projects"][0]["netPaid"] == 0
    assert len(report["payments"]) == 2
    cost = allocation(sample, home, posted(sample, 3000, name="Tools"), 3000, projectId=project)
    allocation(sample, home, posted(sample, -500, name="Return"), 500,
               projectId=project, refundOf=cost["paymentId"])
    sample.start()
    report = sample.read("activity", **ref(home))
    assert report["cashFlow"] == 2500 and report["projects"][0]["netPaid"] == 2500


def test_allocation_correction_guards(sample):
    home = sample.new()
    second = sample.new("Pine")
    tx, reverse = posted(sample), posted(sample,-10000,name="Return")
    with pytest.raises(StoreError,match="own Home"):
        sample.read("activity",propertyId=home["propertyId"],accountId=second["accountId"])
    with pytest.raises(StoreError,match="review code"):
        sample.save("payment_set",**ref(home),transactionId=tx,amount=400,lines=[dict(kind="repair",amount=400)],
                    review="pending",confirm="f"*64)
    for key, amount, fields, detail in (
        ("other",200,{},"posted"), (tx,10001,{},"exceed"), (tx,500,dict(kind="rent"),"inflow"),
        (tx,500,dict(lines=[dict(kind="repair",amount=400)]),"add up"),
        (tx,600,dict(lines=[dict(kind="rent",amount=500),dict(kind="fees",amount=100)]),"separate"),
        (tx,500,dict(kind="county-tax"),"payee"),(tx,500,dict(projectId="missing"),"project ID"),
    ):
        with pytest.raises(StoreError,match=detail):
            allocation(sample,home,key,amount,**fields)
    first = allocation(sample,home,tx,400)
    with pytest.raises(StoreError,match="already linked"):
        allocation(sample,home,tx,200)
    with pytest.raises(StoreError,match="exceed"):
        allocation(sample,second,tx,9601)
    with pytest.raises(StoreError,match="exceed"):
        allocation(sample,home,reverse,401,refundOf=first["paymentId"])
    back = allocation(sample,home,reverse,400,refundOf=first["paymentId"])
    t = posted(sample, -400, name="Other")
    with pytest.raises(StoreError,match="original payment"):
        allocation(sample,home,t,400,refundOf=back["paymentId"])
    proj = sample.save("project_set",**ref(home),name="Tile",kind="repair",review="confirmed",date="2024-03-01")["projects"][0]
    with pytest.raises(StoreError,match="original project"):
        allocation(sample,home,tx,400,paymentId=first["paymentId"],projectId=proj["projectId"])
    assert sample.read("activity",**ref(home))["cashFlow"] == 0
    sample.store.edit_transaction_details("personal",tx,{"merchant":"Corrected"})
    report = sample.read("activity",**ref(home))
    assert report["unverified"] == 2 and report["cashFlow"] == 0


def fixture_pdf(width=100):
    from io import BytesIO

    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=width,height=80)
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def document_fields(home, **more):
    return {**ref(home), "budgetId":"orchard", "requestId":"attach", "currency":"USD",
            "kind":"closing", "target":"property", "targetId":home["propertyId"], "filename":"maple.pdf", **more}


def test_private_documents_and_isolation(sample):
    home = sample.new()
    a = sample.service.feature_adapter("property")
    upload, read = a["upload"], a["download"]
    fields = document_fields(home)
    pdf = fixture_pdf()
    def save(data,preview=False,**overrides):
        return upload(data,fields|overrides,sample.service.revision,preview)
    for data in (b"not a PDF", b"%PDF-not-valid", b"%PDF-"+b"x"*5242880):
        with pytest.raises(StoreError):
            save(data)
    with pytest.raises(StoreError,match="own ID"):
        save(pdf,targetId="another")
    with pytest.raises(StoreError):
        save(pdf,filename="../bad.pdf")
    with pytest.raises(StoreError,match="private file"):
        sample.save("document_attach", **(fields|dict(digest="0"*64)))
    assert save(pdf,True)["data"]["proposed"]["documents"][0]["size"] == len(pdf)
    assert not sample.read("documents",**ref(home))["documents"]
    doc = save(pdf)["data"]["property"]["documents"][0]
    row = doc["documentId"]
    with pytest.raises(StoreError,match="already linked"):
        save(pdf, requestId="again")
    assert read(home["propertyId"],home["accountId"],row)[0] == pdf
    project = sample.save("project_set",**ref(home), name="Tile",kind="repair",review="confirmed",date="2024-03-01")["projects"][0]
    save(fixture_pdf(90),target="project",targetId=project["projectId"],requestId="project")
    other = sample.new("Pine")
    with pytest.raises(StoreError):
        read(other["propertyId"],other["accountId"],row)
    with pytest.raises(StoreError):
        save(pdf,target="project",targetId=project["projectId"],requestId="cross",**ref(other))
    key = f"evidence/{row}.pdf"
    sample.files[key]=fixture_pdf(55)
    with pytest.raises(StoreError,match="no longer matches"):
        read(home["propertyId"],home["accountId"],row)
    sample.files[key]=pdf
    sample.save("document_unlink",**ref(home),documentId=row)
    assert key not in sample.files and len(sample.get(home)["documents"])==1


@pytest.mark.parametrize("fail", [2,3])
def test_interrupted_file_changes(sample,fail):
    home = sample.new()
    pdf = fixture_pdf()
    fields = document_fields(home)
    def write():
        return sample.service.feature_adapter("property")["upload"](pdf,fields,sample.service.revision,False)
    sample.fail=fail
    with pytest.raises(StoreError):
        write()
    sample.start()
    assert len(sample.get(home)["documents"] if fail==3 else sample.get(home).get("documents",[]))==fail-2
    if fail==3:
        key = next(k for k in sample.files if k.endswith(".pdf"))
        sample.files[key]=b"unverified"
        with pytest.raises(StoreError,match="saved PDF"):
            sample.get(home)
        sample.files[key]=pdf
    doc=write()["data"]["property"]["documents"][0]
    sample.fail=2
    with pytest.raises(StoreError):
        sample.save("document_unlink",**ref(home),documentId=doc["documentId"])
    sample.start()
    assert not sample.get(home)["documents"]


def worksheet(**overrides):
    return dict({"year":2025, "source":"Practice review", "land":5000000, "closingCosts":500000,
                 "conversionDate":"2024-05-01", "conversionValue":21000000, "conversionLand":4000000,
                 "conversionBuildingBasis":19000000, "rentalIncome":2400000, "rentalExpenses":2300000,
                 "buildingDepreciation":650000, "applianceDepreciation":75000, "carryover":2000,
                 "improvements":[], "depreciationAllowed":1500000, "depreciationAllowable":1800000,
                 "filingStatus":"single", "taxableIncome":8000000, "gainRate":1500,
                 "depreciationRate":2500, "stateRate":500}, **overrides)


def scenario(home, **overrides):
    return {**ref(home), "year":2025, "saleDate":"2025-10-20", "price":60000000, "sellingCosts":3000000,
            "payoff":10000000, "relief":"none", **overrides}


def annual_home(sample):
    home = sample.new(state="OR",county="Practice County",purchaseDate="2020-01-05",
                      purchasePrice=24000000,purchaseSource="Practice contract")
    sample.save("period_set",**ref(home),status="owner-occupied",start="2020-01-05",end="2024-04-30")
    sample.save("period_set",**ref(home),status="available",start="2024-05-01",end="2025-01-31")
    sample.save("period_set",**ref(home),status="rented",start="2025-02-01",end="2025-12-31")
    return home


def test_annual_packet_and_unposted_sale(sample):
    home = annual_home(sample)
    project = dict(name="Roof",kind="improvement",review="confirmed",source="Practice invoice",
                   date="2024-01-02",inService="2024-02-05",cost=1000000)
    roof=sample.save("project_set",**ref(home),**project)["projects"][0]["projectId"]
    sample.save("project_set",**ref(home),**(project|{"kind":"appliance","name":"Stove"}))
    account=sample.store.add_account("personal",dict(name="Practice",type="depository",subtype="checking",
                                      currency="USD",balance=4000000,onBudget=True))
    def register(when, amount, kind):
        tx=sample.store.add_transaction("personal",dict(accountId=account,date=when,amount=amount,
            merchant="Practice supplier",categoryId=None))
        return allocation(sample,home,tx,abs(amount),kind,**({"projectId": roof} if kind == "repair" else {}))
    register("2024-12-31",600,"hoa")
    register("2025-01-01",2000,"escrow")
    register("2025-02-01",-50000,"rent")
    charge=register("2025-12-31",900,"repair")
    sample.save("disbursement_set",**ref(home),kind="county-tax",amount=400,date="2025-01-12",
                payee="Practice",period="2024",reference="Q1",source="Practice bill")
    attach = sample.service.feature_adapter("property")["upload"]
    attach(fixture_pdf(),document_fields(home,target="payment",targetId=charge["paymentId"]),sample.service.revision,False)
    before=sample.store.transactions("personal")
    params=worksheet(**ref(home),improvements=[roof])
    rev=sample.service.revision
    proposed=sample.read("preview",action="worksheet_set",parameters={**params,"budgetId":"orchard",
                        "currency":"USD","requestId":"annual-review"})
    assert proposed["ledgerOperation"] is None and proposed["review"]["basis"]["adjusted"]==23700000
    assert "worksheets" not in sample.get(home)
    saved=sample.save("worksheet_set",**params,request="annual-review",revision=rev)
    assert sample.save("worksheet_set",**params,request="annual-review",revision=rev)==saved
    with pytest.raises(RevisionConflict):
        sample.save("worksheet_remove",**ref(home),year=2025,revision=rev)
    with pytest.raises(StoreError,match="annual worksheets"):
        sample.save("project_remove",**ref(home),projectId=roof)
    sample.start()
    data=sample.read("report",**ref(home),year=2025)
    assert data==proposed["review"] and not data["missing"]
    assert sum(p["netPaid"] for p in data["projects"]) == 900
    assert data["cash"]["cashFlow"]==47100 and data["cash"]["actualTaxes"]==400
    assert data["cash"]["escrowDeposits"]==2000 and data["cash"]["reviewExpenses"]==1300
    assert data["rental"]["result"]==-625000 and data["rental"]["carryover"]==2000
    assert data["basis"]["conversionDepreciable"]==17000000 and data["basis"]["building"]==19000000
    assert data["basis"]["depreciation"]==1800000 and data["basis"]["improvements"]==1000000
    assert data["occupancy"]["availableDays"]==31 and data["occupancy"]["rentedDays"]==334
    assert data["documents"][0]["targetId"]==charge["paymentId"] and len(data["payments"])==3
    assert sample.read("export",**ref(home),year=2025)["properties"]==[data]
    files=sample.files.copy()
    sale=sample.read("sale",**scenario(home,relief="full",nonqualifiedGain=1000000))
    assert sale["amountRealized"]==57000000 and sale["proceeds"]==47000000
    assert sale["gain"]==33300000 and sale["depreciationGain"]==1800000
    assert sale["excluded"]==25000000 and sale["taxableGain"]==8300000 and sale["otherGain"]==6500000
    assert sale["federalTax"]==1425000 and sale["stateTax"]==415000 and sale["afterTax"]==45160000
    another=sample.read("sale",**scenario(home,payoff=0))
    unknown_debt = scenario(home)
    del unknown_debt["payoff"]
    estimate_no_debt = sample.read("sale", **unknown_debt)
    assert estimate_no_debt["proceeds"] is None and estimate_no_debt["afterTax"] is None
    assert estimate_no_debt["estimatedTax"] == another["estimatedTax"]
    assert another["proceeds"]==57000000 and another["gain"]==sale["gain"] and another["excluded"]==0
    assert sample.files==files and sample.store.transactions("personal")==before
    sample.save("worksheet_set",**(params|{"filingStatus":"joint"}))
    joint=sample.read("sale",**scenario(home,relief="full",nonqualifiedGain=1000000))
    assert joint["excluded"]==30500000 and joint["taxableGain"]==2800000
    sample.save("project_set",**ref(home),**(project|{"projectId":roof,"review":"needs-review"}))
    assert sample.read("report",**ref(home),year=2025)["basis"]["adjusted"] is None
    sample.save("worksheet_remove",**ref(home),year=2025)
    assert sample.read("report",**ref(home),year=2025)["worksheet"]=={}
    with pytest.raises(StoreError,match="no worksheet"):
        sample.save("worksheet_remove",**ref(home),year=2025)


def test_annual_isolation_unknowns_and_review(sample):
    first=annual_home(sample)
    second=sample.new("Birch")
    sample.new("Elm",currency="EUR")
    sample.new("Future",purchaseDate="2025-07-01")
    sample.save("worksheet_set",**ref(first),**worksheet())
    sample.save("archive",**ref(first))
    with pytest.raises(StoreError,match="own Home"):
        sample.read("report",propertyId=first["propertyId"],accountId=second["accountId"],year=2025)
    with pytest.raises(StoreError,match="Archived"):
        sample.save("worksheet_set",**ref(first),**worksheet())
    for scope in ({},{"portfolio":False},{"portfolio":True,**ref(first)},{"propertyId":second["propertyId"]}):
        with pytest.raises(StoreError,match="documented"):
            sample.read("export",year=2025,**scope)
    assert len(sample.read("portfolio",year=2024)["properties"])==3
    packet=sample.read("export",portfolio=True,year=2025)
    assert set(packet["totals"])=={"USD","EUR"}
    assert packet["totals"]["USD"]["adjustedBasis"] is None and packet["totals"]["USD"]["rentalResult"] is None
    assert len(packet["properties"])==4 and "pdf" not in json.dumps(packet)
    assert sample.read("portfolio",year=2025)["totals"]==packet["totals"]
    params=scenario(second)
    for key in ("sellingCosts","payoff"):
        params.pop(key)
    empty=sample.read("sale",**params)
    assert empty["proceeds"] is None and empty["gain"] is None and empty["missing"]
    bad=sample.read("report",**ref(second),year=2025)
    assert bad["rental"]["result"] is None and bad["occupancy"]["ownerDays"] is None
    sample.save("period_set",**ref(second),status="rented",start="2023-05-02")
    assert sample.read("report",**ref(second),year=2025)["occupancy"]["rentedDays"] is None
    for when in ("2025-02-29","2024-12-31"):
        with pytest.raises(StoreError,match="sale date"):
            sample.read("sale",**scenario(second,saleDate=when))
    with pytest.raises(StoreError,match="documented"):
        sample.save("worksheet_set",**ref(second),**worksheet(depreciationRate=2501))
    for index,(fields, message) in enumerate(((dict(land=30000000),"Land"),(dict(conversionLand=30000000),"Land"),
            (dict(conversionDate="2019-10-01"),"Conversion"),(dict(year=2018),"purchase"))):
        home=sample.new(f"Review {index}",purchasePrice=11000000,purchaseDate="2020-01-01")
        with pytest.raises(StoreError,match=message):
            sample.save("worksheet_set",**ref(home),**worksheet(**fields))
    proj=sample.save("project_set",**ref(second),name="Paint",kind="repair",date="2024-01-01",review="confirmed")
    with pytest.raises(StoreError,match="confirmed capital"):
        sample.save("worksheet_set",**ref(second),**worksheet(improvements=[proj["projects"][0]["projectId"]]))
    with pytest.raises(StoreError,match="project ID"):
        sample.save("worksheet_set",**ref(second),**worksheet(improvements=["absent"]))


def test_scenario_limits_and_no_automatic_loss_credit(sample):
    from datetime import date

    from whab_plugin_property.sale import years_before
    assert years_before(date(2024,2,29),1)=="2023-02-28"
    home=annual_home(sample)
    def assess(**changes):
        return sample.read("sale",**scenario(home,**changes))
    sample.save("worksheet_set",**ref(home),**worksheet())
    assert assess(price=15000000)["taxableGain"] is None
    blank=scenario(home)
    del blank["relief"]
    assert sample.read("sale",**blank)["taxableGain"] is None
    assert assess(relief="full")["excluded"] is None
    with pytest.raises(StoreError,match="nonqualified"):
        assess(nonqualifiedGain=1)
    assert assess(saleDate="2025-01-01",price=25700000)["estimatedTax"]==0
    for omit in ("filingStatus","gainRate","stateRate","taxableIncome","depreciationRate"):
        fields=worksheet()
        fields.pop(omit)
        sample.save("worksheet_set",**ref(home),**fields)
        assert assess()["estimatedTax"] is None
    sample.save("worksheet_set",**ref(home),**worksheet(filingStatus="surviving"))
    assert assess(relief="full",nonqualifiedGain=0)["excluded"] is None
    sample.save("worksheet_set",**ref(home),**worksheet(conversionDate="2025-12-01"))
    assert assess()["gain"] is None
    sample.save("worksheet_set",**ref(home),**worksheet(depreciationAllowed=99999999))
    assert assess()["adjustedBasis"] is None
    recent=sample.new("Late",purchasePrice=20000000,purchaseDate="2025-01-01")
    sample.save("worksheet_set",**ref(recent),**worksheet(conversionDate="2025-07-01"))
    assert sample.read("sale",**scenario(recent))["taxableGain"] is None
    state=sample.read("report",**ref(home),year=2025)
    assert state["basis"]["adjusted"] is None
    key=posted(sample,50000)
    allocation(sample,home,key,30000,review="pending")
    sample.store.edit_transaction_details("personal",key,{"merchant":"Practice edit"})
    report=sample.read("report",**ref(home),year=2024)
    assert report["cash"]["unverified"]==1 and report["cash"]["cashFlow"]==0


def rejected_change(sample, action, fields, message):
    with pytest.raises(StoreError, match=message):
        sample.read("preview", action=action, parameters={
            **fields, "budgetId": "orchard", "currency": "USD", "requestId": "review-only"})
    with pytest.raises(StoreError, match=message):
        sample.save(action, **fields)


def test_purchase_corrections_preserve_saved_worksheet_chronology(sample):
    home = sample.new(state="OR", purchaseDate="2020-01-01", purchasePrice=24000000)
    scope = ref(home)
    sample.save("worksheet_set", **scope, **worksheet(conversionDate="2021-01-01"))
    sample.save("worksheet_set", **scope, year=2024, source="Practice records")
    saved = sample.get(home)
    report = sample.read("report", **scope, year=2025)
    portfolio = sample.read("portfolio", year=2025)
    sale = sample.read("sale", **scenario(home))
    assert report["basis"]["conversionDepreciable"] == 17000000
    assert report["basis"]["adjusted"] == 22700000 and sale["estimatedTax"] == 7040000
    for change in ({"purchaseDate": "2022-01-01"}, {"purchaseDate": "2026-01-01"}, {"purchasePrice": 4500000}):
        rejected_change(sample, "edit", scope | change, "Correct or remove the 20.. worksheet")
    sample.start()
    assert sample.get(home) == saved
    assert sample.read("report", **scope, year=2025) == report
    assert sample.read("portfolio", year=2025) == portfolio
    assert sample.read("export", **scope, year=2025)["properties"] == [report]
    assert sample.read("export", portfolio=True, year=2025)["properties"] == [report]
    assert sample.read("sale", **scenario(home)) == sale
    sample.save("edit", **scope, purchaseDate="2021-01-01")
    assert sample.get(home)["purchaseDate"] == "2021-01-01"


def test_acquisition_bounds_improvements_even_after_project_corrections(sample):
    home = sample.new(state="OR", purchaseDate="2020-01-01", purchasePrice=24000000)
    scope = ref(home)
    historical = dict(name="Roof", kind="improvement", review="confirmed", source="Practice invoice",
                      date="2017-01-01", inService="2017-01-02", cost=1000000)
    roof = sample.save("project_set", **scope, **historical)["projects"][0]["projectId"]
    fields = worksheet(**scope, improvements=[roof])
    rejected_change(sample, "worksheet_set", fields, "in-service date from purchase")
    sample.save("worksheet_set", **scope, **worksheet())
    sample.start()
    report = sample.read("report", **scope, year=2025)
    assert not report["projects"][0]["eligible"] and report["basis"]["adjusted"] == 22700000
    assert sample.read("sale", **scenario(home))["gain"] == 34300000
    later = historical | {"date": "2021-01-01", "inService": "2021-03-01"}
    sample.save("project_set", **scope, projectId=roof, **later)
    sample.save("worksheet_set", **fields)
    rejected_change(sample, "edit", scope | {"purchaseDate": "2021-03-02"}, "improvement.*2025 worksheet")
    sample.save("edit", **scope, purchaseDate="2021-03-01")
    assert sample.read("report", **scope, year=2025)["basis"]["adjusted"] == 23700000
    assert sample.read("sale", **scenario(home))["gain"] == 33300000
    sample.save("project_set", **scope, projectId=roof, **historical)
    sample.start()
    report = sample.read("report", **scope, year=2025)
    assert not report["projects"][0]["eligible"] and report["projects"][0]["source"] == "Practice invoice"
    assert report["worksheet"]["improvements"] == [roof] and report["basis"]["adjusted"] is None
    assert sample.read("sale", **scenario(home))["gain"] is None
    assert sample.read("portfolio", year=2025)["totals"]["USD"]["adjustedBasis"] is None
    assert sample.read("export", **scope, year=2025)["properties"] == [report]
    sample.save("project_set", **scope, projectId=roof, **later)
    assert sample.read("report", **scope, year=2025)["basis"]["adjusted"] == 23700000


def test_incomplete_periods_only_affect_windows_they_could_overlap(sample):
    home = sample.new(purchaseDate="2018-01-01")
    scope = ref(home)
    sample.save("period_set", **scope, status="owner-occupied", start="2021-01-01", end="2023-12-31")
    sample.save("period_set", **scope, status="rented", start="2025-02-01", current=False)
    sample.start()
    assert sample.read("report", **scope, year=2022)["occupancy"]["ownerDays"] == 365
    assert sample.read("sale", **scenario(home, year=2024, saleDate="2024-12-31"))["ownerDays"] == 1095
    assert sample.read("report", **scope, year=2025)["occupancy"]["rentedDays"] is None
    assert sample.read("sale", **scenario(home, saleDate="2025-02-01"))["ownerDays"] is None
    sample.save("period_set", **scope, status="available", end="2020-12-31")
    sample.start()
    assert sample.read("report", **scope, year=2022)["occupancy"]["ownerDays"] == 365
    assert sample.read("report", **scope, year=2020)["occupancy"]["availableDays"] is None
    assert sample.read("sale", **scenario(home, year=2024, saleDate="2024-12-31"))["ownerDays"] is None


@pytest.mark.parametrize("status", ["rented", "available"])
def test_conversion_review_only_uses_rental_history_through_year_end(sample, status):
    home = sample.new(state="OR", county="Practice", purchaseDate="2018-01-01",
                      purchaseSource="Practice closing", purchasePrice=24000000)
    scope = ref(home)
    sample.save("period_set", **scope, status="owner-occupied", start="2022-01-01", end="2022-12-31")
    sheet = dict(year=2022, source="Owner use only", land=5000000, closingCosts=500000, improvements=[],
                 rentalIncome=0, rentalExpenses=0, buildingDepreciation=0, applianceDepreciation=0,
                 carryover=0, depreciationAllowed=0, depreciationAllowable=0)
    sample.save("worksheet_set", **scope, **sheet)

    def issues():
        return sample.read("report", **scope, year=2022)["missing"]

    assert issues() == []
    before = sample.read("portfolio", year=2022)
    result = sample.save("period_set", **scope, status=status, start="2025-02-01", current=False)
    period = next(p["periodId"] for p in result["periods"] if p["status"] == status)
    sample.start()
    assert issues() == [] and sample.read("portfolio", year=2022) == before
    sample.save("worksheet_set", **scope, **sheet, conversionValue=21000000)
    assert any("Review conversion date" in issue for issue in issues())
    sample.save("worksheet_set", **scope, **sheet)
    for dates in ({"end": "2025-02-01"}, {"start": "2020-01-01", "end": "2020-12-31"}):
        sample.save("period_set", **scope, status=status, periodId=period, **dates)
        assert any("Review conversion date" in issue for issue in issues())
