"""The key and address stay in one owner-only file per budget on this computer."""

import os
import stat

import pytest
from whab_plugin_home_value.private import PrivateDetails

from whab.plugins import StoreError

DETAILS = {"address": "12 Example St, Springfield, IL 62701", "key": "fictional-key", "lookups": {"2026-12": 2}}


@pytest.fixture
def root(tmp_path):
    return tmp_path / "config" / "home-value"


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_round_trip_is_readable_only_by_the_owner(root):
    details = PrivateDetails("budget-1", root)
    assert details.read() == {}
    details.write(DETAILS)
    assert PrivateDetails("budget-1", root).read() == DETAILS
    assert mode(root) == 0o700 and mode(root / "budget-1.json") == 0o600


def test_budgets_are_separate_and_clear_is_repeatable(root):
    first, second = PrivateDetails("budget-1", root), PrivateDetails("budget-2", root)
    first.write(DETAILS)
    assert second.read() == {}
    second.write({"key": "other"})
    first.clear()
    first.clear()
    assert first.read() == {} and second.read() == {"key": "other"}


def test_an_existing_open_directory_is_tightened(root):
    root.mkdir(parents=True, mode=0o755)
    root.chmod(0o755)
    PrivateDetails("budget-1", root).write(DETAILS)
    assert mode(root) == 0o700


@pytest.mark.parametrize("identifier", ["", "..", "a/b", "../escape", "a\\b", ".hidden", "x" * 201, None])
def test_unsafe_budget_ids_are_refused(root, identifier):
    with pytest.raises(StoreError, match="budget"):
        PrivateDetails(identifier, root)


@pytest.mark.parametrize("raw", [b"{", b"[]", b"\xff", b"x" * (64 * 1024 + 1)])
def test_damaged_details_are_reported_without_their_contents(root, raw):
    root.mkdir(parents=True)
    (root / "budget-1.json").write_bytes(raw)
    with pytest.raises(StoreError, match="^The saved home value details are damaged. Turn off Home value and set it up again.$"):
        PrivateDetails("budget-1", root).read()


@pytest.mark.parametrize("linked", ["root", "file"])
@pytest.mark.parametrize("action", ["read", "write", "clear"])
def test_links_are_never_followed(root, tmp_path, linked, action):
    elsewhere = tmp_path / "elsewhere"
    if linked == "root":
        elsewhere.mkdir()
        root.parent.mkdir(parents=True)
        root.symlink_to(elsewhere, target_is_directory=True)
    else:
        elsewhere.write_text("{}")
        root.mkdir(parents=True)
        (root / "budget-1.json").symlink_to(elsewhere)
    details = PrivateDetails("budget-1", root)
    with pytest.raises(StoreError, match="link"):
        details.write(DETAILS) if action == "write" else getattr(details, action)()
    assert not any(elsewhere.iterdir()) if linked == "root" else elsewhere.read_text() == "{}"


def test_a_failed_write_keeps_the_old_details(root, monkeypatch):
    details = PrivateDetails("budget-1", root)
    details.write(DETAILS)

    def fail(*args):
        raise OSError("SECRET-PATH")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(StoreError, match="^The home value details could not be saved on this computer.$"):
        details.write({"key": "new"})
    monkeypatch.undo()
    assert details.read() == DETAILS
    assert [path.name for path in root.iterdir()] == ["budget-1.json"]


def test_unreadable_details_are_reported(root, monkeypatch):
    details = PrivateDetails("budget-1", root)
    (root / "budget-1.json").mkdir(parents=True)
    for action in (details.read, details.clear):
        with pytest.raises(StoreError, match="^The home value details could not be"):
            action()


def test_default_location(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME_VALUE_DIR", str(tmp_path / "chosen"))
    PrivateDetails("budget-1").write(DETAILS)
    assert (tmp_path / "chosen" / "budget-1.json").is_file()
    monkeypatch.delenv("HOME_VALUE_DIR")
    monkeypatch.setenv("HOME", str(tmp_path))
    PrivateDetails("budget-1").write(DETAILS)
    assert (tmp_path / ".config" / "whab" / "home-value" / "budget-1.json").is_file()
