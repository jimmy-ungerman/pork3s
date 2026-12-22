"""Config flow for Protect Close-up. There is nothing to configure."""

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import DOMAIN


class ProtectCloseupConfigFlow(ConfigFlow, domain=DOMAIN):
    """Create the single entry that loads the integration."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the entry without asking for input."""
        return self.async_create_entry(title="Protect Close-up", data={})
