"""The household has three manual operations, never a plugin settings dispatcher."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, field_validator

from whab.domain.errors import StoreError
from whab.domain.money import currency_code
from whab.web.schemas import Body, Id, valid_month


class Report(Body):
    month: str
    currency: str

    _month = field_validator("month")(valid_month)
    _currency = field_validator("currency")(currency_code)


class Insight(Report):
    preview: bool = False
    filters: dict[Literal["category", "payee", "account", "cadence"], list[str]] = Field(default_factory=dict)
    tags: dict[Literal["tag", "exclude_tag", "untagged"], list[str]] = Field(default_factory=dict)


class Label(Body):
    requestId: Id
    revision: Id
    transactionId: Id
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    isSubscription: bool
    cadence: Literal["monthly", "annual", "quarterly", "weekly", "unknown"]


def manual_subscriptions(service):
    # Registration is restart-scoped. Older or disabled plugins have no household routes.
    try:
        feature = service.feature_adapter("subscriptions")
    except StoreError:
        return None
    if not callable(getattr(feature, "subscription_insight", None)):
        return None
    router = APIRouter(prefix="/api/subscriptions")

    @router.post("/insight")
    def insight(body: Insight):
        return feature.subscription_insight("personal", **body.model_dump())

    @router.post("/report")
    def report(body: Report):
        return service.query("feature", "personal", parameters={
            "pluginId": "subscriptions", "action": "report", "parameters": body.model_dump(),
        })

    @router.post("/label")
    def label(body: Label):
        return service.command("feature", "personal", {
            "pluginId": "subscriptions", "action": "set_label",
            "parameters": body.model_dump(exclude={"requestId", "revision"}),
        }, request_id=body.requestId, expected_revision=body.revision)

    return router
