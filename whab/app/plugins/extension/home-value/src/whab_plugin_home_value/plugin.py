"""Home value: an opt-in lookup that keeps one tracking account current."""

from whab.plugins import Interface, Plugin, PluginContract

from .routes import router

plugin = Plugin(
    id="home-value",
    display_name="Home value",
    interface=Interface(factory=router, local_settings=True),
    contract=PluginContract(lifecycle="restart"),
)
