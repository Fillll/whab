"""Fixed diagnostics for rejected plugin controls; never echo server records."""

import json


class PluginSelectionError(ValueError):
    """An authored plugin-management rejection safe for the terminal."""


def selection_error(raw):
    try:
        body = json.loads(raw)
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    if code == "management_tool":
        return "CLI is an installed management tool and cannot be enabled or disabled for a budget."
    if code == "required_plugin":
        return "This budget's primary storage is required and cannot be disabled. Change storage through its settings."
    messages = {
        "already_installed": "This plugin and its dependencies are already installed. Inspect plugin status or enable it for the budget.",
        "stale_installation": "The review expired or the environment changed. Check plugin catalog and review again.",
        "invalid_artifact": "The prepared packages could not be verified. Review the installation again.",
        "installation_failed": "Package preparation or installation failed. Check the network, compatibility and host permissions.",
        "installation_unconfirmed": "Installation could not be confirmed. Inspect plugin catalog before retrying.",
        "installed_version_conflict": "An installed dependency differs from the catalog. Update WHAB and review again.",
        "plugin_dependency": "A compatible required plugin is unavailable. Review the marketplace dependencies.",
    }
    return messages.get(code) if isinstance(code, str) else None
