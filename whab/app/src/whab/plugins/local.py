"""Public CLI adapter for authenticated device-local host operations."""

from whab.hosting import local_connection as local_connection
from whab.household_operator import operate as household_access

__all__ = ["household_access", "local_connection"]
