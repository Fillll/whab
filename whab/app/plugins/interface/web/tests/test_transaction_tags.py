"""Tag controls and register reads use the same public annotation projection."""

from urllib.parse import urlencode


def test_register_tags_escape_filter_persist_and_leave_attribution_intact(client, store):
    acct = store.add_account("personal", {"name": "Fictional", "type": "depository", "balance": 2000})
    def add(i):
        return store.add_transaction("personal", {"accountId": acct, "date": "2026-10-02",
            "merchant": f"Fictional {i}", "amount": 430, "categoryId": None})
    first, second, _ = map(add, range(3))
    def tags(action, code=200, **fields):
        result = client.post("/api/transaction-tags", json={"workspace": "personal", "action": action, **fields})
        assert result.status_code == code, result.text[:140]
        return result.json()

    def edit(**fields):
        assert client.patch(f"/api/transactions/{first}", json={"workspace": "personal", **fields}).status_code == 200

    edit(categoryId="groceries", categoryAgent="Codex")
    work = tags("create", name="Work & <Tax>", color="#4477aa")["tag"]
    tags("create", name="Travel")
    tags("create", 400, name="travel")
    tags("create", 400, name="invalid", color="blue;display:none")
    tags("delete", 400, tags=["Subscription"])
    tags("assign", 400, transactionIds=[first, "not-a-payment"], tags=["Travel"])
    tags("assign", 400, transactionIds=[first], tags=["unknown"])
    assert not tags("history")["data"]
    tags("assign", transactionIds=[first, second], tags=[work["id"]], agent="Codex")
    tags("assign", transactionIds=[first], tags=["Travel"])
    assert not tags("assign", transactionIds=[first], tags=["Travel"])["data"]
    edit(note="Revised")
    edit(reviewed=True)
    base = "/budgets/home/transactions/2026-10?"
    html = client.get(base + urlencode({"tag": work["id"], "exclude_tag": "Travel"})).text
    assert f'data-transaction-id="{second}"' in html and f'data-transaction-id="{first}"' not in html
    assert "Work &amp; &lt;Tax&gt;" in html and "Work & <Tax>" not in html
    assert html.index('data-resize-column="category"') < html.index('data-resize-column="tags"') < html.index('data-resize-column="note"')
    assert "data-tag-bulk" in html and "data-tag-picker" in html
    assert "data-category-agent" in client.get(base+"tag=Travel").text
    assert client.get(base+"untagged=1").text.count('class="transaction-row"') == 1
    assert client.get(base+"untagged=1&tag=Travel").text.count('class="transaction-row"') == 2
    assert client.get(base+"tag=Travel&tag="+work["id"]+"&sort=date:asc").text.count('class="transaction-row"') == 2
    edit(categoryId="dining")
    updated = client.get(base+"tag=Travel").text
    assert "data-category-agent" not in updated and work["id"] in updated and "Revised" in updated
    assert tags("history", transactionIds=[first])["data"][-1]["actor"]["name"] == "Codex"
    assert len(tags("delete", tags=["Travel"], dryRun=True)["data"]) == 1
    assert client.get(base+"tag=Travel").text.count('class="transaction-row"') == 1
    report = client.get("/budgets/home/insights/2026-10/usd?insight_report=overview&tag=Travel")
    assert report.status_code == 200
    assert 'name="tag" value="Travel"' in report.text and 'data-tag-filter' in report.text
    tags("delete", tags=["Travel"])
    assert tags("history")["data"][0]["action"] == "remove"
