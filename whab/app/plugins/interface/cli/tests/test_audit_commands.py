"""Offline fixtures isolate integration metadata from the invoking session."""

from argparse import Namespace

import pytest
from whab_plugin_cli import audit_commands as audit
from whab_plugin_cli import client, console
from whab_plugin_cli.config import ConfigError


def test_agent_environment_and_explicit_metadata(monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "fictional-automatic")
    monkeypatch.setenv("WHAB_AGENT", "Codex")
    args = Namespace(agent=None, audit_sessionId=None)
    assert audit.metadata(args)["sessionId"] == "fictional-automatic"
    assert args.agent == "Codex"
    monkeypatch.setenv("WHAB_SESSION_ID", "fictional-shared")
    assert audit.metadata(args)["sessionId"] == "fictional-shared"
    args.audit_sessionId = "explicit"
    assert audit.metadata(args)["sessionId"] == "explicit"
    monkeypatch.delenv("WHAB_AGENT")
    monkeypatch.delenv("WHAB_SESSION_ID")
    with pytest.raises(ConfigError):
        audit.metadata(Namespace(agent=None, audit_sessionId="fictional"))
    with pytest.raises(ConfigError):
        audit.metadata(Namespace(agent="Demo", audit_sessionName="No ID"))
    assert audit.metadata(Namespace(audit_reason="Correction")) == {"reason":"Correction"}


def test_feature_and_command_session():
    args = ["--url", "https://fictional.invalid", "--budget", "practice"]
    for choice in [["command", "review_transactions", "--audit-agent", "Demo", "--batch", "A"],
                   ["feature-command", "subscriptions", "set_label", "--agent", "Demo"]]:
        values = [*args, *choice, "--parameters", "{}", "--revision", "previous", "--request-id", "intent",
                  "--session-id", "fictional"]
        request = client.request(client.parser(values).parse_args(values), "x" * 32)
        assert request[-1]["json"]["history"]["sessionId"] == "fictional"


def test_full_discovery_and_output(monkeypatch, capsys):
    def execute(args, *_):
        params = audit.parameters(args)["audit"]
        assert params["limit"] == 1
        summary = {"changes": 2}
        session = dict(name="Review", id="fixture", agent="Demo", last="2026-01-02", summary={"events":1})
        event = dict(timestamp="2026-01-02", actor={"name":"Demo","type":"agent","interface":"cli"},
                     session=session, reason="Synthetic", transactionId="t", eventId="id", operation="edit", action="change",
                     changes=[dict(field="amount", before=1234, after=None)])
        return {"data":dict(summary=summary, events=[event], sessions=[session], next="older",
                           transaction=dict(original=None, current={"amount":1234}, providerValues=None, latest={}))}
    monkeypatch.setattr(console, "execute", execute)
    for read in [["trnx", "history", "t", "--original"], ["history", "session", "a", "--summary"],
                 ["history", "list", "--events"], ["history", "sessions", "--agent", "Demo"],
                 ["history", "show", "id~1"]]:
        assert console.main(["Practice", *read, "--format", "table", "--before", "page", "--limit", "1"]) == 0
        body = capsys.readouterr().out
        assert "Review" in body and "1234" in body and "Unavailable" in body and "--before older" in body
    assert audit.table({"data":{"summary":{"changes":0},"next":None}}) == "changes 0"
    event = execute(audit_args(), None)["data"]["events"][0]
    event.update(reason=None, session=None, transactionId=None)
    assert "Budget" in audit.table({"data":{"summary":{}, "next":None, "events":[event]}})


def audit_args():
    args = ["BUDGET", "Practice", "trnx", "history", "t", "--limit", "1"]
    return console.parser(console.options_parser(), args).parse_args(args)
