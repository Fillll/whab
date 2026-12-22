"""Compare scoped register reads on a disposable fictional in-memory SQLite budget.

Run from whab/app with the same script and a bundled install on each revision.
Use --fallback on the new host to check its compatibility path. Timings cover
direct LedgerService calls, excluding fixture setup, rendering and worker IPC.
"""

import json
from argparse import ArgumentParser
from contextlib import closing
from hashlib import sha256
from statistics import median
from time import perf_counter

from starlette.datastructures import QueryParams
from whab_plugin_sqlite import Store

from whab.services.ledger import LedgerService
from whab.services.transaction_tags import Selection, TagIndex
from whab.web.transaction_filters import register_columns


def seed(store, count):
    store.db.execute("BEGIN")
    store.db.executemany(
        "INSERT INTO accounts(id,workspace,name,institution,type,balance,source) "
        "VALUES(?, 'personal', ?, 'Synthetic', 'depository', 0, 'manual')",
        ((f"a{i}", f"Account {i}") for i in range(13)),
    )
    categories = [row["id"] for row in store.categories("personal")]
    store.db.executemany(
        "INSERT INTO transactions(workspace,id,account_id,date,merchant,amount,category_id,note,pending,reviewed,source) "
        "VALUES('personal',?,?,?,?,?,?,?,?,?,'manual')",
        ((f"t{i}", f"a{i % 13}", f"2026-{i % 12 + 1:02}-{i % 23 + 1:02}",
          f"Market {i % 8191:04}", (i * 73) % 20001 - 10000,
          categories[i % len(categories)] if i % 4 else None,
          "Straße" if i % 7 else "Other", i % 17 == 0, i % 5 == 0 and i % 17 != 0)
         for i in range(count)),
    )
    store.db.execute("COMMIT")
    members = {f"t{i}": ["a", "b"] if i % 3 else ["b"] for i in range(0, count, 7)}
    return TagIndex({"tags": [{"id": "a", "name": "Art"}, {"id": "b", "name": "Blue"}],
                     "members": members}, (), False)


def cases(service, index):
    def page(**kwargs):
        return service.transaction_page("personal", None, "USD", **kwargs)

    def payees():
        if hasattr(service, "transaction_payees"):
            return service.transaction_payees("personal", None, "USD")
        rows = service.transaction_register("personal", None, "USD")["transactions"]
        return sorted({row["merchant"] for row in rows}, key=lambda name: (name.casefold(), name))

    filters = register_columns(QueryParams("tx_uncategorized=1&tx_min=-50&tx_memo=STRASSE"), "USD", None, "personal")
    selection = Selection(set(index.members))
    return {
        "month": lambda: page(start_date="2026-12-01", end_date="2026-12-31"),
        "default": lambda: page(),
        "stream": lambda: page(page=25, page_size=40),
        "search": lambda: page(search="STRASSE", review="needs-review"),
        "tag filter": lambda: page(tag_selection=selection),
        "amount": lambda: page(sort=["amount:desc"], page=3),
        "compound": lambda: page(sort=["merchant:asc", "account:desc", "amount:asc"]),
        "columns": lambda: page(columns=filters, sort=["category:asc", "date:desc"], page=2),
        "tags sort": lambda: page(sort=["tags:desc", "amount:asc"], tag_index=index),
        "payees": payees,
    }


def measure(count, repeats, fallback):
    with closing(Store(":memory:", month="2026-12", environment="sandbox")) as store:
        index = seed(store, count)
        if fallback:
            store.transaction_register_query = store.transaction_payees = None
        service = LedgerService(store, revision="fictional")
        for label, read in cases(service, index).items():
            read()
            elapsed = []
            for _ in range(repeats):
                started = perf_counter()
                result = read()
                elapsed.append((perf_counter() - started) * 1000)
            fingerprint = sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()[:16]
            size = len(result) if isinstance(result, list) else result["transactionPage"]["count"]
            print(f"{count:6}  {label:12} {median(elapsed):9.2f} ms  {size:6} matches  {fingerprint}", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=10000)
    parser.add_argument("--requests", type=int, default=3)
    parser.add_argument("--fallback", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.rows <= 150000 or not 1 <= args.requests <= 10:
        parser.error("Choose 1–150000 rows and 1–10 requests.")
    measure(args.rows, args.requests, args.fallback)
