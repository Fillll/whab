"""When a value is looked up, what waits for the person, and what reaches the ledger."""

import json
from datetime import date, timedelta
from threading import Event, Thread

import pytest
from whab_plugin_home_value.rentcast import DetailsError, Estimate

from whab.plugins import StoreError

ADDRESS = "12 Example St, Springfield, IL 62701"
NEEDS_DETAILS = "^Add your RentCast key and address to look up a value.$"


def test_first_estimate_waits_for_confirmation(home):
    identifier = home.account(balance=0)
    home.value.configure(identifier, None, ADDRESS, "fictional-key")
    status = home.look_up(Estimate(40500000, 37200000, 43800000))
    assert status["pending"] == {"value": 40500000, "low": 37200000, "high": 43800000}
    assert status["value"] is None and not status["changed"] and home.balance(identifier) == 0
    status = home.confirm()
    assert home.balance(identifier) == 40500000
    assert status == {
        "enabled": True, "account": {"id": identifier, "name": "Example house"},
        "accounts": [{"id": identifier, "name": "Example house"}], "address": ADDRESS, "hasKey": True,
        "value": 40500000, "low": 37200000, "high": 43800000, "lookedUpOn": "2026-12-17", "enteredOn": None,
        "pending": None, "lookupsThisMonth": 1, "lookupLimit": 10, "lookupFailure": None, "changed": True,
    }
    assert home.calls == [(ADDRESS, "fictional-key")]


def test_confirming_or_discarding_twice_is_harmless(tracked):
    tracked.look_up(60000000)
    assert tracked.confirm()["changed"]
    assert not tracked.confirm()["changed"]
    tracked.look_up(90000000)
    assert tracked.value.discard()["pending"] is None
    assert tracked.value.discard()["value"] == 60000000
    assert len(tracked.rows("transactions")) == 1


def test_rise_fall_and_no_change(tracked):
    assert tracked.look_up(41000000)["changed"]
    assert tracked.look_up(40500000)["changed"]
    assert [row["amount"] for row in reversed(tracked.rows("transactions"))] in ([-1000000, 500000], [500000, -1000000])
    tracked.day = date(2026, 12, 20)
    status = tracked.look_up(40500000)
    assert not status["changed"] and status["lookedUpOn"] == "2026-12-20"
    assert len(tracked.rows("transactions")) == 2 and tracked.balance(tracked.id) == 40500000


def test_entry_contents(tracked):
    tracked.look_up(Estimate(40500000, 37200000, 43800000))
    category, = (row for row in tracked.rows("categories") if row["name"] == "Value changes")
    assert (category["group"], category["kind"], category["currency"]) == ("Assets", "income", "USD")
    entry, = tracked.rows("transactions")
    assert {key: entry[key] for key in ("accountId", "date", "merchant", "amount", "categoryId", "reviewed", "note")} == {
        "accountId": tracked.id, "date": "2026-12-17", "merchant": "Home value update", "amount": -500000,
        "categoryId": category["id"], "reviewed": True,
        "note": "RentCast estimate, likely range $372,000 to $438,000",
    }
    tracked.look_up(41000000)
    assert sum(row["name"] == "Value changes" for row in tracked.rows("categories")) == 1
    assert {row["note"] for row in tracked.rows("transactions")} >= {"RentCast estimate"}


def test_an_unreviewed_entry_still_counts(tracked, monkeypatch):
    original = tracked.service.command

    def command(operation, *args, **options):
        if operation == "edit_transaction":
            raise StoreError("busy")
        return original(operation, *args, **options)

    monkeypatch.setattr(tracked.service, "command", command)
    assert tracked.look_up(41000000)["changed"]
    entry, = tracked.rows("transactions")
    assert tracked.balance(tracked.id) == 41000000 and not entry["reviewed"]


def test_budget_is_untouched(tracked):
    def summary():
        data = tracked.service.query("workspace", "personal", month="2026-12")["data"]
        return data["summary"]

    before = summary()
    tracked.look_up(41000000)
    tracked.look_up(40100000)
    assert summary() == before
    assert sum(row["balance"] for row in tracked.rows("accounts")) == 40100000


@pytest.mark.parametrize("value,waits", [
    (50000000, False), (50000001, True), (30000000, False), (29999999, True),
])
def test_jump_threshold(tracked, value, waits):
    status = tracked.look_up(value)
    assert (status["pending"] is not None) is waits
    assert tracked.balance(tracked.id) == (40000000 if waits else value)


@pytest.mark.parametrize("days,looks", [(0, False), (30, False), (31, True), (-5, True)])
def test_due_dates(tracked, days, looks):
    tracked.day += timedelta(days=days)
    tracked.replies.append(41000000)
    status = tracked.value.refresh_due()
    assert len(tracked.calls) == looks and status["changed"] is looks


def test_nothing_is_due_before_setup_or_while_an_estimate_waits(home):
    assert home.value.refresh_due()["enabled"] is False
    home.value.configure(home.account(), None, ADDRESS, "fictional-key")
    home.replies.append(41000000)
    assert home.value.refresh_due()["pending"]["value"] == 41000000
    home.day += timedelta(days=90)
    assert home.value.refresh_due()["pending"]["value"] == 41000000
    assert len(home.calls) == 1


def test_failure_keeps_value_and_waits_a_day(tracked):
    tracked.day += timedelta(days=40)
    before = tracked.value.status()
    tracked.replies.append(StoreError("RentCast is limiting requests. Try again later."))
    after = tracked.value.refresh_due()
    failure = {"on": "2027-01-26", "message": "RentCast is limiting requests. Try again later.", "stopped": False}
    assert after == {**before, "lookupsThisMonth": 1, "lookupFailure": failure}
    assert tracked.value.refresh_due() == after and len(tracked.calls) == 1
    # Asking again is the person's choice; a good answer clears the message.
    assert tracked.look_up(40100000)["lookupFailure"] is None


def test_a_refused_key_or_unknown_address_stops_automatic_lookups(tracked):
    tracked.day += timedelta(days=40)
    tracked.replies.append(DetailsError("RentCast refused the key."))
    assert tracked.value.refresh_due()["lookupFailure"]["stopped"] is True
    for _ in range(12):
        tracked.day += timedelta(days=1)
        assert tracked.value.refresh_due()["lookupFailure"]["message"] == "RentCast refused the key."
    assert len(tracked.calls) == 1
    # Saving the details again starts automatic lookups once more.
    assert tracked.value.configure(tracked.id, None, ADDRESS, "another-key")["lookupFailure"] is None
    tracked.replies.append(41000000)
    assert tracked.value.refresh_due()["changed"]


def test_a_failure_to_record_is_not_hidden_by_an_automatic_lookup(tracked, monkeypatch):
    tracked.day += timedelta(days=40)
    tracked.replies.append(41000000)

    def busy(*args, **options):
        raise StoreError("The ledger is busy.")

    monkeypatch.setattr(tracked.service, "command", busy)
    with pytest.raises(StoreError, match="busy"):
        tracked.value.refresh_due()


@pytest.mark.parametrize("failure", [
    "yesterday", {}, {"on": "20261217", "message": "x", "stopped": False}, {"on": "2026-12-17", "message": 4, "stopped": False},
    {"on": "2026-12-17", "message": "x", "stopped": "no"}, {"on": None, "message": "x", "stopped": True},
])
def test_an_unreadable_saved_failure_is_ignored(tracked, failure):
    tracked.private.write({**tracked.private.read(), "failure": failure})
    assert tracked.value.status()["lookupFailure"] is None


def test_only_the_estimate_the_person_saw_is_used(tracked):
    tracked.look_up(60000000)
    tracked.look_up(90000000)  # Another tab asked again.
    for seen in (60000000, None):
        status = tracked.value.confirm(seen)
        assert status["pending"]["value"] == 90000000 and not status["changed"]
        assert tracked.balance(tracked.id) == 40000000
    assert tracked.value.confirm(90000000)["value"] == 90000000


def test_the_day_after_a_failure_is_automatic_again(tracked):
    tracked.day += timedelta(days=40)
    tracked.replies.extend([StoreError("later"), 41000000])
    assert tracked.value.refresh_due()["lookupFailure"]["message"] == "later"
    tracked.day += timedelta(days=1)
    assert tracked.value.refresh_due()["changed"]


def test_monthly_cap(tracked):
    for _ in range(8):
        tracked.look_up(40000000)
    with pytest.raises(StoreError, match="no reply"):
        tracked.look_up(StoreError("no reply"))
    assert tracked.value.status()["lookupsThisMonth"] == 10
    with pytest.raises(StoreError, match="^This month's limit of 10 lookups is reached. You can still enter a value.$"):
        tracked.value.update()
    assert len(tracked.calls) == 9
    tracked.value.turn_off()
    tracked.value.configure(tracked.id, None, ADDRESS, "fictional-key")
    with pytest.raises(StoreError, match="limit of 10"):
        tracked.value.update()
    # An automatic refresh has nothing to say about the limit.
    tracked.value.configure(tracked.id, None, "14 Example St, Springfield, IL 62701", None)
    assert not tracked.value.refresh_due()["changed"] and len(tracked.calls) == 9
    tracked.day = date(2027, 1, 1)
    tracked.look_up(40000000)
    assert tracked.private.read()["lookups"] == {"2027-01": 1}


def test_enter_value(home):
    identifier = home.account()
    home.value.configure(identifier, None, "", None)
    status = home.value.enter(42000000)
    assert status["changed"] and status["value"] == 42000000 and status["enteredOn"] == "2026-12-17"
    entry, = home.rows("transactions")
    assert entry["note"] == "Entered by you" and entry["amount"] == -2000000
    assert not home.value.enter(42000000)["changed"]
    for value in (0, -1, True, 1.5, None):
        with pytest.raises(StoreError, match="^Enter a value above zero.$"):
            home.value.enter(value)
    assert home.calls == []


def test_an_entered_value_replaces_a_waiting_estimate_and_its_range(tracked):
    tracked.look_up(Estimate(40500000, 37200000, 43800000))
    tracked.look_up(90000000)
    status = tracked.value.enter(42000000)
    assert (status["pending"], status["low"], status["high"]) == (None, None, None)
    # A typed value is not replaced automatically until it is also a month old.
    tracked.day += timedelta(days=20)
    tracked.value.enter(43000000)
    tracked.day += timedelta(days=20)
    tracked.value.refresh_due()
    assert len(tracked.calls) == 2
    assert tracked.look_up(43100000)["enteredOn"] is None


def test_entering_needs_an_account(home):
    with pytest.raises(StoreError, match="^Choose the account that tracks this home.$"):
        home.value.enter(1)


@pytest.mark.parametrize("changes", [
    {"subtype": "vehicle"}, {"currency": "EUR"}, {"balanceUnknown": True, "balance": 0},
    {"type": "depository", "subtype": "checking"},
])
def test_unsuitable_accounts_are_not_offered(home, changes):
    refuse(home, home.account(**changes))


def test_archived_accounts_are_not_offered(home):
    identifier = home.account(balance=0)
    home.command("update_account", accountId=identifier, closed=True)
    refuse(home, identifier)


def test_bank_accounts_are_not_offered(home, monkeypatch):
    identifier, original = home.account(), home.service.query

    def query(operation, *args, **options):
        result = original(operation, *args, **options)
        return {**result, "data": [{**row, "source": "plaid"} for row in result["data"]]} if operation == "accounts" else result

    monkeypatch.setattr(home.service, "query", query)
    refuse(home, identifier)


def refuse(home, identifier):
    assert home.value.status()["accounts"] == []
    with pytest.raises(StoreError, match="^Choose a manual Home account in US dollars with a known balance.$"):
        home.value.configure(identifier, None, ADDRESS, "fictional-key")
    assert home.files == {} and home.private.read() == {}


def test_a_new_account_starts_empty(home):
    status = home.value.configure(None, "Example house", ADDRESS, "fictional-key")
    account, = home.rows("accounts")
    assert status["account"] == {"id": account["id"], "name": "Example house"}
    assert (account["type"], account["subtype"], account["balance"], account["onBudget"]) == ("property", "home", 0, False)
    with pytest.raises(StoreError, match="^An account with this name already exists. Choose it or use another name.$"):
        home.value.configure(None, "example HOUSE ", ADDRESS, None)
    for name in (None, " "):
        with pytest.raises(StoreError, match="^Name the new account.$"):
            home.value.configure(None, name, ADDRESS, None)
    assert len(home.rows("accounts")) == 1


@pytest.mark.parametrize("address,key,message", [
    ("x" * 301, None, "address"), ("12 Example St\nSpringfield", None, "address"), (None, None, "address"),
    (ADDRESS, "", "key"), (ADDRESS, "two words", "key"), (ADDRESS, "kéy", "key"), (ADDRESS, "x" * 201, "key"),
])
def test_details_are_checked_before_anything_is_saved(home, address, key, message):
    with pytest.raises(StoreError, match=message) as failure:
        home.value.configure(None, "Example house", address, key)
    assert key is None or not key or key not in str(failure.value)
    assert home.rows("accounts") == [] and home.files == {} and home.private.read() == {}


def test_new_key_keeps_history_but_a_new_address_starts_again(tracked):
    status = tracked.value.configure(tracked.id, None, f"  {ADDRESS} ", "other-key")
    assert status["lookedUpOn"] == "2026-12-17" and tracked.private.read()["key"] == "other-key"
    status = tracked.value.configure(tracked.id, None, "14 Example St, Springfield, IL 62701", None)
    assert status["lookedUpOn"] is None and tracked.private.read()["key"] == "other-key"
    assert tracked.look_up(40100000)["pending"]["value"] == 40100000


def test_changed_balance_before_confirm(home):
    identifier = home.account(balance=40000000)
    home.value.configure(identifier, None, ADDRESS, "fictional-key")
    home.look_up(41000000)
    home.command("add_transaction", accountId=identifier, date="2026-12-17", merchant="Correction", amount=-200000,
                 categoryId=None, note="")
    assert home.balance(identifier) == 40200000
    home.confirm()
    assert home.balance(identifier) == 41000000
    assert -800000 in [row["amount"] for row in home.rows("transactions")]


@pytest.mark.parametrize("reply", [41000000, StoreError("RentCast could not be reached.")])
def test_two_updates_at_once(tracked, monkeypatch, reply):
    entered, queued, release, outcomes = Event(), Event(), Event(), []
    ordinary = tracked.fetch

    def slow(*details):
        entered.set()
        assert release.wait(5)
        return ordinary(*details)

    tracked.replies.append(reply)
    monkeypatch.setattr(tracked.value, "_fetch", slow)

    def click():
        try:
            outcomes.append(tracked.value.update()["value"])
        except StoreError as error:
            outcomes.append(str(error))

    class Announced:
        """The real lock, saying when a second caller is about to wait for it."""

        def __init__(self, lock):
            self.lock = lock

        def __enter__(self):
            if entered.is_set():
                queued.set()
            return self.lock.__enter__()

        def __exit__(self, *details):
            return self.lock.__exit__(*details)

    monkeypatch.setattr(tracked.value, "_lock", Announced(tracked.value._lock))
    first, second = Thread(target=click), Thread(target=click)
    first.start()
    assert entered.wait(5)
    second.start()
    assert queued.wait(5)
    release.set()
    first.join(5)
    second.join(5)
    assert len(tracked.calls) == 1
    assert outcomes == ([41000000] * 2 if type(reply) is int else [str(reply)] * 2)
    assert len(tracked.rows("transactions")) == (type(reply) is int)


def test_the_ledger_is_free_during_a_lookup(tracked, monkeypatch):
    free = []

    def fetch(*details):
        worker = Thread(target=lambda: free.append(tracked.service.operation_lock.acquire(timeout=2)
                                                   and tracked.service.operation_lock.release() is None))
        worker.start()
        worker.join(5)
        return Estimate(40100000, None, None)

    monkeypatch.setattr(tracked.value, "_fetch", fetch)
    assert tracked.value.update()["changed"] and free == [True]


@pytest.mark.parametrize("lost", ["missing", "damaged"])
def test_missing_private_file(tracked, lost):
    tracked.private.clear()
    if lost == "damaged":
        (tracked.private._root / "budget-1.json").write_text("{")
    status = tracked.reopen().status()
    assert (status["enabled"], status["hasKey"], status["address"], status["value"]) == (False, False, "", 40000000)
    with pytest.raises(StoreError, match=NEEDS_DETAILS):
        tracked.value.update()
    assert not tracked.value.refresh_due()["changed"] and tracked.calls == []
    assert tracked.value.configure(tracked.id, None, ADDRESS, "fictional-key")["enabled"]


def test_turn_off(tracked):
    tracked.look_up(41000000)
    tracked.look_up(90000000)
    status = tracked.value.turn_off()
    assert (status["enabled"], status["hasKey"], status["address"], status["pending"]) == (False, False, "", None)
    assert status["account"]["id"] == tracked.id and status["value"] == 41000000
    assert tracked.private.read().keys() == {"lookups"} and len(tracked.rows("transactions")) == 1
    with pytest.raises(StoreError, match=NEEDS_DETAILS):
        tracked.value.update()


def test_turning_off_before_any_lookup_leaves_nothing_behind(home):
    home.value.configure(home.account(), None, ADDRESS, "fictional-key")
    assert not home.value.turn_off()["hasKey"]
    assert home.private.read() == {}


def test_a_different_address_after_turning_off_is_a_new_home(tracked):
    tracked.value.turn_off()
    tracked.value.configure(tracked.id, None, "14 Example St, Springfield, IL 62701", "fictional-key")
    assert tracked.look_up(40100000)["pending"]["value"] == 40100000


def test_an_account_archived_during_a_lookup_is_left_alone(tracked, monkeypatch):
    def fetch(*details):
        tracked.command("update_account", accountId=tracked.id, subtype="vehicle")
        return Estimate(41000000, None, None)

    monkeypatch.setattr(tracked.value, "_fetch", fetch)
    with pytest.raises(StoreError, match="^Choose the account that tracks this home.$"):
        tracked.value.update()
    assert tracked.rows("transactions") == [] and tracked.balance(tracked.id) == 40000000


def test_a_removed_account_stops_lookups(tracked):
    tracked.command("update_account", accountId=tracked.id, subtype="vehicle")
    status = tracked.value.status()
    assert status["account"] is None and status["value"] is None and not status["enabled"]
    with pytest.raises(StoreError, match="^Choose the account that tracks this home.$"):
        tracked.value.update()
    assert not tracked.value.refresh_due()["changed"] and tracked.calls == []


def test_budget_file_has_no_private_details(tracked):
    tracked.look_up(41000000)
    saved = tracked.files["home-value.json"]
    assert json.loads(saved).keys() == {"accountId", "lookedUpOn", "enteredOn", "value", "low", "high", "pending"}
    assert b"Example St" not in saved and b"fictional-key" not in saved


@pytest.mark.parametrize("damage", [
    b"{", b"[]", b"{}", b"\xff", {"accountId": 5}, {"lookedUpOn": "soon"}, {"enteredOn": 5}, {"value": "1"},
    {"value": True}, {"low": -1}, {"pending": {"value": None, "low": None, "high": None}}, {"pending": {"value": 1}},
    {"pending": 5}, {"extra": 1},
])
def test_a_damaged_budget_file_means_setting_up_again(tracked, damage):
    saved = json.loads(tracked.files["home-value.json"])
    tracked.files["home-value.json"] = damage if type(damage) is bytes else json.dumps({**saved, **damage}).encode()
    status = tracked.value.status()
    assert status["account"] is None and not status["enabled"] and status["pending"] is None
