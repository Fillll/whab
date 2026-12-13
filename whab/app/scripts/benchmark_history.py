"""Run with .venv/bin/python scripts/benchmark_history.py. No installed home or records are opened."""

from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient
from whab_plugin_sqlite import Store

from whab.app import create_app
from whab.config import Settings
from whab.domain.accounts import normalize_account
from whab.domain.history import append, digest, financial
from whab.plugins import PluginRegistry


def populate(store):
    data = store.export_budget("personal")
    data["accounts"] = [normalize_account({
        "id": "bank", "name": "Practice", "institution": "Synthetic Bank", "type": "depository",
        "balance": 1000000, "source": "manual", "stale": False, "balanceUnknown": False, "currency": "USD",
    })]
    data["transactions"] = [{
        "id": f"row-{n:06}", "accountId": "bank", "date": f"2026-{1+n%12:02}-05",
        "merchant": f"Practice shop {n%180}", "amount": 105+n, "categoryId": None, "pending": False,
        "reviewed": False, "source": "manual", "note": "", "isTransfer": False,
        "inferredTransfer": False, "categoryEdited": False, "deleted": False, "merchantLogo": None,
    } for n in range(100_000)]
    state = financial(data)
    head = digest(state)
    journal = {"formatVersion": 1, "baseline": state, "entries": []}
    for batch in range(100):
        rows = state["transactions"].copy()
        changes = []
        for offset in range(100):
            i = batch * 100 + offset
            old = rows[i]
            rows[i] = dict(old, categoryId="groceries", categoryAgent="Demo", categoryEdited=True, reviewed=True)
            changes.append({"path": ["transactions", old["id"]], "before": old, "after": rows[i]})
        updated = dict(state, transactions=rows)
        current = digest(updated)
        journal = append(journal, state, updated, {
            "actor": "Demo", "actorKind": "agent", "operation": "edit_transactions", "batchId": f"b-{batch}",
            "origin": {"interface": "cli", "sessionId": f"test-{batch//2}", "sessionName": "Fictional review"},
        }, trusted=True, before_digest=head, after_digest=current, changes=changes)
        state, head = updated, current
    store.restore_budget("personal", {**state, "history": journal})


def main():
    with TemporaryDirectory(prefix="fictional-whab-history-") as temporary:
        home = Path(temporary)
        database = home / "fixture.sqlite"
        with closing(Store(database, month="2026-01")) as store:
            populate(store)
        settings = Settings(home, 5173, "sandbox", "", "", "", False, "", "", (), ui="")
        print("100,000 fictional rows, 10,000 edited across 50 sessions. Milliseconds including HTTP and JSON.", flush=True)
        for filters, total in [({"view":"transaction", "transaction":"row-005087"}, 1),
                               ({"view":"session", "agent":"Demo", "sessionId":"test-25"}, 200),
                               ({"view":"events"}, 10000)]:
            with closing(Store(database, month="2026-01")) as store:
                app = create_app(store=store, settings=settings, plugins=PluginRegistry(()))
                with TestClient(app, base_url="https://localhost:5173") as client:
                    timings = []
                    for _ in range(11):
                        start = perf_counter()
                        result = client.post("/api/history/search", json={"workspace":"personal","filters":filters})
                        result.raise_for_status()
                        assert result.json()["data"]["total"] == total
                        timings.append(round(1000*(perf_counter()-start), 2))
                    print(filters["view"], "first", timings[0], "warm median", median(timings[1:]),
                          "warm max", max(timings[1:]), flush=True)


if __name__ == "__main__":
    main()
