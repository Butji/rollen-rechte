"""Einrichtung über die Oberfläche."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, NAME


class RollenRechteFlow(ConfigFlow, domain=DOMAIN):
    """Es gibt nichts abzufragen, Rollen entstehen auf der eigenen Seite."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Einmal bestätigen."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title=NAME, data={})
