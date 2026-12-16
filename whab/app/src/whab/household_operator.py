"""Same-user operator for manual invitations and browser-bound approvals."""

import io
import json
import os
import re
import ssl
import sys

import httpx

from whab.hosting import read_endpoint, runtime_directory
from whab.web.navigation import budget_key


def _choose(terminal, prompt, choices):
    for index, label in enumerate(choices, 1):
        print(f"  {index}. {label}", file=terminal)
    index = int(_ask(terminal, prompt))
    if not 1 <= index <= len(choices):
        raise ValueError
    return index - 1


def _ask(terminal, prompt):
    print(prompt, end=" ", file=terminal, flush=True)
    answer = terminal.readline()
    if not answer:
        raise ValueError
    return answer.strip()


def _label(name):
    # Never let saved names send control sequences to the operator's terminal.
    return "".join(c if c.isprintable() else "?" for c in name)


def _operate(client, terminal, action):
    catalog = client.get("/api/local/v1/budgets").raise_for_status().json()["budgets"]
    (startup,) = [row["id"] for row in catalog if row["active"]]
    path = f"/budgets/{budget_key(startup)}/api/household-access"
    people = client.get(path).raise_for_status().json()
    if action == "check":
        print("Ready. Private terminal, authenticated local host and household People are available. No invitation issued.", file=terminal)
        return

    # A staged check can probe earlier People support. Never issue a legacy
    # broad invitation if the serving host has not switched to one-key scope.
    if people.get("policy") != "single-budget":
        raise ValueError
    rows = people["budgets"]
    labels = {
        row["id"]: _label(row["name"]) + (" (startup)" if row["id"] == startup else "")
        for row in rows
    }
    if action.startswith("recover") or action == "remove-key":
        existing = [
            p for p in people["people"]
            if action == "remove-key" or (p["role"] == "owner") == action.endswith("-owner")
        ]
        if not existing:
            print("No matching budget key.", file=terminal)
            return
        selected = _choose(terminal, "Which key?", [
            f"{_label(p['name'])} · {labels.get(p['budgetId'], 'Unavailable')} · {p['role']} · {p['id'][:6]}"
            for p in existing
        ])
        person = existing[selected]
        if action == "remove-key":
            if _ask(terminal, "Remove this key and all its sessions? Type remove to confirm.") == "remove":
                client.post(path + "/remove", json={"id": person["id"]}).raise_for_status()
                print("Key removed.", file=terminal)
            return
        body = {k: person[k] for k in ("name", "budgetId", "role")}
        body["replaceId"] = person["id"]
        print("Verification replaces only this budget passkey and signs out its sessions.", file=terminal)
    else:
        choice = _choose(terminal, "Which single budget?", list(labels.values()))
        budget = rows[choice]["id"]
        if budget == "demo":
            role = "view"
        elif action == "invite-owner":
            role = "owner"
        else:
            role = ("view", "edit")[_choose(terminal, "Member permission?", ["View only", "Can edit"])]
        body = {"name": _ask(terminal, "Name for this key?"), "budgetId": budget, "role": role}
    print(f"Only {labels[body['budgetId']]} · {body['role']}", file=terminal)
    if _ask(terminal, "Issue a one-time invitation in this private, unrecorded terminal? Type yes to continue.") != "yes":
        print("Canceled.", file=terminal)
        return
    result = client.post(path + "/invite", json=body).raise_for_status().json()
    code = result["code"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{32}", code):
        raise ValueError
    # Keep the code off stdout/stderr and out of ordinary terminal scrollback.
    try:
        print("\033[?1049h\033[2J\033[HOne-time setup code (10 minutes)\n", code, file=terminal)
        _ask(terminal, "Use Set up with a code on the household site. Press Enter to hide.")
    finally:
        print("\033[2J\033[H\033[?1049l", end="", file=terminal, flush=True)


def _unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def _approval(client, action):
    """The caller supplies one explicit decision. Never fetch a catalog or output a code."""
    path = "/api/local/v1/household-setup"
    if action == "check-approval":
        response = client.get(path)
        status = "ready"
    else:
        record = sys.stdin.read(4097)
        if len(record) > 4096:
            raise ValueError
        body = json.loads(record, object_pairs_hook=_unique_fields)
        if not isinstance(body, dict) or set(body) not in (
            {"reference", "name", "target", "role"},
            {"reference", "name", "target", "role", "budgetName"},
        ) or not all(isinstance(value, str) for value in body.values()):
            raise ValueError
        response = client.post(path, json=body)
        status = "approved"
    if response.raise_for_status().json() != {"status": status}:
        raise ValueError
    print(status)


def operate(home, environment, action):
    """Never start a host or return a secret to a caller."""
    approval = action in {"check-approval", "approve-request"}
    try:
        if not os.path.isabs(home):
            raise ValueError
        if not approval:
            if action not in {
                "check", "invite-owner", "recover-owner", "invite-member", "recover-member", "remove-key"
            } or not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
                raise ValueError
        endpoint = read_endpoint(runtime_directory(home, environment))
        if not endpoint:
            raise ValueError
        with httpx.Client(
            base_url=endpoint["url"],
            headers={"Authorization": "Bearer " + endpoint["token"], "Origin": endpoint["url"]},
            verify=ssl.create_default_context(cafile=endpoint["ca"]),
            follow_redirects=False, trust_env=False, timeout=10,
        ) as client:
            if approval:
                return _approval(client, action)
            with open("/dev/tty", "r+b", buffering=0) as raw, io.TextIOWrapper(
                raw, encoding="utf-8", line_buffering=True
            ) as terminal:
                _operate(client, terminal, action)
    except (OSError, httpx.HTTPError, KeyError, TypeError, ValueError, KeyboardInterrupt, RecursionError):
        if approval:
            raise ValueError("Setup approval unavailable. Check the local operator and request.") from None
        raise ValueError("Use a private interactive terminal with the running household host, its home and environment. Check your selections and try again.") from None
