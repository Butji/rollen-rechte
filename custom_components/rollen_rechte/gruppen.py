"""Spiegelt die Rechte in die HA-eigenen Benutzergruppen.

HA prüft diese Gruppen selbst, bei Zuständen, Verlauf und Entitätsaktionen.
Sie stehen in der Anmeldedatenbank und gelten ab der ersten Sekunde nach einem
Neustart, auch ohne diese Integration.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import Group, User
from homeassistant.core import HomeAssistant, callback

from .const import BEDIENEN, GRUPPE_GESPERRT, GRUPPE_VORSATZ
from .waechter import Rechte, RollenBerechtigung

_LOGGER = logging.getLogger(__name__)


class GruppenFehler(Exception):
    """HA verwaltet Gruppen anders als erwartet."""


def _speicher(hass: HomeAssistant) -> Any:
    """Anmeldedatenbank von HA; dafür gibt es keine öffentliche Schnittstelle."""
    speicher = getattr(hass.auth, "_store", None)
    if not isinstance(getattr(speicher, "_groups", None), dict) or not hasattr(
        speicher, "_async_schedule_save"
    ):
        raise GruppenFehler("Der Gruppenspeicher von HA hat sich geändert")
    return speicher


def richtlinie(entitaeten: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Gruppenrichtlinie aus ermittelten Entitäten."""
    return {
        "entities": {
            "entity_ids": {
                eid: ({"read": True, "control": True} if e["recht"] == BEDIENEN else {"read": True})
                for eid, e in sorted(entitaeten.items())
            }
        }
    }


@callback
def setze_gruppe(hass: HomeAssistant, gruppe_id: str, name: str, policy: dict[str, Any]) -> bool:
    """Gruppe anlegen oder ändern. Rückgabe: ob sich etwas geändert hat."""
    speicher = _speicher(hass)
    gruppe = speicher._groups.get(gruppe_id)
    if gruppe is not None and gruppe.policy == policy and gruppe.name == name:
        return False
    if gruppe is None:
        speicher._groups[gruppe_id] = Group(id=gruppe_id, name=name, policy=policy, system_generated=False)
    else:
        gruppe.name = name
        gruppe.policy = policy
        for benutzer in speicher._users.values():
            if gruppe in benutzer.groups:
                benutzer.invalidate_cache()
    speicher._async_schedule_save()
    return True


@callback
def entferne_gruppen(hass: HomeAssistant, behalten: set[str]) -> None:
    """Eigene Gruppen löschen, die keine Rolle mehr haben und niemandem gehören."""
    speicher = _speicher(hass)
    benutzt = {g.id for b in speicher._users.values() for g in b.groups}
    weg = [
        g for g in speicher._groups
        if g.startswith(GRUPPE_VORSATZ) and g not in behalten and g not in benutzt
    ]  # fmt: skip
    for gruppe_id in weg:
        del speicher._groups[gruppe_id]
    if weg:
        speicher._async_schedule_save()


def ist_rollenbenutzer(benutzer: User) -> bool:
    """Ob ein Benutzer gerade in Gruppen dieser Integration steckt."""
    return any(g.id.startswith(GRUPPE_VORSATZ) for g in benutzer.groups)


def einschraenkbar(benutzer: User) -> bool:
    """Besitzer, Administratoren und Systemkonten bleiben unberührt."""
    return not (benutzer.is_owner or benutzer.system_generated or benutzer.is_admin)


async def weise_zu(
    hass: HomeAssistant, benutzer: User, gruppen: list[str], vorher: dict[str, list[str]]
) -> None:
    """Benutzer ausschließlich den Rollengruppen zuordnen."""
    if [g.id for g in benutzer.groups] == gruppen:
        return
    if not ist_rollenbenutzer(benutzer):
        vorher[benutzer.id] = [g.id for g in benutzer.groups]
    await hass.auth.async_update_user(benutzer, group_ids=gruppen)


async def stelle_her(hass: HomeAssistant, benutzer: User, vorher: dict[str, list[str]]) -> None:
    """Benutzer bekommt seine Gruppen von vorher zurück."""
    alt = vorher.pop(benutzer.id, None)
    if not ist_rollenbenutzer(benutzer):
        return
    # Nie über diesen Weg jemanden zum Administrator machen.
    ziel = [g for g in alt or [] if g != GROUP_ID_ADMIN and not g.startswith(GRUPPE_VORSATZ)]
    await hass.auth.async_update_user(benutzer, group_ids=ziel or [GROUP_ID_USER])


@callback
def lege_berechtigung(benutzer: User, rechte: Rechte | None) -> None:
    """Berechtigungsobjekt am Benutzer setzen oder entfernen."""
    if rechte is None or not rechte.aktiv:
        if isinstance(benutzer.__dict__.get("permissions"), RollenBerechtigung):
            benutzer.invalidate_cache()
        return
    benutzer.__dict__["permissions"] = RollenBerechtigung(rechte)


__all__ = ["GRUPPE_GESPERRT", "GruppenFehler"]
