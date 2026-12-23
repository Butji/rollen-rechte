"""Zählt abgelehnte Zugriffe."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant

from .entitaet import RollenEntitaet


async def async_setup_entry(hass: HomeAssistant, entry: Any, async_add_entities: Any) -> None:
    """Sensor anlegen."""
    async_add_entities([Abgelehnt(entry.runtime_data, "abgelehnt")])


class Abgelehnt(RollenEntitaet, SensorEntity):
    """Seit dem Neustart wirklich abgelehnte Zugriffe."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:shield-off"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        """Anzahl."""
        return sum(e["anzahl"] for e in self._verwaltung.waechter.protokoll if e["gesperrt"])

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Der letzte Fall, für Benachrichtigungen."""
        letzter = next((e for e in self._verwaltung.waechter.protokoll if e["gesperrt"]), None)
        if letzter is None:
            return {}
        return {
            "benutzer": letzter["benutzer"],
            "was": letzter["was"],
            "grund": letzter["grund"],
            "netz": letzter["netz"],
        }
