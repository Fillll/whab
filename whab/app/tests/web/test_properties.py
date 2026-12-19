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
