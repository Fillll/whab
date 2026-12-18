"""Decide when to look up a home's value and record each change in the ledger."""

import json
from collections.abc import Callable
from datetime import date
from threading import Lock
from uuid import uuid4

from whab.plugins import StoreError

from .rentcast import DetailsError, Estimate, fetch_estimate

WORKSPACE = "personal"
STATE_FILE = "home-value.json"
REFRESH_DAYS = 30
MONTHLY_LOOKUPS = 10
JUMP = 4  # A change above one quarter of the current value waits for confirmation.
CATEGORY = "Value changes"
_CHOOSE = "Choose the account that tracks this home."
_EMPTY = {"accountId": None, "lookedUpOn": None, "enteredOn": None, "value": None, "low": None, "high": None,
          "pending": None}


def _money(value):
    return value is None or type(value) is int and value > 0


def _load(raw):
    """The saved state, or an empty one when an imported budget holds something else."""
    try:
        state = json.loads(raw)
        pending = state["pending"]
        for name in ("lookedUpOn", "enteredOn"):
            if state[name] is not None:
                date.fromisoformat(state[name])
        if (state.keys() == _EMPTY.keys() and (state["accountId"] is None or type(state["accountId"]) is str)
                and all(_money(state[name]) for name in ("value", "low", "high"))
                and (pending is None or pending.keys() == {"value", "low", "high"}
                     and all(map(_money, pending.values())) and pending["value"] is not None)):
            return state
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return dict(_EMPTY)


def _failure(details):
    """Why the last lookup failed, when the private file holds a readable reason."""
    failure = details.get("failure")
    try:
        if (type(failure["message"]) is str and type(failure["stopped"]) is bool
                and date.fromisoformat(failure["on"]).isoformat() == failure["on"]):
            return {name: failure[name] for name in ("on", "message", "stopped")}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _eligible(row):
    return (row["type"] == "property" and row.get("subtype") == "home" and row["source"] == "manual"
            and row["currency"] == "USD" and not row.get("closed") and not row.get("balanceUnknown"))


def _note(low, high):
    if low is None or high is None:
        return "RentCast estimate"
    return f"RentCast estimate, likely range ${round(low / 100):,} to ${round(high / 100):,}"


def _checked_address(address):
    if type(address) is not str or len(address) > 300 or not address.isprintable():
        raise StoreError("Enter the address on one line, up to 300 characters.")
    return address.strip()


def _checked_key(key):
    if key is not None and (type(key) is not str or not 1 <= len(key) <= 200 or not key.isascii()
                            or not key.isprintable() or " " in key):
        raise StoreError("Enter the RentCast key exactly as RentCast shows it.")
    return key


class HomeValue:
    """One budget's tracked home. Lookups are serialized; the ledger is locked only to record."""

    def __init__(self, service, budget, private, *, fetch: Callable[[str, str], Estimate] = fetch_estimate,
                 today: Callable[[], date] = date.today):
        self._service, self._budget, self._private = service, budget, private
        self._fetch, self._today = fetch, today
        self._lock = Lock()
        self._finished = 0
        self._failure = None

    # Saved details

    def _state(self):
        raw = self._budget.read_file(STATE_FILE)
        return dict(_EMPTY) if raw is None else _load(raw)

    def _save(self, state):
        raw = json.dumps(state).encode()
        self._service.external_mutation(lambda: self._budget.write_file(STATE_FILE, raw))

    def _details(self):
        try:
            return self._private.read()
        except StoreError:
            return {}

    def _lookups(self, details):
        month = self._today().isoformat()[:7]
        saved = details.get("lookups")
        count = saved.get(month, 0) if type(saved) is dict else 0
        return month, count if type(count) is int else MONTHLY_LOOKUPS

    # The ledger

    def _accounts(self):
        return [row for row in self._service.query("accounts", WORKSPACE)["data"] if _eligible(row)]

    def _account(self, state):
        return next((row for row in self._accounts() if row["id"] == state["accountId"]), None)

    def _command(self, operation, **payload):
        return self._service.command(operation, WORKSPACE, payload, request_id=uuid4().hex,
                                     expected_revision=self._service.revision)["data"]

    def _category(self):
        for row in self._service.query("categories", WORKSPACE)["data"]:
            if row["name"] == CATEGORY and row["currency"] == "USD" and row.get("kind") == "income":
                return row["id"]
        return self._command("add_category", name=CATEGORY, group="Assets", target=0, currency="USD", kind="income")

    def _record(self, state, value, note):
        """Move the account to this value with one reviewed entry; nothing when it is already there."""
        with self._service.operation_lock:
            account = self._account(state)
            if account is None:
                raise StoreError(_CHOOSE)
            if account["balance"] == value:
                return False
            entry = self._command(
                "add_transaction", accountId=account["id"], date=self._today().isoformat(),
                merchant="Home value update", amount=account["balance"] - value, categoryId=self._category(), note=note)
            try:
                self._command("edit_transaction", transactionId=entry, reviewed=True)
            except StoreError:
                pass  # The value is right; the entry just waits in the review list.
            return True

    def _accept(self, state, estimate):
        changed = self._record(state, estimate["value"], _note(estimate["low"], estimate["high"]))
        state.update(estimate, pending=None, enteredOn=None)
        return changed

    # What the person can do

    def status(self, changed: bool = False) -> dict:
        state, details, accounts = self._state(), self._details(), self._accounts()
        account = next((row for row in accounts if row["id"] == state["accountId"]), None)
        address, key = details.get("address") or "", details.get("key")
        return {
            "enabled": bool(account and address and key),
            "account": account and {"id": account["id"], "name": account["name"]},
            "accounts": [{"id": row["id"], "name": row["name"]} for row in accounts],
            "address": address, "hasKey": bool(key), "value": account and account["balance"] or None,
            **{name: state[name] for name in ("low", "high", "lookedUpOn", "enteredOn", "pending")},
            "lookupsThisMonth": self._lookups(details)[1], "lookupLimit": MONTHLY_LOOKUPS,
            "lookupFailure": _failure(details), "changed": changed,
        }

    def configure(self, account_id: str | None, account_name: str | None, address: str, key: str | None) -> dict:
        address, key = _checked_address(address), _checked_key(key)
        with self._lock:
            if account_id is not None:
                if all(row["id"] != account_id for row in self._accounts()):
                    raise StoreError("Choose a manual Home account in US dollars with a known balance.")
            else:
                account_name = (account_name or "").strip()
                if not account_name:
                    raise StoreError("Name the new account.")
                if any(row["name"].strip().casefold() == account_name.casefold()
                       for row in self._service.query("accounts", WORKSPACE)["data"]):
                    raise StoreError("An account with this name already exists. Choose it or use another name.")
            details, state = self._details(), self._state()
            same_home = (account_id is not None and state["accountId"] == account_id
                         and details.get("address") == address)
            details.pop("failure", None)
            self._private.write({**details, "address": address, **({"key": key} if key else {})})
            if not same_home:
                if account_id is None:
                    account_id = self._command("add_account", name=account_name, type="property", subtype="home",
                                               balance=0, currency="USD")
                self._save({**_EMPTY, "accountId": account_id})
            return self.status()

    def update(self) -> dict:
        """Look up the value now. A second click during a lookup shares its result."""
        seen = self._finished
        with self._lock:
            if self._finished != seen:
                if self._failure is not None:
                    raise StoreError(self._failure)
                return self.status()
            return self.status(self._look_up())

    def refresh_due(self) -> dict:
        """Look up the value only when the last one is over 30 days old. A failed lookup is in the status."""
        with self._lock:
            try:
                return self.status(self._is_due() and self._look_up())
            except StoreError:
                if self._failure is None:
                    raise
                return self.status()

    def _is_due(self):
        state, details, today = self._state(), self._details(), self._today()
        failure = _failure(details)
        if (state["pending"] or failure and (failure["stopped"] or failure["on"] == today.isoformat())
                or not details.get("address") or not details.get("key")
                or self._lookups(details)[1] >= MONTHLY_LOOKUPS or self._account(state) is None):
            return False
        latest = max((state[name] for name in ("lookedUpOn", "enteredOn") if state[name]), default=None)
        return latest is None or not 0 <= (today - date.fromisoformat(latest)).days <= REFRESH_DAYS

    def _look_up(self):
        self._failure = None
        state, details = self._state(), self._details()
        address, key = details.get("address"), details.get("key")
        if not address or not key:
            raise StoreError("Add your RentCast key and address to look up a value.")
        if self._account(state) is None:
            raise StoreError(_CHOOSE)
        month, count = self._lookups(details)
        if count >= MONTHLY_LOOKUPS:
            raise StoreError(f"This month's limit of {MONTHLY_LOOKUPS} lookups is reached. You can still enter a value.")
        # Count before asking, so a crash or failure can never allow extra paid requests.
        details["lookups"] = {month: count + 1}
        self._private.write(details)
        try:
            estimate = self._fetch(address, key)
        except StoreError as error:
            self._failure = str(error)
            self._private.write({**details, "failure": {
                "on": self._today().isoformat(), "message": self._failure, "stopped": isinstance(error, DetailsError)}})
            raise
        finally:
            self._finished += 1
        if details.pop("failure", None):
            self._private.write(details)
        return self._receive(state, {"value": estimate.value, "low": estimate.low, "high": estimate.high})

    def _receive(self, state, estimate):
        account = self._account(state)
        if account is None:
            raise StoreError(_CHOOSE)
        first, balance = state["value"] is None, account["balance"]
        state["lookedUpOn"] = self._today().isoformat()
        changed = False
        if first or abs(estimate["value"] - balance) * JUMP > abs(balance):
            state["pending"] = estimate
        else:
            changed = self._accept(state, estimate)
        self._save(state)
        return changed

    def confirm(self, value: int | None) -> dict:
        """Use the waiting estimate, but only if it is still the one the person saw."""
        with self._lock:
            state = self._state()
            if state["pending"] is None or state["pending"]["value"] != value:
                return self.status()
            changed = self._accept(state, state["pending"])
            self._save(state)
            return self.status(changed)

    def discard(self) -> dict:
        with self._lock:
            state = self._state()
            if state["pending"] is not None:
                self._save({**state, "pending": None})
            return self.status()

    def enter(self, value: int) -> dict:
        if type(value) is not int or value <= 0:
            raise StoreError("Enter a value above zero.")
        with self._lock:
            state = self._state()
            changed = self._record(state, value, "Entered by you")
            self._save({**state, "enteredOn": self._today().isoformat(), "low": None, "high": None, "pending": None})
            return self.status(changed)

    def turn_off(self) -> dict:
        """Forget the key and address. The account, its value and its history stay."""
        with self._lock:
            lookups = self._details().get("lookups")
            if lookups:
                self._private.write({"lookups": lookups})
            else:
                self._private.clear()
            state = self._state()
            if state["pending"] is not None:
                self._save({**state, "pending": None})
            return self.status()
