"""Rollen & Rechte: Zugriff auf Home Assistant je Rolle wirklich begrenzen."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from . import api
from .const import DOMAIN, NAME, SEITE, VERSION
from .verwaltung import Verwaltung

PLATTFORMEN = [Platform.BINARY_SENSOR, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_URL = f"/{DOMAIN}_oberflaeche"
_BENUTZER = vol.Schema({vol.Required("benutzer"): cv.string})

type RollenEintrag = ConfigEntry[Verwaltung]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Schnittstelle, Aktionen und Seite einmalig anmelden."""
    api.anmelden(hass)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(_URL, str(Path(__file__).parent / "oberflaeche"), False)]
    )

    def verwaltung() -> Verwaltung:
        for eintrag in hass.config_entries.async_loaded_entries(DOMAIN):
            return eintrag.runtime_data
        raise HomeAssistantError("Rollen & Rechte ist nicht eingerichtet")

    async def finde(call: ServiceCall) -> str:
        gesucht = call.data["benutzer"].strip()
        for person in await hass.auth.async_get_users():
            if person.id == gesucht or (person.name or "").strip().lower() == gesucht.lower():
                return person.id
        raise HomeAssistantError(f"Benutzer „{gesucht}“ gibt es nicht")

    async def sperren(call: ServiceCall) -> None:
        await verwaltung().benutzer_sperren(await finde(call), True)

    async def entsperren(call: ServiceCall) -> None:
        await verwaltung().benutzer_sperren(await finde(call), False)

    async def probelauf(call: ServiceCall) -> None:
        await verwaltung().alle_in_probelauf()

    async_register_admin_service(hass, DOMAIN, "benutzer_sperren", sperren, _BENUTZER)
    async_register_admin_service(hass, DOMAIN, "benutzer_entsperren", entsperren, _BENUTZER)
    async_register_admin_service(hass, DOMAIN, "alle_in_probelauf", probelauf)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RollenEintrag) -> bool:
    """Schutz einschalten."""
    entry.runtime_data = Verwaltung(hass)
    await entry.runtime_data.starten()
    await hass.config_entries.async_forward_entry_setups(entry, PLATTFORMEN)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=SEITE,
        webcomponent_name="rollen-rechte-seite",
        sidebar_title=NAME,
        sidebar_icon="mdi:shield-account",
        module_url=f"{_URL}/seite.js?v={VERSION}",
        require_admin=True,
        # Die Seite hält den Rand unter Status- und Navigationsleiste selbst frei,
        # sonst liegen angeheftete Leisten in der Android-App hinter den Systemknöpfen.
        handle_safe_area=True,
        config={},
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RollenEintrag) -> bool:
    """Schutz anhalten; die Gruppenrechte in HA bleiben bestehen."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATTFORMEN):
        return False
    frontend.async_remove_panel(hass, SEITE)
    await entry.runtime_data.beenden()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: RollenEintrag) -> None:
    """Alle Benutzer bekommen ihre alten Rechte zurück."""
    await Verwaltung(hass).entfernen()
