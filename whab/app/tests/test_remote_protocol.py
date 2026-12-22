"""Exercise the installed plugins together without opening a network listener."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from whab_plugin_client.plugin import RemoteStore
from whab_plugin_server.plugin import plugin as server_plugin

from whab.plugins import LedgerService, StoreError
from whab.web.interface_adapter import BoundRemoteInterface, create_remote_router


def test_client_server_commands_export_and_concurrent_conflict(store):
    token = "synthetic-protocol-token-" + "x" * 32
    service = LedgerService(store, budget_id="household")
    app = FastAPI()
    binding = BoundRemoteInterface(server_plugin.interface.adapter, SimpleNamespace(
        config={"SERVER_TOKEN": token}, service=service, budget_id="household",
    ))
    app.include_router(create_remote_router(lambda: binding))
    server = TestClient(app, base_url="https://budget.example")

    def forward(request):
        return server.request(
            request.method, str(request.url), headers=request.headers,
            content=request.content,
        )

    client = RemoteStore(
        "https://budget.example", token, "household", transport=httpx.MockTransport(forward),
    )
    account = client.add_account("personal", {
        "name": "Cash", "type": "depository", "balance": 10000,
    })
    category = client.add_category("personal", {"name": "Food", "group": "Living", "target": 0})
    transaction = client.add_transaction("personal", {
        "accountId": account, "date": "2026-10-01", "merchant": "Shop", "amount": 100,
        "categoryId": category,
    })
    client.edit_transaction("personal", transaction, reviewed=True, note="Memo from the remote client")
    client.assign("personal", category, "2026-10", 500)
    client.assign_next_month("personal", "2026-10", "USD", 3000)
    client.assign("personal", category, "2026-11", 1000)
    october = client.workspace("personal", "2026-10")
    assert october["nextMonthFundingEditable"] is True
    assert october["summary"]["assignedNextMonth"] == 3000
    assert october["summary"]["readyToAssign"] == 6500
    assert client.workspace("personal", "2026-11")["summary"]["readyToAssign"] == 8500
    client.set_rollover_mode("personal", "2026-10", "USD", "balance")
    assert client.workspace("personal", "2026-10")["rolloverMode"] == "balance"
    november = client.workspace("personal", "2026-11")
    assert november["summary"]["balanceCarryover"] == 400
    assert november["summary"]["readyToAssign"] == 8900
    assert all(row["carryover"] == 0 for row in november["budget"])
    assert client.transactions("personal", "2026-10")[0]["reviewed"] is True
    assert client.transactions("personal", "2026-10")[0]["note"] == "Memo from the remote client"
    assert client.export_budget() == store.export_budget()
    assert "token" not in str(client.workspace("personal", "2026-10"))
    from starlette.datastructures import QueryParams

    from whab.web.transaction_filters import register_columns

    remote = LedgerService(client)
    assert remote.transaction_payees("personal", "2026-10", "USD", account) == ["Shop"]
    page = remote.transaction_page("personal", "2026-10", "USD", account, sort=["amount:desc"],
                                   columns=register_columns(QueryParams("tx_memo=REMOTE"), "USD", None, "personal"))
    assert [row["id"] for row in page["transactions"]] == [transaction]
    assert page["transactionPage"]["count"] == 1 and page["toReview"] == 0
    scope = dict(account_ids=[account], include_off_budget=True, date_bounds=("2026-10-01", "2026-10-03"))
    assert remote.insight_spending("personal", "2026-10", "2026-10", "USD", **scope) == service.insight_spending(
        "personal", "2026-10", "2026-10", "USD", **scope,
    )
    periods = remote.workspace_periods("personal", "2026-10", 3)
    assert [period["month"] for period in periods] == ["2026-10", "2026-11", "2026-12"]
    assert periods == [service.workspace("personal", period["month"]) for period in periods]

    # Another interface changed this budget after the client's last read.
    service.add_account("personal", {"name": "Other", "type": "depository", "balance": 0})
    with pytest.raises(StoreError, match="Remote budget changed"):
        client.add_account("personal", {"name": "Unsaved", "type": "depository", "balance": 0})
    assert {row["name"] for row in client.accounts("personal")} == {"Cash", "Other"}
    client.close()
    server.close()


@pytest.mark.parametrize('failure', ['domain', 'conflict'])
def test_postcommit_authored_failure_is_uncertain_not_a_definitive_refusal(store, failure):
    from whab.services.ledger import RevisionConflict
    error = StoreError if failure == 'domain' else RevisionConflict
    def fail():
        raise error('Fictional acknowledgement failure')
    service = LedgerService(store, budget_id='fictional', on_commit=fail)
    binding = BoundRemoteInterface(server_plugin.interface.adapter, SimpleNamespace(
        config={'SERVER_TOKEN':'x'*40}, service=service, budget_id='fictional'))
    app = FastAPI()
    app.include_router(create_remote_router(lambda: binding))
    with TestClient(app,base_url='https://testserver') as client:
        response = client.post('/remote/v1/budgets/fictional/commands', headers={'Authorization':'Bearer '+'x'*40},
            json={'operation':'add_account','workspace':'personal','payload':{'name':'Fictional','type':'depository','balance':100},
                  'request_id':'fictional-once','expected_revision':service.revision})
        assert response.status_code == 503 and 'uncertain' in response.json()['detail']
        assert len(service.accounts('personal')) == 1


def test_atomic_bulk_preview_and_commands_through_https_authority(store):
    token = "fictional-bulk-token-" + "x" * 32
    service = LedgerService(store, budget_id="fictional-bulk")
    binding = BoundRemoteInterface(
        server_plugin.interface.adapter,
        SimpleNamespace(
            config={"SERVER_TOKEN": token}, service=service, budget_id="fictional-bulk"
        ),
    )
    app = FastAPI()
    app.include_router(create_remote_router(lambda: binding))
    with TestClient(app, base_url="https://budget.example") as server:

        def forward(request):
            return server.request(
                request.method, str(request.url), headers=request.headers, content=request.content
            )

        client = RemoteStore(
            "https://budget.example",
            token,
            "fictional-bulk",
            transport=httpx.MockTransport(forward),
        )
        try:
            account = client.add_account(
                "personal",
                {"name": "Fictional", "type": "other", "onBudget": False, "balance": 1000},
            )
            transaction = client.add_transaction(
                "personal",
                {
                    "accountId": account,
                    "date": "2026-11-01",
                    "merchant": "Fictional",
                    "amount": 100,
                    "categoryId": "groceries",
                },
            )
            edits = [{"transactionId": transaction, "appendNote": "one", "reviewed": True}]
            assert client.supports_atomic_bulk_edits()
            plan = client.preview_bulk_edits("personal", "edit_transactions", edits)
            assert client.transactions("personal")[0]["note"] == ""
            assert client.edit_transactions("personal", edits) == plan
            result = client.classify_accounts(
                "personal", [{"accountId": account, "type": "credit"}]
            )
            assert result["changes"][0]["after"]["onBudget"] is False
        finally:
            client.close()
