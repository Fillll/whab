"""Owner-only storage for the RentCast key and address, outside every budget file."""

import json
import os
import re
import stat
import tempfile
from pathlib import Path

from whab.plugins import StoreError

MAX_BYTES = 64 * 1024
_DAMAGED = "The saved home value details are damaged. Turn off Home value and set it up again."
_UNREADABLE = "The home value details could not be read on this computer."
_UNSAVED = "The home value details could not be saved on this computer."


def _default_root():
    chosen = os.environ.get("HOME_VALUE_DIR")
    return Path(chosen) if chosen else Path.home() / ".config" / "whab" / "home-value"


class PrivateDetails:
    """One small JSON file per budget; never part of a budget, export or log."""

    def __init__(self, budget_id: str, root: Path | None = None):
        if type(budget_id) is not str or re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,199}", budget_id) is None:
            raise StoreError("Home value needs a valid budget.")
        self._root = _default_root() if root is None else Path(root)
        self._path = self._root / f"{budget_id}.json"

    def _refuse_links(self):
        if self._root.is_symlink() or self._path.is_symlink():
            raise StoreError("Home value details can't be kept behind a link. Remove the link and try again.")

    def read(self) -> dict:
        self._refuse_links()
        try:
            descriptor = os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                    raise StoreError(_UNREADABLE)
                raw = source.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return {}
        except OSError:
            raise StoreError(_UNREADABLE) from None
        try:
            values = json.loads(raw) if len(raw) <= MAX_BYTES else None
        except ValueError:
            values = None
        if type(values) is not dict:
            raise StoreError(_DAMAGED)
        return values

    def write(self, values: dict) -> None:
        self._refuse_links()
        temporary = None
        try:
            self._root.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._root.chmod(0o700)
            # mkstemp creates the file readable and writable only by its owner.
            descriptor, temporary = tempfile.mkstemp(prefix=".home-value-", dir=self._root)
            with os.fdopen(descriptor, "w", encoding="utf-8") as target:
                json.dump(values, target)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, self._path)
            temporary = None
        except OSError:
            raise StoreError(_UNSAVED) from None
        finally:
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)

    def clear(self) -> None:
        self._refuse_links()
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            raise StoreError("The home value details could not be removed from this computer.") from None
