"""A real in-memory ledger, private folder and fictional RentCast replies."""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from whab_plugin_home_value.private import PrivateDetails
from whab_plugin_home_value.rentcast import Estimate
from whab_plugin_home_value.valuation import HomeValue
from whab_plugin_sqlite import Store

from whab.plugins import StoreError
from whab.services.ledger import LedgerService

ADDRESS = "12 Example St, Springfield, IL 62701"


class Home:
    """Everything a test needs to act on one fictional home."""

    def __init__(self, tmp_path):
        self.store = Store(":memory:", month="2026-12")
        self.service = LedgerService(self.store)
        self.files = {}
        self.budget = SimpleNamespace(read_file=self.files.get, write_file=self.files.__setitem__)
        self.private = PrivateDetails("budget-1", tmp_path / "private")
        self.day = date(2026, 12, 17)
        self.replies = []
        self.calls = []
        self.value = self.reopen()

    def reopen(self):
        self.value = HomeValue(self.service, self.budget, self.private, fetch=self.fetch, today=lambda: self.day)
        return self.value

    def fetch(self, address, key):
        self.calls.append((address, key))
        reply = self.replies.pop(0)
        if isinstance(reply, StoreError):
            raise reply
        return reply if isinstance(reply, Estimate) else Estimate(reply, None, None)

    def command(self, operation, **payload):
        return self.service.command(operation, "personal", payload, request_id=uuid4().hex,
                                    expected_revision=self.service.revision)["data"]

    def rows(self, operation):
        return self.service.query(operation, "personal")["data"]

    def account(self, **changes):
        return self.command("add_account", **{"name": "Example house", "type": "property", "subtype": "home",
                                              "balance": 40000000, "currency": "USD", **changes})

    def balance(self, identifier):
        return next(row["balance"] for row in self.rows("accounts") if row["id"] == identifier)

    def confirm(self):
        """Use the estimate now waiting, as the form does."""
        pending = self.value.status()["pending"]
        return self.value.confirm(pending and pending["value"])

    def look_up(self, *replies):
        self.replies.extend(replies)
        return self.value.update()


@pytest.fixture
def home(tmp_path):
    example = Home(tmp_path)
    yield example
    example.store.close()


@pytest.fixture
def tracked(home):
    """A home whose first estimate of $400,000 was already confirmed."""
    home.id = home.account()
    home.value.configure(home.id, None, ADDRESS, "fictional-key")
    home.look_up(40000000)
    home.confirm()
    home.calls.clear()
    return home
