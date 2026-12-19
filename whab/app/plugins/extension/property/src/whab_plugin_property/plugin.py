"""Register a feature on the local authority without adding administrative routes."""

from fastapi import APIRouter

from whab.plugins import Capability, FeatureOperations, Interface, Plugin, PluginContract

from .portfolio import Portfolio


def register(context):
    portfolio = Portfolio(context)
    context.service.register_feature("property", FeatureOperations(
        queries=("list", "get", "preview"),
        commands=("create", "edit", "archive", "period_set", "period_remove", "value"),
        query=portfolio.query, command=portfolio.command,
    ))
    return APIRouter()


plugin = Plugin(
    id="property",
    display_name="Properties",
    interface=Interface(factory=register, local_settings=True),
    contract=PluginContract(provides=(Capability("property.portfolio"),), lifecycle="restart"),
)
