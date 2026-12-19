"""Exercise the JSON reader shown in the console walkthrough."""

import json
import shlex
import subprocess
import sys
from pathlib import Path


def test_guide_extracts_ids_from_objects_and_lists():
    guide = (Path(__file__).parents[1] / "README.md").read_text()
    helper = guide.split("field() { ", 1)[1].split("; }", 1)[0]
    executable, flag, script, argument = shlex.split(helper)
    assert (executable, flag, argument) == (".venv/bin/python", "-c", "$1")
    data = {"revision": "rev", "data": {
        "matches": [{"transactionId": "posting"}],
        "property": {"payments": [{"paymentId": "payment"}]},
        "documents": [{"documentId": "file"}],
        "review": {"confirm": "review-code"},
    }}
    for path, expected in (
        ("revision", "rev"),
        ("data.matches.0.transactionId", "posting"),
        ("data.property.payments.0.paymentId", "payment"),
        ("data.documents.0.documentId", "file"),
        ("data.review.confirm", "review-code"),
    ):
        assert f"field {path}" in guide
        result = subprocess.run([sys.executable, flag, script, path], input=json.dumps(data),
                                capture_output=True, text=True, check=True)
        assert result.stdout.strip() == expected
