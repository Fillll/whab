"""Offline command discovery through a fictional CLI transport."""

import json
from contextlib import contextmanager

import httpx
import pytest
from whab_plugin_cli import console

from whab.plugins.documentation import plugin_document
from whab.plugins.operation_schema import validate_value


def test_offline_agent_can_follow_property_manuscript(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    def help_text(*argv):
        with pytest.raises(SystemExit) as status:
            console.main(["--environment", "sandbox", "--home", str(tmp_path), *argv, "--help"])
        assert status.value.code == 0
        return capsys.readouterr().out
    assert "BUDGET property" in help_text()
    assert "property" in help_text("Practice")
    root = help_text("Practice", "property")
    steps = ("plugin enable property", "plugin status", "restart_required", "without polling",
             "plugin status", "active: true", "property list --include-archived")
    offset = 0
    for step in steps:
        offset = root.index(step, offset) + len(step)
    for command in ("list", "search", "get", "create", "edit", "archive", "value", "period set", "period remove"):
        text = help_text("Practice", "property", *command.split())
        assert "whab Practice property " + command in text and "JSON" in text
        if command not in ("list", "search", "get"):
            assert "--revision" in text and "--request-id" in text and "--dry-run" in text
    with pytest.raises(SystemExit) as status:
        console.main(["--environment", "sandbox", "--home", str(tmp_path), "Practice","property","create"])
    assert status.value.code == 2 and "error" in json.loads(capsys.readouterr().err)


def test_agent_reads_previews_and_sends_exact_feature_commands(tmp_path, monkeypatch, capsys):
    schemas = {row["name"]:row["input"] for row in plugin_document("property")["operations"]}
    calls = []

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200,json={"budgets":[{"id":"test","name":"Practice"}]})
        body = json.loads(request.content)
        post = request.url.path.endswith("/commands")
        assert request.url.path == "/budgets/test/api/local/v1/" + ("commands" if post else "queries")
        feature = body["payload" if post else "parameters"]
        action, params = feature["action"], feature["parameters"]
        assert body["operation"] == "feature" and body["workspace"] == "personal" and feature["pluginId"] == "property"
        validate_value(schemas[action], params)
        if post:
            assert params["budgetId"] == "test" and params["requestId"] == body["request_id"]
            assert body["expected_revision"] == "rev"
        calls.append((action,params))
        data = {"properties":[{"propertyId":"maple","accountId":"house"}]} if action == "list" else {}
        return httpx.Response(200,json={"budgetId":"test","revision":"rev","data":data})

    @contextmanager
    def local(home, environment, **kwargs):
        assert home == str(tmp_path) and environment == "sandbox"
        with httpx.Client(transport=httpx.MockTransport(respond),base_url="https://fictional.example.test") as client:
            yield client

    monkeypatch.setattr(console, "local_connection", local)
    def run(*argv, fail=False):
        assert console.main(["--home",str(tmp_path),"--environment","sandbox","Practice","property",*argv]) == int(fail)
        captured = capsys.readouterr()
        return json.loads(captured.err if fail else captured.out)

    read = run("list", "--include-archived")
    first = read["data"]["properties"][0]
    guard = ["--currency","USD","--request-id","test-one","--revision",read["revision"]]
    target = [first["propertyId"],"--account-id",first["accountId"],*guard]
    run("get", first["propertyId"])
    run("search","map")
    assert calls[-1][0] == "list" and calls[-1][1]["search"] == "map"
    new = ["create","--name","Birch","--new-account","Birch home",*guard]
    assert "opening-balance" in run(*new,fail=True)["error"]
    run(*new,"--opening-balance","20500000","--dry-run")
    assert calls[-1][0] == "preview" and calls[-1][1]["parameters"]["openingBalance"] == 20500000
    assert "Stale" in run(*new,"--opening-balance","20500000","--dry-run","--revision","old",fail=True)["error"]
    run(*new,"--opening-balance","20500000")
    run("create","--name","Elm","--account-id","unused",*guard)
    run("edit",*target,"--clear-purchase-price","--county","Example")
    assert calls[-1][1]["purchasePrice"] is None and "parcelId" not in calls[-1][1]
    run("period","set",*target,"--start","2021-01-01","--current","--status","rented")
    assert calls[-1][1]["current"] is True
    run("period","remove",*target,"--period-id","period")
    run("value",*target,"--date","2024-05-01","--value","5025050","--source","Appraisal",
        "--author","Sam","--rationale","Fictional comparable")
    assert calls[-1][1]["value"] == 5025050
    run("archive",*target)
    assert {action for action, _ in calls} == set(schemas)
