"""Portable budget currency and visual-interface sidebar preferences."""

import json
from threading import RLock
from typing import Literal

from fastapi import APIRouter, Path
from pydantic import BaseModel, ConfigDict, Field, field_validator

from whab.domain.errors import StoreError
from whab.domain.money import currency_code
from whab.web.schemas import Workspace


class CurrencyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    defaultCurrency: str

    @field_validator("defaultCurrency")
    @classmethod
    def valid_currency(cls, value):
        return currency_code(value)


class ThemeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    workspace: Workspace
    theme: Literal["browser", "light", "dark"]


class PreferencesBody(CurrencyBody):
    workspace: Workspace


class SavedPreferences(PreferencesBody):
    hiddenAccountIds: list[str] = Field(default_factory=list, max_length=10000)

    @field_validator("hiddenAccountIds")
    @classmethod
    def valid_accounts(cls, value):
        if any(not identifier or len(identifier) > 200 for identifier in value):
            raise ValueError("Invalid account identifier.")
        return sorted(set(value))


class SidebarAccountBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    workspace: Workspace
    visible: bool


class UIPreferences:
    def __init__(self, context, *, currency_context=None):
        self.context = context
        self.currency_context = currency_context or context
        self._lock = RLock()

    def currency(self, workspace):
        name = f"view-preferences-{workspace}.json"
        context = self.currency_context()
        raw = context.read_file(name) if context is not None else None
        if raw is None and self.currency_context is not self.context:
            # Earlier hosts kept a separate preference for each selected UI.
            legacy = self.context()
            raw = legacy.read_file(name) if legacy is not None else None
        try:
            return CurrencyBody(**(json.loads(raw) if raw is not None else {"defaultCurrency": "USD"})).defaultCurrency
        except (ValueError, TypeError):
            raise StoreError("The budget's visual preferences could not be read.") from None

    def set_currency(self, workspace, currency):
        with self._lock:
            self.currency_context(writable=True).write_file(
                f"view-preferences-{workspace}.json", CurrencyBody(defaultCurrency=currency).model_dump_json().encode())
            return self.currency(workspace)

    def theme(self, workspace):
        context = self.currency_context()
        raw = context.read_file(f"theme-{workspace}.json") if context is not None else None
        try:
            return ThemeBody(workspace=workspace, theme=json.loads(raw) if raw is not None else "browser").theme
        except (ValueError, TypeError):
            raise StoreError("The saved budget theme could not be read.") from None

    def set_theme(self, body):
        with self._lock:
            self.currency_context(writable=True).write_file(f"theme-{body.workspace}.json", json.dumps(body.theme).encode())
            return {"theme": self.theme(body.workspace)}

    def read(self, workspace):
        currency = self.currency(workspace)
        context = self.context()
        hidden = context.read_file(f"sidebar-accounts-{workspace}.json") if context is not None else None
        try:
            value = SavedPreferences(workspace=workspace, defaultCurrency=currency,
                                    hiddenAccountIds=json.loads(hidden) if hidden is not None else []).model_dump(exclude={"workspace"})
        except (ValueError, TypeError):
            raise StoreError("The budget's visual preferences could not be read.") from None
        theme = self.theme(workspace)
        if theme != "browser":
            value["theme"] = theme
        return value

    def write(self, body):
        with self._lock:
            value = self.read(body.workspace)
            return {**value, "defaultCurrency": self.set_currency(body.workspace, body.defaultCurrency)}

    def sidebar(self, account_id, body):
        with self._lock:
            value = self.read(body.workspace)
            hidden = set(value["hiddenAccountIds"])
            if body.visible:
                hidden.discard(account_id)
            else:
                hidden.add(account_id)
            if len(hidden) > 10000:
                raise StoreError("Too many hidden accounts.")
            value["hiddenAccountIds"] = sorted(hidden)
            self.context(writable=True).write_file(f"sidebar-accounts-{body.workspace}.json", json.dumps(value["hiddenAccountIds"]).encode())
            return value

    def router(self):
        router = APIRouter()

        @router.get("/api/ui/preferences")
        def read(workspace: Workspace):
            return self.read(workspace)

        @router.get("/api/ui/preferences/theme")
        def read_theme(workspace: Workspace):
            return {"theme": self.theme(workspace)}

        @router.put("/api/ui/preferences/theme")
        def write_theme(body: ThemeBody):
            return self.set_theme(body)

        @router.put("/api/ui/preferences")
        def write(body: PreferencesBody):
            return self.write(body)

        @router.patch("/api/ui/preferences/accounts/{account_id}")
        def sidebar(body: SidebarAccountBody, account_id: str = Path(min_length=1, max_length=200)):
            return self.sidebar(account_id, body)

        return router
