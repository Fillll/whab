"""Register a feature on the local authority without adding administrative routes."""

from fastapi import APIRouter

from whab.plugins import Capability, FeatureOperations, Interface, Plugin, PluginContract

from .evidence import Evidence
from .portfolio import Portfolio


def register(context):
    portfolio = Portfolio(context)
    files = Evidence(portfolio)
    context.service.register_feature("property", FeatureOperations(
        queries=("list", "get", "preview", "activity", "candidates", "documents",
                 "report", "portfolio", "export", "sale"),
        commands=("create", "edit", "archive", "period_set", "period_remove", "value",
                  "mortgage_set", "payment_set", "payment_remove", "project_set", "project_remove",
                  "disbursement_set", "disbursement_remove", "document_attach", "document_unlink",
                  "worksheet_set", "worksheet_remove"),
        query=portfolio.query, command=portfolio.command, adapter={"upload": files.upload, "download": files.download, "annual": True},
    ))
    return APIRouter()


plugin = Plugin(
    id="property",
    display_name="Properties",
    interface=Interface(factory=register, local_settings=True),
    contract=PluginContract(provides=(Capability("property.portfolio"),), lifecycle="restart"),
)
