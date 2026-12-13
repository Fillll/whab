"""A provider may replace pending IDs. A saved tag follows the accepted payment."""

from fastapi.testclient import TestClient

from whab.app import create_app
from whab.config import Settings
from whab.plugins import PluginRegistry


def test_tags_follow_bank_replacement_and_survive_reopening(store, tmp_path):
    settings = Settings(tmp_path, 5173, "sandbox", "", "", "", False, "", "", (), ui="")
    app = create_app(store=store, settings=settings, plugins=PluginRegistry(()))
    account = dict(id="bank", name="Checking", institution="Fictional", type="depository", balance=1200,
                   currency="USD", source="plaid", itemId="item", mask="1234")
    tx = dict(id="old", accountId="bank", date="2026-10-01", merchant="Fictional", amount=200, pending=True,
              suggestedCategoryId="groceries", source="plaid", inferredTransfer=False, pendingTransactionId=None)
    with TestClient(app, base_url="https://localhost:5173") as client:
        service = app.state.ledger_service
        bank = service._store
        bank.save_item("item", "synthetic", "Fictional")
        bank.apply_sync("item", dict(added=[tx], modified=[], removed=[]), "one", [account])
        def edit(action, **fields):
            result = client.post("/api/transaction-tags", json={"workspace": "personal", "action": action, **fields})
            assert result.status_code == 200, result.text[:100]
            return result.json()
        key = edit("create", name="Reimburse")["tag"]["id"]
        edit("assign", tags=[key], transactionIds=["old"])
        assert not service.tags.index("demo").members
        saved_events = service.tags.audit_records("personal")
        posted = dict(tx, id="posted", pending=False, pendingTransactionId="old")
        bank.apply_sync("item", dict(added=[posted], modified=[], removed=["old"]), "two")
        assert service.tags.index("personal").ids("posted") == [key]
        bank.apply_sync("item", dict(added=[], modified=[dict(posted, merchant="Changed")], removed=[]), "three")
        assert service.tags.index("personal").ids("posted") == [key]
        assert service.tags.audit_records("personal") == saved_events
        assert edit("history", transactionIds=["posted"])["data"][0]["originalTransactionId"] == "old"
        filters = dict(view="transaction", transaction="posted")
        data = client.post("/api/history/search", json={"workspace":"personal", "filters":filters}).json()["data"]
        assert data == service.query("history", "personal", parameters={"audit":filters})["data"]
        assert data["transaction"]["original"]["pending"] is True
        assert data["transaction"]["current"]["merchant"] == "Changed"
        assert data["transaction"]["relatedIds"] == ["old"]
        assert data["events"][0]["actor"]["type"] == "provider"
        assert data["events"][0]["actor"]["interface"] == "bank"
        assert any(row["actor"]["interface"] == "web" for row in data["events"])
        from whab.services.transaction_tags import TransactionTags
        assert TransactionTags(service, service.tags.context).index("personal").ids("posted") == [key]
