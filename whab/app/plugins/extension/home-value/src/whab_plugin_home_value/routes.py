"""Local settings transport. The key is accepted here and never returned."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from whab.plugins import StoreError

from .private import PrivateDetails
from .valuation import HomeValue

_DEMO = {
    "enabled": False, "account": None, "accounts": [], "address": "", "hasKey": False, "value": None, "low": None,
    "high": None, "lookedUpOn": None, "enteredOn": None, "pending": None, "lookupsThisMonth": 0, "lookupLimit": 10,
    "lookupFailure": None, "changed": False,
}


class SettingsRequest(BaseModel):
    # A refused request must not echo the key or address back in its error.
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    workspace: Literal["personal", "demo"]
    action: Literal[
        "status", "configure", "update", "refresh-due", "confirm", "discard", "enter-value", "turn-off",
    ]
    accountId: str | None = Field(default=None, max_length=200)
    accountName: str | None = Field(default=None, max_length=200)
    address: str = Field(default="", max_length=300, repr=False)
    apiKey: str | None = Field(default=None, max_length=200, repr=False)
    value: int | None = None


def router(context):
    routes = APIRouter()
    # One instance per budget, so simultaneous clicks share its lookup lock.
    home = context.budget and HomeValue(context.service, context.budget, PrivateDetails(context.budget_id))

    @routes.post("/api/plugin-settings/home-value")
    def settings(body: SettingsRequest):
        if body.workspace == "demo":
            if body.action != "status":
                raise StoreError("Home value isn't available in the sample budget.")
            return _DEMO
        if home is None:
            raise StoreError("Home value needs a local budget. Turn it on where the budget is kept.")
        if body.action == "configure":
            return home.configure(body.accountId, body.accountName, body.address, body.apiKey)
        if body.action == "enter-value":
            return home.enter(body.value)
        if body.action == "confirm":
            return home.confirm(body.value)
        return {
            "status": home.status, "update": home.update, "refresh-due": home.refresh_due,
            "discard": home.discard, "turn-off": home.turn_off,
        }[body.action]()

    return routes
