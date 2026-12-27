"""WebSocket-Schnittstelle der Verwaltungsseite, nur für Administratoren."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    BEDIENEN,
    DOMAIN,
    GEPRUEFT_MIT,
    IMMER_SEITEN,
    LESEN,
    MODUS_AKTIV,
    MODUS_TEST,
    NETZE,
    SEITE,
    SIGNAL_NEU,
    SPERREN,
)
from .gruppen import einschraenkbar
from .verwaltung import Verwaltung

_TEXTE = [vol.All(str, vol.Strip, vol.Length(min=1, max=255))]
_ROLLE = vol.Schema(
    {
        vol.Optional("name"): vol.All(str, vol.Length(max=80)),
        vol.Optional("beschreibung"): vol.All(str, vol.Length(max=500)),
        vol.Optional("icon"): str,
        vol.Optional("gruppe"): vol.Any(None, str),
        vol.Optional("modus"): vol.In([MODUS_TEST, MODUS_AKTIV]),
        vol.Optional("benutzer"): [str],
        vol.Optional("dashboards"): {str: vol.Any(True, [str])},
        vol.Optional("startseite"): vol.Any(None, str),
        vol.Optional("ziele"): [
            {
                vol.Required("art"): vol.In(["entity_id", "device_id", "area_id", "floor_id", "label_id"]),
                vol.Required("id"): str,
                vol.Required("recht"): vol.In([LESEN, BEDIENEN]),
            }
        ],
        vol.Optional("ausnahmen"): {str: vol.In([LESEN, BEDIENEN, SPERREN])},
        vol.Optional("aktionen"): _TEXTE,
        vol.Optional("aktionen_gesperrt"): _TEXTE,
        vol.Optional("befehle"): _TEXTE,
        vol.Optional("http"): _TEXTE,
        vol.Optional("medien"): _TEXTE,
        vol.Optional("seiten"): [str],
        vol.Optional("netze"): [vol.In(NETZE)],
        vol.Optional("glocke"): bool,
    }
)


def _befehl(
    schema: dict[Any, Any],
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., None]]:
    """Befehl mit Administratorprüfung und einheitlicher Fehlerausgabe."""

    def huelle(func: Callable[..., Awaitable[Any]]) -> Callable[..., None]:
        @wraps(func)
        async def ausfuehren(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
            for eintrag in hass.config_entries.async_loaded_entries(DOMAIN):
                try:
                    ergebnis = await func(hass, eintrag.runtime_data, msg)
                except HomeAssistantError as err:
                    connection.send_error(msg["id"], "fehler", str(err))
                else:
                    connection.send_result(msg["id"], ergebnis)
                return
            connection.send_error(msg["id"], "nicht_eingerichtet", "Rollen & Rechte ist nicht geladen")

        return websocket_api.websocket_command(schema)(
            websocket_api.require_admin(websocket_api.async_response(ausfuehren))
        )

    return huelle


@_befehl({vol.Required("type"): f"{DOMAIN}/uebersicht"})
async def ws_uebersicht(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> dict[str, Any]:
    """Alles für die Startansicht."""
    dashboards = await v.analyse.uebersicht()
    dashboard_pfade = {d["pfad"] for d in dashboards}
    seiten = []
    for pfad, seite in hass.data.get("frontend_panels", {}).items():
        if pfad in dashboard_pfade or pfad in IMMER_SEITEN or pfad in (SEITE, "lovelace", "app"):
            continue
        if seite.require_admin or pfad.startswith("_"):
            continue
        seiten.append({"pfad": pfad, "titel": seite.sidebar_title or pfad, "icon": seite.sidebar_icon})
    benutzer = [
        {
            "id": b.id,
            "name": b.name or b.id,
            "admin": b.is_admin,
            "besitzer": b.is_owner,
            "aktiv": b.is_active,
            "nur_lokal": b.local_only,
            "einschraenkbar": einschraenkbar(b),
            "gesperrt": b.id in v.gesperrt,
            "rollen": [rid for rid, r in v.rollen.items() if b.id in r["benutzer"]],
            "zuletzt": max(
                (t.last_used_at.timestamp() for t in b.refresh_tokens.values() if t.last_used_at),
                default=None,
            ),
        }
        for b in await hass.auth.async_get_users()
        if not b.system_generated
    ]
    return {
        "rollen": [
            {
                "id": rid,
                **rolle,
                "zahlen": _zahlen(v.bedarf.get(rid) or {}),
            }
            for rid, rolle in v.rollen.items()
        ],
        "gruppen": v.rollengruppen,
        "benutzer": sorted(benutzer, key=lambda b: b["name"].lower()),
        "dashboards": dashboards,
        "seiten": seiten,
        "probleme": v.waechter.probleme,
        "ungeprueft": None if HA_VERSION.startswith(f"{GEPRUEFT_MIT}.") else HA_VERSION,
        "geprueft_mit": GEPRUEFT_MIT,
        "stand": v.stand,
        "protokoll": list(v.waechter.protokoll),
        "aenderungen": v.aenderungen[-30:][::-1],
    }


def _zahlen(bedarf: dict[str, Any]) -> dict[str, int]:
    entitaeten = bedarf.get("entitaeten") or {}
    bedienen = sum(1 for e in entitaeten.values() if e["recht"] == BEDIENEN)
    return {
        "bedienen": bedienen,
        "lesen": len(entitaeten) - bedienen,
        "aktionen": len(bedarf.get("aktionen") or {}),
        "hinweise": len(bedarf.get("hinweise") or []),
    }


@_befehl({vol.Required("type"): f"{DOMAIN}/bedarf", vol.Required("rolle"): str})
async def ws_bedarf(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> dict[str, Any]:
    """Ermittelte Rechte einer Rolle."""
    bedarf = dict(v.bedarf.get(msg["rolle"]) or {})
    bedarf.pop("vorlagen", None)
    return bedarf


@_befehl({vol.Required("type"): f"{DOMAIN}/vorschau", vol.Required("daten"): _ROLLE})
async def ws_vorschau(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> dict[str, Any]:
    """Rechte einer Auswahl, bevor sie gespeichert ist."""
    bedarf = await v.vorschau(msg["daten"])
    bedarf.pop("vorlagen", None)
    return bedarf


@_befehl(
    {
        vol.Required("type"): f"{DOMAIN}/rolle_speichern",
        vol.Optional("rolle"): vol.Any(None, str),
        vol.Required("daten"): _ROLLE,
    }
)
async def ws_rolle_speichern(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> dict[str, str]:
    """Rolle anlegen oder ändern."""
    return {"id": await v.rolle_speichern(msg.get("rolle"), msg["daten"])}


@_befehl({vol.Required("type"): f"{DOMAIN}/rolle_loeschen", vol.Required("rolle"): str})
async def ws_rolle_loeschen(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Rolle löschen."""
    await v.rolle_loeschen(msg["rolle"])


@_befehl(
    {
        vol.Required("type"): f"{DOMAIN}/gruppe_speichern",
        vol.Optional("gruppe"): vol.Any(None, str),
        vol.Required("name"): vol.All(str, vol.Length(max=60)),
    }
)
async def ws_gruppe_speichern(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> dict[str, str]:
    """Gruppe der Rollenliste anlegen oder umbenennen."""
    return {"id": v.gruppe_speichern(msg.get("gruppe"), msg["name"])}


@_befehl({vol.Required("type"): f"{DOMAIN}/gruppe_loeschen", vol.Required("gruppe"): str})
async def ws_gruppe_loeschen(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Gruppe löschen; ihre Rollen bleiben."""
    v.gruppe_loeschen(msg["gruppe"])


@_befehl(
    {
        vol.Required("type"): f"{DOMAIN}/ausnahme",
        vol.Required("rolle"): str,
        vol.Required("entity_id"): str,
        vol.Required("recht"): vol.Any(None, vol.In([LESEN, BEDIENEN, SPERREN])),
    }
)
async def ws_ausnahme(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Eine Entität abweichend festlegen."""
    if msg["rolle"] not in v.rollen:
        raise HomeAssistantError("Diese Rolle gibt es nicht mehr")
    await v.ausnahme(msg["rolle"], msg["entity_id"], msg["recht"])


@_befehl(
    {
        vol.Required("type"): f"{DOMAIN}/benutzer_sperren",
        vol.Required("benutzer"): str,
        vol.Required("sperren"): bool,
    }
)
async def ws_benutzer_sperren(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Konto sperren oder freigeben."""
    await v.benutzer_sperren(msg["benutzer"], msg["sperren"])


@_befehl({vol.Required("type"): f"{DOMAIN}/neu_ermitteln"})
async def ws_neu_ermitteln(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Dashboards jetzt neu auslesen."""
    await v.neu_ermitteln()


@_befehl({vol.Required("type"): f"{DOMAIN}/alle_in_probelauf"})
async def ws_probelauf(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Notausgang."""
    await v.alle_in_probelauf()


@_befehl({vol.Required("type"): f"{DOMAIN}/protokoll_leeren"})
async def ws_protokoll_leeren(hass: HomeAssistant, v: Verwaltung, msg: dict[str, Any]) -> None:
    """Protokoll leeren."""
    v.waechter.protokoll.clear()


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/abonnieren"})
@websocket_api.require_admin
@callback
def ws_abonnieren(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
    """Bescheid geben, sobald sich etwas ändert."""

    @callback
    def neu() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_NEU, neu)
    connection.send_result(msg["id"])


@callback
def anmelden(hass: HomeAssistant) -> None:
    """Alle Befehle anmelden."""
    for befehl in (
        ws_uebersicht,
        ws_bedarf,
        ws_vorschau,
        ws_rolle_speichern,
        ws_rolle_loeschen,
        ws_gruppe_speichern,
        ws_gruppe_loeschen,
        ws_ausnahme,
        ws_benutzer_sperren,
        ws_neu_ermitteln,
        ws_probelauf,
        ws_protokoll_leeren,
        ws_abonnieren,
    ):
        websocket_api.async_register_command(hass, befehl)
