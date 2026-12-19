"""Offline command discovery through a fictional CLI transport."""

import base64
import io
import json
import sys
from contextlib import contextmanager
from hashlib import sha256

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
    for command in ("report","portfolio","sale","export","worksheet set","worksheet remove"):
        manual=help_text("Practice","property",*command.split())
        assert "--year" in manual and "property list" in manual and "minor units" in manual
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
    operations = plugin_document("property")["operations"]
    schemas = {row["name"]:row["input"] for row in operations if row["kind"].startswith("feature-")}
    files = {row["name"]:row["input"] for row in operations if row["kind"] == "local"}
    calls = []

    pdf = example_pdf()
    def respond(request):
        if request.url.path.endswith("/property/evidence"):
            if request.method == "GET":
                validate_value(files["document_download"], dict(request.url.params))
                document = dict(documentId="document", size=len(pdf), digest=sha256(pdf).hexdigest())
                if request.url.params["documentId"] == "invalid":
                    document["digest"] = "other"
                return httpx.Response(200,json={"budgetId":"test","revision":"rev",
                    "data":{"document":document,"pdf":base64.b64encode(pdf).decode()}})
            upload = json.loads(base64.b64decode(request.headers["X-WHAB-Property"]))
            validate_value(files["document_upload"], upload)
            fields = upload["parameters"]
            assert request.content == pdf
            fields["digest"] = sha256(pdf).hexdigest()
            validate_value(schemas["document_attach"],fields)
            calls.append(("document_attach",fields))
            return httpx.Response(200,json={"budgetId":"test","revision":"rev","data":{}})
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
    identity = ["maple","--account-id","house"]
    write = [*identity,*guard]
    run("activity",*identity)
    run("candidates",*identity,"--category","Costs","--address","--tag","Maple","--memo","River")
    run("mortgage","set",*write,"--clear")
    run("mortgage","set",*write,"--mortgage-id","loan")
    run("project","set",*write,"--name","Roof","--date","2024-01-01","--kind","repair")
    run("project","remove",*write,"--project-id","roof")
    run("disbursement","set",*write,"--kind","county-tax","--amount","200","--date","2024-01-01",
        "--source","Statement","--period","2024","--reference","A","--payee","County")
    run("disbursement","remove",*write,"--disbursement-id","tax")
    payment = ["payment","set",*write,"--transaction-id","one","--line","principal=12","--line","interest=5:April","--amount","17"]
    run(*payment,"--dry-run")
    assert "confirm" in run(*payment,fail=True)["error"]
    run(*payment,"--confirm","a"*64)
    run("payment","remove",*write,"--payment-id","payment")
    run("document","list",*identity)
    attachment = ["document","attach",*write,"--target","payment","--target-id","one","--kind","mortgage","--file"]
    path = tmp_path/"practice.pdf"
    assert "open" in run(*attachment,str(path),fail=True)["error"]
    path.write_bytes(b"fake")
    assert "PDF" in run(*attachment,str(path),fail=True)["error"]
    path.write_bytes(pdf)
    run(*attachment,str(path))
    monkeypatch.setattr(sys,"stdin",io.TextIOWrapper(io.BytesIO(pdf)))
    run(*attachment,"-")
    dest = tmp_path/"copy.pdf"
    get = ["document","download",*identity,"--output",str(dest),"--document-id"]
    assert "Invalid" in run(*get,"invalid",fail=True)["error"]
    run(*get,"document")
    assert dest.read_bytes()==pdf and dest.stat().st_mode & 0o777 == 0o600
    assert "writable" in run(*get,"document",fail=True)["error"]
    run("document","unlink",*write,"--document-id","document")
    for explicit in ([], ["BUDGET"]):
        def annual(*argv, fail=False):
            status=console.main(["--home",str(tmp_path),"--environment","sandbox",*explicit,"Practice","property",*argv])
            assert status == int(fail)
            captured=capsys.readouterr()
            return json.loads(captured.err if fail else captured.out)
        for flags in (["--year","2025"],["--year=2025"]):
            annual("report", *identity, *flags)
            annual("portfolio", *flags)
            annual("sale", *identity, *flags, "--price=30000000", "--sale-date", "2025-06-01", "--relief", "none")
            annual("export", "--portfolio", *flags)
            assert calls[-1] == ("export", {"portfolio":True, "year":2025})
            for account in (["--account-id=house"], ["--account-id", "house"]):
                annual("export", "maple", *account, *flags)
                assert calls[-1] == ("export", {"propertyId":"maple", "accountId":"house", "year":2025})
            before = len(calls)
            for invalid in (["maple"], ["--portfolio", "--account-id=house"],
                            ["--portfolio", "--account-id="], ["--portfolio", "--account-id", ""],
                            ["", "--account-id=house"], ["  ", "--account-id", "house"],
                            ["maple", "--account-id="], ["maple", "--account-id", "  "]):
                assert "account-id" in annual("export", *invalid, *flags, fail=True)["error"]
            assert len(calls) == before
            annual("worksheet","set", *write, *flags, "--source","Review","--no-improvements","--land=10000","--dry-run")
            assert calls[-1][1]["parameters"]["improvements"] == []
            annual("worksheet","set", *write, *flags, "--source=Review", "--improvement", "roof","--improvement=boiler",
                   "--gain-rate=1500", "--rental-income", "90000", "--filing-status", "single")
            assert calls[-1][1]["improvements"] == ["roof", "boiler"]
            annual("worksheet","remove", *write, *flags)
        for invalid in ([], ["maple","--portfolio"], ["--portfolio","maple"], ["--portfolio=true"], ["--portfo"]):
            with pytest.raises(SystemExit) as rejected:
                annual("export",*invalid,"--year=2025")
            assert rejected.value.code == 2 and "error" in json.loads(capsys.readouterr().err)
    assert {action for action, _ in calls} == set(schemas)


def test_file_failure_and_invalid_lines(tmp_path,monkeypatch):
    import argparse
    from types import SimpleNamespace

    from whab_plugin_cli import property_activity as activity

    with pytest.raises(argparse.ArgumentTypeError):
        activity.component("unknown=3")
    with pytest.raises(argparse.ArgumentTypeError):
        activity.component("interest=0")
    class Broken(io.BytesIO):
        def write(self, data):
            raise OSError()
    raw=example_pdf()
    result={"budgetId":"test", "revision":"rev","data":{"document":{
        "documentId":"one","size":len(raw),"digest":sha256(raw).hexdigest()},"pdf":base64.b64encode(raw).decode()}}
    monkeypatch.setattr(activity,"open",lambda *args,**kwargs:Broken(),raising=False)
    with pytest.raises(ValueError,match="writable"):
        activity.download(None,"test","",SimpleNamespace(output=tmp_path/"copy",documentId="one"),{},
                          lambda *args,**kwargs:result,ValueError)


def example_pdf(*, large=False):
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    if large:
        writer.add_metadata({"/Subject": "Fictional " * 22000})
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


@pytest.mark.parametrize("explicit", [False, True])
def test_checked_pdf_stream_only_after_complete_verification(tmp_path, monkeypatch, explicit):
    raw = example_pdf(large=True)
    assert len(raw)>2*65536
    out, err = io.BytesIO(), io.StringIO()

    class Chunks(httpx.SyncByteStream):
        def __init__(self, data):
            self.payload = json.dumps(data).encode()

        def __iter__(self):
            for offset in range(0,len(self.payload),8191):
                assert out.getvalue()==b""
                yield self.payload[offset:offset+8191]

    def respond(request):
        if request.url.path.endswith("/budgets"):
            return httpx.Response(200,json={"budgets":[{"name":"Practice","id":"practice-id"}]})
        assert request.url.path=="/budgets/practice-id/api/local/v1/property/evidence"
        selected=request.url.params["documentId"]
        if selected=="denied":
            return httpx.Response(403,json={"error":"Permission denied"})
        content=b"%PDF-unreadable" if selected=="broken" else raw
        metadata={"documentId":selected,"size":len(content),"digest":sha256(content).hexdigest()}
        if selected=="mismatch":
            metadata["size"]+=1
        return httpx.Response(200,stream=Chunks({"revision":"observed","budgetId":"practice-id",
            "data":{"pdf":base64.b64encode(content).decode(),"document":metadata}}))

    @contextmanager
    def local(*args,**kwargs):
        with httpx.Client(transport=httpx.MockTransport(respond),base_url="https://example.test") as client:
            yield client

    monkeypatch.setattr(console,"local_connection",local)
    monkeypatch.setattr(sys,"stderr",err)
    output=io.TextIOWrapper(out,write_through=True)
    monkeypatch.setattr(sys,"stdout",output)
    def run(identifier):
        args = ["BUDGET","practice-id"] if explicit else ["Practice"]
        return console.main(["--home",str(tmp_path),"--environment","sandbox",*args,
            "property","document","download","maple","--account-id","house","--document-id",identifier,"--output","-"])

    for identifier in ("denied","mismatch","broken"):
        assert run(identifier)==1 and out.getvalue()==b""
        assert "error" in json.loads(err.getvalue())
        err.seek(0)
        err.truncate()
    monkeypatch.setattr(output,"isatty",lambda:True)
    assert run("verified")==1 and "terminal" in err.getvalue() and out.getvalue()==b""
    err.seek(0)
    err.truncate()
    monkeypatch.setattr(output,"isatty",lambda:False)
    assert run("verified")==0 and out.getvalue()==raw and not err.getvalue()
    assert not (tmp_path/"-").exists()
    out.seek(0)
    out.truncate()
    monkeypatch.setattr(out,"write",lambda data:0)
    assert run("verified")==1 and "Incomplete" in err.getvalue() and not out.getvalue()
