"""Zeigt, ob der Schutz an allen Stellen sitzt."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant

from .const import MODUS_AKTIV
from .entitaet import RollenEntitaet


async def async_setup_entry(hass: HomeAssistant, entry: Any, async_add_entities: Any) -> None:
    """Sensor anlegen."""
    async_add_entities([SchutzAktiv(entry.runtime_data, "schutz")])


class SchutzAktiv(RollenEntitaet, BinarySensorEntity):
    """An = alle Schutzschichten sind eingehängt."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:shield-check"

    @property
    def is_on(self) -> bool:
        """Ergebnis des letzten Selbsttests."""
        return not self._verwaltung.waechter.probleme

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Einzelheiten."""
        rollen = self._verwaltung.rollen.values()
        return {
            "probleme": self._verwaltung.waechter.probleme,
            "rollen_aktiv": sorted(r["name"] for r in rollen if r["modus"] == MODUS_AKTIV),
            "rollen_probelauf": sorted(r["name"] for r in rollen if r["modus"] != MODUS_AKTIV),
            "gesperrte_konten": len(self._verwaltung.gesperrt),
        }
