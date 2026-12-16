"""Exercise the local-only terminal contract with a fictional, in-memory operator."""

from collections import deque

import pytest

from whab import household_operator as operator


class Terminal:
    def __init__(self, *lines):
        self.lines = deque(lines)
        self.ready = self.startup = self.demo = self.hidden = False

    def write(self, text):
        self.ready |= "No invitation issued" in text
        self.startup |= "Garden (startup)" in text
        self.demo |= "Fictional Demo" in text
        self.hidden |= "\033[?1049l" in text

    def flush(self):
        pass

    def readline(self):
        return self.lines.popleft() + "\n"


class Reply:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        return self

    def json(self):
        return self.data


class Local:
    def __init__(self):
        self.posts = []
        self.budgets = [
            {"id": "default", "name": "Garden", "active": True},
            {"id": "travel", "name": "Family travel", "active": False},
            {"id": "demo", "name": "Fictional Demo", "active": False},
        ]
        self.people = {
            "policy": "single-budget",
            "budgets": self.budgets,
            "people": [
                {"id": "fern", "name": "Fern", "role": "owner", "budgetId": "default"},
                {"id": "fern-trip", "name": "Fern", "role": "view", "budgetId": "travel"},
            ],
        }

    def get(self, path):
        if path == "/api/local/v1/budgets":
            return Reply({"budgets": self.budgets[:-1]})
        assert path == "/budgets/home/api/household-access"
        return Reply(self.people)

    def post(self, path, json):
        self.posts.append((path, json))
        return Reply({"code": "x" * 32})


def test_operator_needs_tty_and_existing_host_without_starting_or_issuing(monkeypatch, tmp_path):
    def forbidden(*args):
        pytest.fail("Do not discover the runtime from a redirected terminal")

    monkeypatch.setattr(operator.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(operator, "read_endpoint", forbidden)
    with pytest.raises(ValueError, match="private interactive terminal"):
        operator.operate(str(tmp_path), "sandbox", "invite-owner")
    client = Local()
    for policy in ("single-budget", None):
        client.people["policy"] = policy
        terminal = Terminal()
        operator._operate(client, terminal, "check")
        assert terminal.ready and not client.posts
    with pytest.raises(ValueError):
        operator._operate(client, Terminal(), "invite-owner")
    assert not client.posts


@pytest.mark.parametrize("action,lines,expected", [
    ("invite-owner", ("1", "Fern"), {"budgetId": "default", "name": "Fern", "role": "owner"}),
    ("invite-owner", ("2", "Fern"), {"budgetId": "travel", "name": "Fern", "role": "owner"}),
    ("invite-owner", ("3", "Fern"), {"budgetId": "demo", "name": "Fern", "role": "view"}),
    ("invite-member", ("1", "2", "Clover"), {"budgetId": "default", "name": "Clover", "role": "edit"}),
    ("invite-member", ("2", "1", "Clover"), {"budgetId": "travel", "name": "Clover", "role": "view"}),
    ("recover-owner", ("1",), {"budgetId": "default", "name": "Fern", "role": "owner", "replaceId": "fern"}),
    ("recover-member", ("1",), {"budgetId": "travel", "name": "Fern", "role": "view", "replaceId": "fern-trip"}),
])
def test_operator_one_key_only_and_no_captured_code(action, lines, expected, capsys):
    client = Local()
    terminal = Terminal(*lines, "yes", "")
    operator._operate(client, terminal, action)
    assert client.posts == [("/budgets/home/api/household-access/invite", expected)]
    assert terminal.hidden
    if action.startswith("invite"):
        assert terminal.startup and terminal.demo
    assert capsys.readouterr() == ("", "")


def test_explicit_removal_or_cancel():
    client = Local()
    operator._operate(client, Terminal("1", "no"), "remove-key")
    operator._operate(client, Terminal("1", "Fern", "no"), "invite-owner")
    with pytest.raises(ValueError):
        operator._operate(client, Terminal("0"), "invite-owner")
    assert not client.posts
    operator._operate(client, Terminal("2", "remove"), "remove-key")
    assert client.posts == [("/budgets/home/api/household-access/remove", {"id": "fern-trip"})]


def test_status_only_approval_reads_a_single_decision_without_catalog(monkeypatch, capsys):
    import io
    import json

    decision = {"name": "Fern", "target": "named", "budgetName": "Garden", "role": "edit",
                "reference": "ABCD-EFGH-JKLM"}

    class Operator:
        def get(self, path):
            assert path == "/api/local/v1/household-setup"
            return Reply({"status": "ready"})

        def post(self, path, json):
            assert path == "/api/local/v1/household-setup"
            assert json == decision
            return Reply({"status": "approved"})

    client = Operator()
    operator._approval(client, "check-approval")
    assert capsys.readouterr() == ("ready\n", "")
    monkeypatch.setattr(operator.sys, "stdin", io.StringIO(json.dumps(decision)))
    operator._approval(client, "approve-request")
    assert capsys.readouterr() == ("approved\n", "")
    for value in ("", "[]", "{" + '"name":"Fern",' + json.dumps(decision)[1:],
                  json.dumps({**decision, "extra": False}), "x" * 4097, "{}{}"):
        monkeypatch.setattr(operator.sys, "stdin", io.StringIO(value))
        with pytest.raises(ValueError):
            operator._approval(client, "approve-request")
        assert capsys.readouterr() == ("", "")


def test_operator_approval_no_host_is_sanitized(monkeypatch, tmp_path):
    monkeypatch.setattr(operator, "read_endpoint", lambda _: None)
    for action in ("check-approval", "approve-request"):
        with pytest.raises(ValueError, match="Setup approval unavailable"):
            operator.operate(str(tmp_path), "sandbox", action)
