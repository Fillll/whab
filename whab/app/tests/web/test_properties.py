"""Real independent Sandbox authorities, public commands and selected Web projections."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from tests.web.test_budget_urls import BASE, settings
from tests.web.test_household import household_fixture
from tests.web.test_household_access import WRITE, enroll
from whab.app import create_app
from whab.budgets.session import BudgetSession
from whab.plugins import RevisionConflict


def write(service, action, request, *, revision=None, **params):
    return service.command("feature", "personal", {"pluginId":"property", "action":action,
        "parameters":{"budgetId":service.budget_id,"requestId":request,"currency":"USD",**params}},
        expected_revision=revision or service.revision, request_id=request)["data"]["property"]


def get(service, property_id):
    return service.query("feature","personal",parameters={"pluginId":"property","action":"get",
        "parameters":{"propertyId":property_id}})["data"]


def create(service, name):
    return write(service, "create", "add-"+name, name=name, newAccount=name+" home", openingBalance=18000000)


def body(service, home, **params):
    return {"workspace":"personal", "revision":service.revision, "action":"value", "parameters":{
        "requestId":"value-one", "budgetId":service.budget_id, "currency":"USD", "propertyId":home["propertyId"],
        "accountId":home["accountId"], "date":"2024-08-13", "value":19200000, "author":"Morgan",
        "rationale":"Comparable sales", "source":"Practice appraisal", **params}}


@pytest.mark.parametrize("storage", ["sqlite","json"])
def test_property_views_save_and_reopen_and_concurrent_writers(tmp_path, storage):
    session = BudgetSession.create(tmp_path,"sandbox","Practice homes", plugins=("property",),storage=storage)
    app = create_app(settings=settings(tmp_path),budget_session=session)
    path = f"/budgets/{session.id}"
    with TestClient(app, base_url=BASE) as client:
        service = app.state.ledger_service
        maple = create(service,"Maple <North>")
        birch = create(service,"Birch")
        assert "data-properties-link" in client.get(path+"/accounts").text
        assert "data-properties-link" not in client.get("/budgets/demo/accounts").text
        assert client.post("/budgets/demo/api/property",json=body(service,maple)).status_code in (400,403)
        for headers in ({},{"X-WHAB-Page-Fragment":"1"}):
            page = client.get(path+"/accounts?properties=list",headers=headers)
            assert page.status_code == 200 and "Maple &lt;North&gt;" in page.text and "Birch" in page.text
            assert page.text.count("data-property-card") == 2
            for view in ("new",maple["propertyId"]):
                response = client.get(path+"/accounts?properties="+view,headers=headers)
                assert response.status_code == 200 and "data-properties " in response.text
        form = body(service,maple)
        route = path+"/api/property"
        preview = client.post(route,json=form|{"preview":True})
        assert preview.status_code == 200 and preview.json()["data"]["ledgerPayload"]["amount"] == -1200000
        assert not service.transactions("personal")
        write(service,"edit","birch-edit",propertyId=birch["propertyId"], accountId=birch["accountId"], county="Example")
        for dry in (False, True):
            assert client.post(route,json=form|{"preview":dry}).status_code == 409
        assert client.post(route,json=body(service,maple,accountId=birch["accountId"])).status_code == 400
        assert client.post(route,json=body(service,maple,budgetId="other")).status_code == 403
        assert client.post(route,json=body(service,maple)|{"action":"add_transaction"}).status_code == 400
        form = body(service,maple)
        answer = client.post(route,json=form)
        assert answer.status_code == 200 and client.post(route,json=form).json() == answer.json()
        assert get(service,maple["propertyId"])["balance"] == 19200000
        assert get(service,birch["propertyId"])["balance"] == 18000000
        assert len(service.transactions("personal")) == 1
        detail = client.get(path+"/accounts?properties="+maple["propertyId"]).text
        assert "Practice appraisal" in detail and "Comparable sales" in detail and "data-private-amount" in detail
        revision = service.revision
        def edit(n):
            try:
                write(service,"edit","edit-"+str(n),revision=revision,propertyId=maple["propertyId"],accountId=maple["accountId"],county=str(n))
                return True
            except RevisionConflict:
                return False
        with ThreadPoolExecutor(2) as workers:
            assert sorted(workers.map(edit,(1,2))) == [False,True]
        exported = session.bundle()
    copy = tmp_path/"restored.whab"
    copy.write_bytes(exported)
    restored = BudgetSession.open(tmp_path/"reopen","sandbox",copy)
    again = create_app(settings=settings(tmp_path/"reopen"),budget_session=restored)
    with TestClient(again,base_url=BASE):
        service = again.state.ledger_service
        assert get(service,maple["propertyId"])["valuations"][0]["transactionId"] == service.transactions("personal")[0]["id"]
        assert get(service,birch["propertyId"])["county"] == "Example"


@pytest.mark.parametrize("role",["view","edit"])
def test_household_property_isolation_and_personal_workspace(tmp_path, role):
    with household_fixture(tmp_path, SimpleNamespace(param=("property",))) as (app,local,client,path,other):
        service = app.state.ledger_service
        client.headers.update(WRITE)
        maple = create(service,"Fictional Maple")
        url = path+"/accounts?properties="+maple["propertyId"]
        assert "Fictional Maple" not in client.get(url).text
        assert client.post(path+"/api/property",json=body(service,maple)).status_code == 403
        assert client.get(path+"/api/property/export?year=2025&portfolio=true").status_code == 403
        assert client.post(path+"/api/property/sale",json={}).status_code == 403
        enroll(client,client.app.accounts.invite("Practice user",service.budget_id,role,"Practice"))
        detail = client.get(url)
        assert detail.status_code == 200 and "Fictional Maple" in detail.text
        assert ("Record valuation" in detail.text) == (role=="edit")
        for headers in ({}, {"X-WHAB-Page-Fragment": "1"}):
            add_form = client.get(path + "/accounts?properties=new", headers=headers)
            assert add_form.status_code == (200 if role == "edit" else 403)
            assert ("data-property-form" in add_form.text) == (role == "edit")
            edit_form = client.get(url + "&property_action=edit", headers=headers)
            assert ("data-property-form" in edit_form.text) == (role == "edit")
        assert client.get("/budgets/"+other+"/accounts?properties=list").status_code == 403
        assert client.post("/budgets/"+other+"/api/property",json=body(service,maple)).status_code == 403
        # The new budget inherits optional activation, never the first portfolio.
        other_path = "/budgets/" + other
        listing = local.get(other_path + "/accounts?properties=list")
        assert "No homes yet" in listing.text and "Fictional Maple" not in listing.text
        assert local.post(other_path + "/api/property", json=body(service, maple)).status_code == 403
        second = app.state.host.applications[other][0].state.ledger_service
        oak = create(second, "Fictional Oak")
        assert "Fictional Oak" not in client.get(path + "/accounts?properties=list").text
        assert local.post(other_path + "/api/property", json=body(second, maple)).status_code == 400
        assert local.post(path + "/api/property", json=body(service, oak)).status_code == 400
        assert not second.transactions("personal") and not service.transactions("personal")
        assert client.post(path+"/api/property",json=body(service,maple)).status_code == (200 if role=="edit" else 403)
        assert get(service,maple["propertyId"])["balance"] == (19200000 if role=="edit" else 18000000)
        send,pdf=evidence_body(service,maple)
        evidence=path+"/api/property/evidence"
        direct=send(client,evidence)
        assert direct.status_code==(200 if role=="edit" else 403)
        if role=="view":
            direct=send(local,evidence)
        doc=direct.json()["data"]["property"]["documents"][0]
        params={"documentId":doc["documentId"],"accountId":maple["accountId"],"propertyId":maple["propertyId"]}
        assert client.get(evidence,params=params).content==pdf
        assert client.get(other_path+"/api/property/evidence",params=params).status_code==403
        assert send(client,other_path+"/api/property/evidence").status_code==403
        assert send(local,other_path+"/api/property/evidence").status_code==403
        assert client.get(path+"/api/local/v1/property/evidence",params=params).status_code in (403,404)
        annual=url+"&property_action=report&property_year=2025"
        scope={"propertyId":maple["propertyId"],"accountId":maple["accountId"],"year":2025}
        scenario={"budgetId":service.budget_id,"revision":service.revision,"parameters":{
                 **scope,"price":19000000,"saleDate":"2025-10-01","sellingCosts":100000,"payoff":0}}
        sale=client.post(path+"/api/property/sale",json=scenario)
        assert sale.status_code==200 and sale.json()["data"]["proceeds"]==18900000
        assert sale.headers["cache-control"]=="no-store"
        download=client.get(path+"/api/property/export",params=scope)
        assert download.status_code==(200 if role=="edit" else 403)
        for endpoint in (path,other_path):
            assert client.post(endpoint+"/api/property/sale",json=scenario|{"budgetId":other}).status_code==403
        assert client.get(other_path+"/api/property/export?year=2025&portfolio=true").status_code==403
        assert local.get(other_path+"/api/property/export",params=scope).status_code==400
        assert client.post(path+"/api/property/sale",json=scenario|{"revision":"old"}).status_code==409
        assert client.get(annual.replace("2025","9999")).status_code==400
        assert client.get(path+"/accounts?properties=list&property_action=report").status_code==200
        for headers in ({},{"X-WHAB-Page-Fragment":"1"}):
            report=client.get(annual,headers=headers)
            assert report.status_code==200 and "Annual report" in report.text and "Sale scenario" in report.text
            assert '<span data-private-currency="USD"><span data-private-amount>Unknown</span></span>' in report.text
            assert 'data-properties data-private-currency="USD"' in report.text
            assert ("Export for accountant" in report.text)==(role=="edit")
            assert ("Add worksheet" in report.text)==(role=="edit")
            form=client.get(annual.replace("action=report","action=worksheet_set"),headers=headers)
            assert ('data-property-form="worksheet_set"' in form.text)==(role=="edit")
            assert "data-property-sale" in client.get(annual.replace("action=report","action=sale"),headers=headers).text
            activity=client.get(url+"&property_action=activity",headers=headers)
            assert activity.status_code==200 and "closing.pdf" in activity.text
            assert ("Attach PDF" in activity.text)==(role=="edit")
            form=client.get(url+"&property_action=payment_set",headers=headers)
            assert ("data-find-payments" in form.text)==(role=="edit")


def evidence_body(service,home,**overrides):
    import json
    from base64 import b64encode
    from io import BytesIO

    from pypdf import PdfWriter

    writer=PdfWriter()
    writer.add_blank_page(width=110,height=90)
    target=BytesIO()
    writer.write(target)
    fields = {"requestId":"attach-1","budgetId":service.budget_id,"propertyId":home["propertyId"],
        "accountId":home["accountId"], "currency":"USD","target":"property","targetId":home["propertyId"],
        "kind":"closing","filename":"closing.pdf",**overrides}
    def send(client, url, preview=False, revision=None, raw=None):
        envelope={"parameters":fields,"revision":revision or service.revision,"preview":preview}
        header=b64encode(json.dumps(envelope).encode()).decode()
        return client.put(url,content=raw or target.getvalue(),
            headers={"Content-Type":"application/pdf","X-WHAB-Property":header})
    return send,target.getvalue()


@pytest.mark.parametrize("storage",["sqlite","json"])
def test_private_pdfs_and_payments_survive_reopen(tmp_path, storage):
    session=BudgetSession.create(tmp_path,"sandbox","Fictional properties",plugins=("property",),storage=storage)
    app=create_app(settings=settings(tmp_path),budget_session=session)
    path=f"/budgets/{session.id}/api/property"
    with TestClient(app,base_url=BASE) as client:
        service=app.state.ledger_service
        maple=create(service,"Maple")
        birch=create(service,"Birch")
        ref={key:maple[key] for key in ("propertyId","accountId")}
        account=service.add_account("personal",dict(name="Checking",currency="USD",balance=100000,
            type="depository",subtype="checking",onBudget=True))
        tx=service.add_transaction("personal",dict(accountId=account, date="2024-10-01",
            merchant="Lender",note="Practice mortgage",categoryId=None,amount=50000))
        result=client.post(path+"/candidates",json={"budgetId":session.id,"parameters":{**ref,"memo":"mortgage"}})
        assert result.status_code==200 and result.json()["data"]["matches"][0]["transactionId"]==tx
        form=body(service,maple)|{"action":"payment_set","parameters":{
            **ref,"budgetId":session.id,"currency":"USD","transactionId":tx,"amount":50000,"review":"confirmed",
            "source":"ReceiptBlue","period":"PeriodQ4",
            "lines":[{"kind":"principal","amount":30000},{"kind":"escrow","amount":20000}],"requestId":"pay"}}
        code=client.post(path,json=form|{"preview":True}).json()["data"]["review"]["confirm"]
        form["parameters"]["confirm"]=code
        answer=client.post(path,json=form)
        assert answer.status_code==200
        payment=answer.json()["data"]["property"]["payments"][0]
        send,raw=evidence_body(service,maple,target="payment",targetId=payment["paymentId"],kind="mortgage")
        url=path+"/evidence"
        rev=service.revision
        assert send(client,url,True,rev).status_code==200
        assert not get(service,maple["propertyId"]).get("documents")
        assert send(client,url,raw=b"%PDF-no").status_code==400
        assert client.put(url,content=raw,headers={"Content-Type":"image/jpeg"}).status_code==415
        assert client.put(url,content=raw,headers={"Content-Type":"application/pdf"}).status_code==400
        assert send(client,url,raw=b"X"*(5*1024*1024+1)).status_code==413
        result=send(client,url,revision=rev)
        assert result.status_code==200
        assert send(client,url,revision=rev).json()==result.json()
        document=result.json()["data"]["property"]["documents"][0]
        params={**ref,"documentId":document["documentId"]}
        assert send(client,url,True,rev).status_code==409
        received=client.get(url,params=params)
        assert received.content==raw and received.headers["cache-control"]=="no-store"
        assert received.headers["content-disposition"].startswith("attachment;")
        assert client.get(url,params=params|{"propertyId":birch["propertyId"],"accountId":birch["accountId"]}).status_code==400
        assert client.get(url,params=params|{"accountId":birch["accountId"]}).status_code==400
        assert client.get("/budgets/demo/api/property/evidence",params=params).status_code in (400,403)
        assert len(service.transactions("personal"))==1
        detail=f"/budgets/{session.id}/accounts?properties={maple['propertyId']}"
        for headers in ({},{"X-WHAB-Page-Fragment":"1"}):
            activity=client.get(detail+"&property_action=activity",headers=headers)
            assert activity.status_code==200 and "closing.pdf" in activity.text and "Lender" in activity.text
            report=client.get(detail+"&property_action=report&property_year=2024",headers=headers)
            for page in (activity, report):
                assert "<p>PeriodQ4 · ReceiptBlue</p>" in page.text
            edit=client.get(detail+"&property_action=payment_set&property_record="+payment["paymentId"],headers=headers)
            assert edit.status_code==200 and edit.text.count('name="portion"')==2 and "data-private-amount" in edit.text
            assert 'name="refundOf"' in edit.text and "Rent and rent refunds stay separate" in edit.text
            for action in ("mortgage_set","document_attach","project_set","disbursement_set"):
                assert f'data-property-form="{action}"' in client.get(detail+"&property_action="+action,headers=headers).text
            stale=client.get(detail+"&property_action=payment_remove&property_record=other",headers=headers)
            assert "This record is unavailable" in stale.text and "data-property-form=" not in stale.text
        blob=session.bundle()
        credit=service.add_transaction("personal",dict(accountId=account, date="2024-10-02",
            merchant="Lender",note="Practice refund",categoryId=None,amount=-1000))
        refund=body(service,maple)|{"action":"payment_set","parameters":{
            **ref,"budgetId":session.id,"currency":"USD","transactionId":credit,"amount":1000,"review":"confirmed",
            "lines":[{"kind":"escrow","amount":1000}],"requestId":"refund","refundOf":payment["paymentId"]}}
        refund["parameters"]["confirm"]=client.post(path,json=refund|{"preview":True}).json()["data"]["review"]["confirm"]
        assert client.post(path,json=refund).status_code==200
        for headers in ({},{"X-WHAB-Page-Fragment":"1"}):
            linked=client.get(detail+"&property_action=payment_set&property_record="+payment["paymentId"],headers=headers)
            assert "This payment has refunds" in linked.text and 'name="refundOf"' not in linked.text
    copy=tmp_path/"homes.whab"
    copy.write_bytes(blob)
    opened=BudgetSession.open(tmp_path/"restored","sandbox",copy)
    other=create_app(settings=settings(tmp_path/"restored"),budget_session=opened)
    with TestClient(other,base_url=BASE) as client:
        assert client.get(url,params=params).content==raw
        service=other.state.ledger_service
        assert get(service,maple["propertyId"])["payments"]==[payment]
        write(service,"document_unlink","unlink",**params)
        assert client.get(url,params=params).status_code==400
        assert len(service.transactions("personal"))==1


@pytest.mark.parametrize("storage", ["sqlite", "json"])
def test_annual_worksheet_and_export_reopen_without_ledger_changes(tmp_path, storage):
    session = BudgetSession.create(tmp_path,"sandbox","Practice annual",plugins=("property",),storage=storage)
    app = create_app(settings=settings(tmp_path),budget_session=session)
    path = f"/budgets/{session.id}"
    with TestClient(app,base_url=BASE) as client:
        service = app.state.ledger_service
        home = create(service,"Maple")
        identity = {key:home[key] for key in ("propertyId","accountId")}
        params = {**identity,"year":2025}
        url = path+"/accounts?properties="+home["propertyId"]+"&property_year=2025&property_action="
        assert "data-property-year" in client.get(url+"report").text
        form = client.get(url+"sale").text
        assert 'data-property-sale' in form and 'data-properties data-private-currency="USD"' in form
        assert 'data-private-amount data-sale-amount="afterTax"' in form
        assert 'name="price" data-property-money data-private-amount' in form
        assert form.count('data-private-amount="XX%"') == 3
        request = {"workspace":"personal","revision":service.revision,"action":"worksheet_set",
                   "parameters":{**params,"requestId":"year-1","budgetId":session.id,"currency":"USD",
                                 "source":"Practice schedule","rentalIncome":500000,"rentalExpenses":150000,
                                 "buildingDepreciation":60000,"applianceDepreciation":0,"improvements":[]}}
        endpoint = path+"/api/property"
        preview = client.post(endpoint,json=request|{"preview":True})
        assert preview.json()["data"]["review"]["rental"]["result"]==290000
        assert "worksheets" not in get(service,home["propertyId"])
        result = client.post(endpoint,json=request)
        assert result.status_code==200 and client.post(endpoint,json=request).json()==result.json()
        assert client.post(endpoint,json=request|{"parameters":request["parameters"]|{"requestId":"stale"}}).status_code==409
        assert not service.transactions("personal")
        api = endpoint+"/export"
        for invalid in ({"year":2025},params|{"portfolio":"true"},params|{"accountId":"other"}):
            assert client.get(api,params=invalid).status_code==400
        assert client.get("/budgets/demo/api/property/export",params=params).status_code in (400,403,404)
        packet = client.get(api,params=params)
        assert packet.status_code==200 and packet.headers["cache-control"]=="no-store"
        assert 'filename="whab-properties-2025.json"' in packet.headers["content-disposition"]
        assert packet.json()["data"]["totals"]["USD"]["rentalResult"]==290000
        for headers in ({},{"X-WHAB-Page-Fragment":"1"}):
            page=client.get(url+"report",headers=headers)
            assert "Practice schedule" in page.text and "Rental result" in page.text and "data-private-amount" in page.text
            assert "Practice schedule" in client.get(url+"worksheet_set",headers=headers).text
            assert "Remove worksheet" in client.get(url+"worksheet_remove",headers=headers).text
        data=session.bundle()
    copy=tmp_path/"annual.whab"
    copy.write_bytes(data)
    restored=BudgetSession.open(tmp_path/"restored","sandbox",copy)
    other=create_app(settings=settings(tmp_path/"restored"),budget_session=restored)
    with TestClient(other,base_url=BASE) as client:
        assert client.get(api,params=params).json()["data"]==packet.json()["data"]
        assert not other.state.ledger_service.transactions("personal")


def test_optional_repair_details_render_independently(tmp_path):
    session = BudgetSession.create(tmp_path, "sandbox", "Practice receipts", plugins=("property",))
    app = create_app(settings=settings(tmp_path), budget_session=session)
    path = f"/budgets/{session.id}"
    with TestClient(app, base_url=BASE) as client:
        service = app.state.ledger_service
        home = create(service, "Maple")
        account = service.add_account("personal", dict(name="Checking", currency="USD", balance=100000,
                                      type="depository", subtype="checking", onBudget=True))
        endpoint = path + "/api/property"
        for key, value in (("source", "Blue receipt"), ("period", "Fall quarter")):
            tx = service.add_transaction("personal", dict(accountId=account, date="2024-10-13", merchant="Repair shop",
                                         amount=2500, categoryId=None))
            fields = {"budgetId": session.id, "currency": "USD", "requestId": "repair-" + key,
                      "propertyId": home["propertyId"], "accountId": home["accountId"], "transactionId": tx,
                      "amount": 2500, "lines": [{"kind": "repair", "amount": 2500}], "review": "confirmed", key: value}
            change = {"workspace": "personal", "revision": service.revision, "action": "payment_set", "parameters": fields}
            preview = client.post(endpoint, json=change | {"preview": True})
            fields["confirm"] = preview.json()["data"]["review"]["confirm"]
            assert client.post(endpoint, json=change).status_code == 200
        url = path + "/accounts?properties=" + home["propertyId"] + "&property_year=2024&property_action="
        for action in ("activity", "report"):
            page = client.get(url + action)
            assert "<p>Blue receipt</p>" in page.text and "<p>Fall quarter</p>" in page.text
