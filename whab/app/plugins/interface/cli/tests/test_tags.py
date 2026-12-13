"""Agent discovery and fail-closed handling of older servers."""

from argparse import Namespace
from unittest.mock import Mock, patch

import pytest
from whab_plugin_cli import console, insight_commands, tag_commands, transaction_search


def test_tags_and_search_reject_old_or_misdirected_hosts():
    args = Namespace(tag_action="list", tag=["Work"], merchant=[], since=None, until=None, month=None)
    wrong = Mock(return_value={"budgetId": "other"})
    with pytest.raises(ValueError, match="Invalid tag response"):
        tag_commands.execute_tags(None, "demo", "", args, wrong, ValueError)
    for result in ({}, None):
        with patch.object(transaction_search, "optimized_read", return_value=result):
            with pytest.raises(ValueError, match="Update the budget host"):
                transaction_search.execute_search(None, "demo", "", args,
                    Mock(return_value={"budgetId": "demo", "revision": "one", "data": []}), ValueError)


def test_tag_help_offline(capsys):
    for action in ("list", "create", "rename", "delete", "assign", "remove", "history"):
        with pytest.raises(SystemExit) as done:
            console.main(["Practice", "tags", action, "--help"])
        assert done.value.code == 0
        assert "whab Practice tags" in capsys.readouterr().out


def test_subscription_tag_filters_only_apply_to_report():
    args = Namespace(report="subscriptions", tag=["Work"], exclude_tag=["Tax"], untagged="1",
                     subscription_view="payments", month="2026-10", currency="USD",
                     account=None, category=None, payee=None, cadence=None)
    request = Mock(return_value={"budgetId": "demo", "revision": "rev", "data": {
        "report": "subscriptions", "month": "2026-10", "currency": "USD"}})
    with pytest.raises(ValueError, match="management"):
        insight_commands.read_report(None, "demo", "", args, request, ValueError)
    args.subscription_view = None
    insight_commands.read_report(None, "demo", "", args, request, ValueError)
    assert request.call_args.kwargs["json"]["tags"] == {
        "tag": ["Work"], "exclude_tag": ["Tax"], "untagged": ["1"]}
