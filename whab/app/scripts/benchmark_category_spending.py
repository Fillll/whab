"""Compare exact By category totals on the register and compact read paths.

The default is a fictional in-memory Sandbox. --worker uses a temporary
Sandbox with the installed SQLite worker. --fragment measures the full
in-process page fragment. No existing budget is opened.
"""

from argparse import ArgumentParser
from contextlib import ExitStack, closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from benchmark_register_queries import seed
from whab_plugin_sqlite import Store

from whab.plugins import StorageContext
from whab.plugins.storage_proxy import StorageWorkerProxy
from whab.plugins.storage_worker import StorageWorker
from whab.services.ledger import LedgerService
from whab.services.transaction_tags import Selection


def measure(read, requests):
    result = read()
    times = []
    for _ in range(requests):
        start = perf_counter()
        observed = read()
        times.append(1000 * (perf_counter() - start))
        if observed != result:
            raise ValueError("Inconsistent result across identical reads.")
    return result, median(times)


def populate(store, count):
    index = seed(store, count)
    store.db.execute("UPDATE transactions SET pending=0, amount=CASE WHEN amount=0 THEN 1 ELSE amount END "
                     "WHERE workspace='personal'")
    accounts = tuple(row["id"] for row in store.accounts("personal") if row["currency"] == "USD")
    return index, accounts


def compare_fragment(count, requests):
    from unittest.mock import patch

    from fastapi.testclient import TestClient
    from whab_plugin_web.plugin import plugin

    from whab.app import create_app
    from whab.config import Settings
    from whab.plugins import PluginRegistry

    with TemporaryDirectory(prefix="whab-fictional-report-") as home, closing(
        Store(":memory:", month="2026-12", environment="sandbox")
    ) as store:
        populate(store, count)
        settings = Settings(Path(home), 5173, "sandbox", "", "", "", False, "", "", (), ui="web")
        app = create_app(store=store, settings=settings, plugins=PluginRegistry((plugin,)))
        with TestClient(app, base_url="https://127.0.0.1:5173") as client:
            def read():
                response = client.get(
                    "/budgets/home/insights/2026-12/usd?insight_report=categories&overview_period=selected&overview_year=2026",
                    headers={"X-WHAB-Page-Fragment": "1"},
                )
                response.raise_for_status()
                if b'data-spending-chart="linear"' not in response.content:
                    raise ValueError("Expected a category report.")
                return response.content

            with patch.object(store, "category_spending_totals", None), patch.object(store, "category_report_metadata", None):
                previous, before = measure(read, requests)
            actual, after = measure(read, requests)
            if actual != previous:
                raise ValueError("The category report changed.")
            print(f"{count} posted rows, fragment median of {requests} after warmup")
            print(f"year             register {before:8.1f} ms  compact {after:8.1f} ms  identical HTML")


def compare(count, requests, worker):
    with ExitStack() as stack:
        if worker:
            home = Path(stack.enter_context(TemporaryDirectory(prefix="whab-fictional-totals-")))
            path = home / "data" / "whab-sandbox.sqlite"
            with closing(Store(path, month="2026-12", environment="sandbox")) as fixture:
                index, accounts = populate(fixture, count)
            store = stack.enter_context(closing(StorageWorkerProxy(
                StorageWorker("sqlite"), StorageContext(home, "sandbox", {}), home / "intents",
            )))
        else:
            store = stack.enter_context(closing(Store(":memory:", month="2026-12", environment="sandbox")))
            index, accounts = populate(store, count)
        if not callable(getattr(store, "category_spending_totals", None)):
            raise ValueError("Install the bundled SQLite plugin to measure the compact read.")
        paged = LedgerService(SimpleNamespace(transaction_register_page=store.transaction_register_page))
        compact = LedgerService(store)
        print(f"{count} posted rows, {'worker' if worker else 'direct'}, median of {requests} after warmup")
        for label, start, end, options in [
            ("year", "2026-01-01", "2026-12-31", {"account_ids": accounts}),
            ("partial + tags", "2026-02-15", "2026-11-06",
             {"account_ids": accounts[:5], "tag_selection": Selection(set(index.members))}),
            ("month", "2026-12-01", "2026-12-31", {}),
        ]:
            def read(service):
                return service.insight_spending("personal", start[:7], end[:7], "USD", date_bounds=(start, end),
                                                include_off_budget=True, **options)

            previous, before = measure(lambda: read(paged), requests)
            actual, after = measure(lambda: read(compact), requests)
            if actual != previous:
                raise ValueError(f"Different spending results for {label}.")
            print(f"{label:16} register {before:8.1f} ms  compact {after:8.1f} ms  equal", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--worker", action="store_true")
    mode.add_argument("--fragment", action="store_true")
    parser.add_argument("--rows", type=int, default=25_000)
    parser.add_argument("--requests", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.rows <= 30_000 or not 1 <= args.requests <= 10:
        parser.error("Choose 1–30000 rows and 1–10 requests.")
    if args.fragment:
        compare_fragment(args.rows, args.requests)
    else:
        compare(args.rows, args.requests, args.worker)
