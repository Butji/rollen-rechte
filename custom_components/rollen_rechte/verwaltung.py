"""Hält Rollen, ermittelten Bedarf und Durchsetzung zusammen."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
import time
from typing import Any
import uuid

from homeassistant.auth import EVENT_USER_ADDED, EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.auth.models import User
from homeassistant.components.lovelace.const import EVENT_LOVELACE_UPDATED, LOVELACE_DATA
from homeassistant.const import (
    EVENT_COMPONENT_LOADED,
    EVENT_SERVICE_REGISTERED,
)
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.device_registry import EVENT_DEVICE_REGISTRY_UPDATED
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from . import gruppen
from .analyse import Analyse
from .const import (
    BEDIENEN,
    DOMAIN,
    GRUPPE_GESPERRT,
    GRUPPE_VORSATZ,
    LESEN,
    MODUS_AKTIV,
    MODUS_TEST,
    NETZE,
    ROLLENGRUPPEN_VORGABE,
    SIGNAL_NEU,
    SPEICHER,
    SPEICHER_VERSION,
    SPERREN,
)
from .waechter import Rechte, Waechter, vereinige

_LOGGER = logging.getLogger(__name__)

_FELDER: dict[str, Any] = {
    "name": "",
    "beschreibung": "",
    "icon": "mdi:account-group",
    "gruppe": None,
    "modus": MODUS_TEST,
    "benutzer": [],
    "dashboards": {},
    "startseite": None,
    "ziele": [],
    "ausnahmen": {},
    "aktionen": [],
    "aktionen_gesperrt": [],
    "befehle": [],
    "http": [],
    "medien": [],
    "seiten": [],
    "netze": list(NETZE),
    "glocke": True,
}


class Verwaltung:
    """Zentrale der Integration."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Vorbereiten."""
        self.hass = hass
        self.waechter = Waechter(hass)
        self.analyse = Analyse(hass)
        self.rollen: dict[str, dict[str, Any]] = {}
        self.rollengruppen: list[dict[str, str]] = []
        self.bedarf: dict[str, dict[str, Any]] = {}
        self.gesperrt: dict[str, dict[str, Any]] = {}
        self.vorher: dict[str, list[str]] = {}
        self.aenderungen: list[dict[str, Any]] = []
        self._speicher: Store[dict[str, Any]] = Store(
            hass, SPEICHER_VERSION, SPEICHER, private=True, atomic_writes=True
        )
        self._ende: list[Any] = []
        self._ordnet = asyncio.Lock()
        self._eigene_aenderung = False
        self._entprellt: Debouncer | None = None
        self.stand = 0.0

    # -- Start und Ende -------------------------------------------------------------

    async def starten(self) -> None:
        """Gespeicherten Stand sofort durchsetzen, danach neu ermitteln."""
        daten = await self._speicher.async_load() or {}
        self.rollen = {
            rid: {**_kopie(_FELDER), **rolle} for rid, rolle in (daten.get("rollen") or {}).items()
        }
        gespeichert = daten.get("rollengruppen")
        if isinstance(gespeichert, list):
            self.rollengruppen = [
                {"id": str(g["id"]), "name": str(g["name"])}
                for g in gespeichert
                if isinstance(g, dict) and g.get("id") and g.get("name")
            ]
        else:
            # Erster Start oder Stand von vor 0.2.0.
            self.rollengruppen = [{"id": uuid.uuid4().hex[:8], "name": n} for n in ROLLENGRUPPEN_VORGABE]
        bekannt = {g["id"] for g in self.rollengruppen}
        for rolle in self.rollen.values():
            if rolle["gruppe"] not in bekannt:
                rolle["gruppe"] = None
        self.bedarf = daten.get("bedarf") or {}
        self.gesperrt = daten.get("gesperrt") or {}
        self.vorher = daten.get("vorher") or {}
        self.aenderungen = daten.get("aenderungen") or []

        self.waechter.bei_ablehnung = self._melde
        self.waechter.einbauen()
        await self.durchsetzen()

        self._entprellt = Debouncer(
            self.hass, _LOGGER, cooldown=3, immediate=False, function=self.neu_ermitteln
        )
        bus = self.hass.bus
        for ereignis in (
            EVENT_LOVELACE_UPDATED,
            EVENT_ENTITY_REGISTRY_UPDATED,
            EVENT_DEVICE_REGISTRY_UPDATED,
        ):
            self._ende.append(bus.async_listen(ereignis, self._anstossen))
        ressourcen = getattr(self.hass.data.get(LOVELACE_DATA), "resources", None)
        if hasattr(ressourcen, "async_add_listener"):
            # Ein geändertes Kartenskript löst kein Dashboard-Ereignis aus.
            self._ende.append(ressourcen.async_add_listener(self._ressource_geaendert))
        self._ende.append(bus.async_listen(EVENT_SERVICE_REGISTERED, self._dienst_neu))
        self._ende.append(bus.async_listen(EVENT_COMPONENT_LOADED, self._komponente_neu))
        for ereignis in (EVENT_USER_ADDED, EVENT_USER_UPDATED, EVENT_USER_REMOVED):
            self._ende.append(bus.async_listen(ereignis, self._benutzer_geaendert))
        if self.hass.state is CoreState.running:
            await self.neu_ermitteln()
            self._pruefe_schutz()
        else:
            self._ende.append(async_at_started(self.hass, self._gestartet))

    async def beenden(self) -> None:
        """Anhalten. Die HA-Gruppen bleiben bestehen, damit nichts aufgeht."""
        for ende in self._ende:
            ende()
        self._ende.clear()
        if self._entprellt is not None:
            self._entprellt.async_shutdown()
        self.waechter.setze_rechte({})
        for benutzer in await self.hass.auth.async_get_users():
            gruppen.lege_berechtigung(benutzer, None)
        self.waechter.ausbauen()

    async def entfernen(self) -> None:
        """Beim Löschen der Integration alles zurückgeben."""
        daten = await self._speicher.async_load() or {}
        vorher = daten.get("vorher") or {}
        for benutzer in await self.hass.auth.async_get_users():
            await gruppen.stelle_her(self.hass, benutzer, vorher)
        gruppen.entferne_gruppen(self.hass, set())
        await self._speicher.async_remove()
        ir.async_delete_issue(self.hass, DOMAIN, "schutz_unvollstaendig")

    @callback
    def _speichern(self) -> None:
        self._speicher.async_delay_save(self._daten, 1)

    @callback
    def _daten(self) -> dict[str, Any]:
        return {
            "rollen": self.rollen,
            "rollengruppen": self.rollengruppen,
            "bedarf": self.bedarf,
            "gesperrt": self.gesperrt,
            "vorher": self.vorher,
            "aenderungen": self.aenderungen[-100:],
        }

    @callback
    def _melde(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_NEU)

    # -- Ereignisse --------------------------------------------------------------------

    @callback
    def _anstossen(self, _event: Event | None = None) -> None:
        if self._entprellt is not None:
            self._entprellt.async_schedule_call()

    async def _ressource_geaendert(self, *_: Any) -> None:
        self._anstossen()

    @callback
    def _dienst_neu(self, event: Event) -> None:
        if event.data.get("domain") == "script" and self.hass.is_running:
            self._anstossen()

    @callback
    def _komponente_neu(self, event: Event) -> None:
        if event.data.get("component") == "mobile_app":
            self.waechter._baue_webhook()  # noqa: SLF001

    async def _gestartet(self, _hass: HomeAssistant) -> None:
        await self.neu_ermitteln()
        self._pruefe_schutz()

    async def _benutzer_geaendert(self, _event: Event) -> None:
        # Die Personenseite setzt Gruppen beim Speichern zurück.
        if not self._eigene_aenderung:
            await self.durchsetzen()

    @callback
    def _pruefe_schutz(self) -> None:
        """Selbsttest; bei Lücken gibt es einen Reparaturhinweis."""
        probleme = self.waechter.selbsttest()
        try:
            gruppen._speicher(self.hass)  # noqa: SLF001
        except gruppen.GruppenFehler as err:
            probleme.append(str(err))
        if probleme:
            _LOGGER.error("Schutz unvollständig: %s", "; ".join(probleme))
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                "schutz_unvollstaendig",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="schutz_unvollstaendig",
                translation_placeholders={"probleme": "\n".join(f"- {p}" for p in probleme)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, "schutz_unvollstaendig")
        self._melde()

    # -- Bedarf ---------------------------------------------------------------------------

    async def neu_ermitteln(self) -> None:
        """Bedarf aller Rollen aus den Dashboards ableiten."""
        if not self.rollen:
            await self.durchsetzen()
            return
        await self.analyse.ressourcen_laden()
        for rid, rolle in list(self.rollen.items()):
            try:
                bedarf = await self.analyse.rolle(rolle)
            except Exception:
                _LOGGER.exception("Bedarf der Rolle „%s“ ließ sich nicht ermitteln", rolle["name"])
                continue
            neu = bedarf.als_dict()
            alt = self.bedarf.get(rid)
            if bedarf.unvollstaendig and alt:
                # Ein kurz nicht lesbares Dashboard darf im Einsatz keine Rechte kosten.
                _LOGGER.warning("Rolle „%s“: letzter vollständiger Stand bleibt gültig", rolle["name"])
                self.bedarf[rid] = {**alt, "hinweise": neu["hinweise"]}
                continue
            self._merke_aenderung(rolle, alt, neu)
            self.bedarf[rid] = neu
        self.stand = time.time()
        await self.durchsetzen()

    @callback
    def _merke_aenderung(self, rolle: Mapping[str, Any], alt: Any, neu: Any) -> None:
        """Festhalten, was sich durch geänderte Dashboards verschoben hat."""
        if not alt:
            return
        vorher = {e: w["recht"] for e, w in alt["entitaeten"].items()}
        nachher = {e: w["recht"] for e, w in neu["entitaeten"].items()}
        dazu = sorted(f"{e} ({r})" for e, r in nachher.items() if vorher.get(e) != r)
        weg = sorted(e for e in vorher if e not in nachher)
        dazu += sorted(a for a in neu["aktionen"] if a not in alt["aktionen"])
        if dazu or weg:
            self.aenderungen.append(
                {"zeit": time.time(), "rolle": rolle["name"], "dazu": dazu[:60], "weg": weg[:60]}
            )
            del self.aenderungen[:-100]

    # -- Durchsetzung -----------------------------------------------------------------------

    async def durchsetzen(self) -> None:
        """Gruppen, Berechtigungen und Wächter auf den aktuellen Stand bringen."""
        async with self._ordnet:
            self._eigene_aenderung = True
            try:
                await self._durchsetzen()
            finally:
                self._eigene_aenderung = False
        self._speichern()
        self._melde()

    async def _durchsetzen(self) -> None:
        benutzer = {b.id: b for b in await self.hass.auth.async_get_users()}
        self.gesperrt = {b: w for b, w in self.gesperrt.items() if b in benutzer}
        fertig: dict[str, Rechte] = {}
        for person in benutzer.values():
            if not gruppen.einschraenkbar(person):
                continue
            if (rechte := self._rechte(person)) is not None:
                fertig[person.id] = rechte

        try:
            for rid, rolle in self.rollen.items():
                gruppen.setze_gruppe(
                    self.hass,
                    GRUPPE_VORSATZ + rid,
                    f"Rolle: {rolle['name']}",
                    gruppen.richtlinie((self.bedarf.get(rid) or {}).get("entitaeten") or {}),
                )
            gruppen.setze_gruppe(self.hass, GRUPPE_GESPERRT, "Gesperrt", gruppen.richtlinie({}))
            for person in benutzer.values():
                rechte = fertig.get(person.id)
                if rechte is None or not rechte.aktiv:
                    await gruppen.stelle_her(self.hass, person, self.vorher)
                elif rechte.gesperrt:
                    await gruppen.weise_zu(self.hass, person, [GRUPPE_GESPERRT], self.vorher)
                else:
                    await gruppen.weise_zu(
                        self.hass,
                        person,
                        [GRUPPE_VORSATZ + r for r in rechte.rollen],
                        self.vorher,
                    )
            gruppen.entferne_gruppen(self.hass, {GRUPPE_GESPERRT} | {GRUPPE_VORSATZ + r for r in self.rollen})
        except gruppen.GruppenFehler:
            _LOGGER.exception("HA-Gruppen ließen sich nicht setzen, der Wächter prüft allein")
        for person in benutzer.values():
            gruppen.lege_berechtigung(person, fertig.get(person.id))
        self.waechter.setze_rechte(fertig)

    @callback
    def _rechte(self, person: User) -> Rechte | None:
        """Rechte eines Benutzers aus allen seinen Rollen."""
        meine = [(rid, r) for rid, r in self.rollen.items() if person.id in r["benutzer"]]
        gesperrt = person.id in self.gesperrt
        if not meine and not gesperrt:
            return None
        name = person.name or person.id
        if gesperrt:
            return Rechte(
                person.id, name, tuple(r for r, _ in meine), aktiv=True, gesperrt=True, glocke=False
            )
        bedarfe = [self.bedarf.get(rid) or {} for rid, _ in meine]
        dashboards: dict[str, frozenset[str] | None] = {}
        aktionen: dict[str, dict[str, Any]] = {}
        for _, rolle in meine:
            for pfad, auswahl in rolle["dashboards"].items():
                if auswahl is True or dashboards.get(pfad, "") is None:
                    dashboards[pfad] = None
                else:
                    dashboards[pfad] = (dashboards.get(pfad) or frozenset()) | frozenset(auswahl)
        for bedarf in bedarfe:
            for aktion, wert in (bedarf.get("aktionen") or {}).items():
                eintrag = aktionen.setdefault(aktion, {"frei": False, "daten": []})
                eintrag["frei"] = eintrag["frei"] or wert["frei"]
                eintrag["daten"] = [*eintrag["daten"], *wert["daten"]]
        entitaeten = [b.get("entitaeten") or {} for b in bedarfe]
        return Rechte(
            benutzer_id=person.id,
            name=name,
            rollen=tuple(rid for rid, _ in meine),
            aktiv=any(r["modus"] == MODUS_AKTIV for _, r in meine),
            lesen=vereinige(entitaeten),
            bedienen=vereinige(
                [e for e, w in liste.items() if w["recht"] == BEDIENEN] for liste in entitaeten
            ),
            aktionen=aktionen,
            aktionen_gesperrt=vereinige(r["aktionen_gesperrt"] for _, r in meine),
            vorlagen=vereinige(b.get("vorlagen") or [] for b in bedarfe),
            befehle=vereinige(b.get("befehle") or [] for b in bedarfe),
            http=tuple(sorted(vereinige(b.get("http") or [] for b in bedarfe))),
            medien=tuple(sorted(vereinige(b.get("medien") or [] for b in bedarfe))),
            systemdaten=vereinige(b.get("systemdaten") or [] for b in bedarfe),
            dashboards=dashboards,
            seiten=vereinige(r["seiten"] for _, r in meine),
            startseite=next((r["startseite"] for _, r in meine if r["startseite"]), None),
            netze=vereinige(r["netze"] for _, r in meine),
            glocke=any(r["glocke"] for _, r in meine),
        )

    # -- Bearbeiten ----------------------------------------------------------------------------

    async def rolle_speichern(self, rid: str | None, daten: Mapping[str, Any]) -> str:
        """Rolle anlegen oder ändern."""
        rolle = {**_kopie(_FELDER), **(self.rollen.get(rid or "") or {})}
        rolle.update({k: v for k, v in daten.items() if k in _FELDER})
        rolle["name"] = str(rolle["name"]).strip()
        if not rolle["name"]:
            raise HomeAssistantError("Die Rolle braucht einen Namen")
        if any(r["name"].lower() == rolle["name"].lower() for i, r in self.rollen.items() if i != rid):
            raise HomeAssistantError(f"Eine Rolle „{rolle['name']}“ gibt es schon")
        for benutzer_id in rolle["benutzer"]:
            person = await self.hass.auth.async_get_user(benutzer_id)
            if person is None:
                raise HomeAssistantError("Ein ausgewählter Benutzer existiert nicht mehr")
            if not gruppen.einschraenkbar(person):
                raise HomeAssistantError(
                    f"„{person.name}“ ist Administrator und lässt sich nicht einschränken. "
                    "Bitte zuerst unter Einstellungen › Personen den Administrator-Schalter ausschalten."
                )
        if not rolle["netze"]:
            raise HomeAssistantError("Mindestens ein Zugangsweg muss erlaubt sein")
        if rolle["gruppe"] not in {g["id"] for g in self.rollengruppen}:
            # Die Gruppe wurde inzwischen gelöscht.
            rolle["gruppe"] = None
        rid = rid or uuid.uuid4().hex[:12]
        self.rollen[rid] = rolle
        await self.neu_ermitteln()
        return rid

    async def rolle_loeschen(self, rid: str) -> None:
        """Rolle entfernen; die Benutzer bekommen ihre alten Gruppen zurück."""
        self.rollen.pop(rid, None)
        self.bedarf.pop(rid, None)
        await self.durchsetzen()

    @callback
    def gruppe_speichern(self, gid: str | None, name: str) -> str:
        """Gruppe für die Rollenliste anlegen oder umbenennen."""
        name = " ".join(str(name).split())
        if not name:
            raise HomeAssistantError("Die Gruppe braucht einen Namen")
        if any(g["name"].lower() == name.lower() for g in self.rollengruppen if g["id"] != gid):
            raise HomeAssistantError(f"Eine Gruppe „{name}“ gibt es schon")
        if gid is None:
            gid = uuid.uuid4().hex[:8]
            self.rollengruppen.append({"id": gid, "name": name})
        else:
            gruppe = next((g for g in self.rollengruppen if g["id"] == gid), None)
            if gruppe is None:
                raise HomeAssistantError("Diese Gruppe gibt es nicht mehr")
            gruppe["name"] = name
        self._speichern()
        self._melde()
        return gid

    @callback
    def gruppe_loeschen(self, gid: str) -> None:
        """Gruppe entfernen. Ihre Rollen bleiben bestehen und stehen dann ohne Gruppe da."""
        self.rollengruppen = [g for g in self.rollengruppen if g["id"] != gid]
        for rolle in self.rollen.values():
            if rolle["gruppe"] == gid:
                rolle["gruppe"] = None
        self._speichern()
        self._melde()

    async def vorschau(self, daten: Mapping[str, Any]) -> dict[str, Any]:
        """Bedarf einer noch nicht gespeicherten Rolle."""
        await self.analyse.ressourcen_laden()
        return (await self.analyse.rolle({**_kopie(_FELDER), **daten})).als_dict()

    async def benutzer_sperren(self, benutzer_id: str, sperren: bool) -> None:
        """Konto sofort sperren oder wieder freigeben."""
        person = await self.hass.auth.async_get_user(benutzer_id)
        if person is None:
            raise HomeAssistantError("Diesen Benutzer gibt es nicht")
        if sperren:
            if not gruppen.einschraenkbar(person):
                raise HomeAssistantError("Administratoren und Systemkonten lassen sich nicht sperren")
            self.gesperrt[benutzer_id] = {"zeit": time.time()}
        else:
            self.gesperrt.pop(benutzer_id, None)
        await self.durchsetzen()

    async def alle_in_probelauf(self) -> None:
        """Notausgang: nichts mehr sperren, nur noch mitschreiben."""
        for rolle in self.rollen.values():
            rolle["modus"] = MODUS_TEST
        await self.durchsetzen()

    async def ausnahme(self, rid: str, eid: str, recht: str | None) -> None:
        """Einzelne Abweichung setzen oder entfernen."""
        rolle = self.rollen[rid]
        if recht in (LESEN, BEDIENEN, SPERREN):
            rolle["ausnahmen"] = {**rolle["ausnahmen"], eid: recht}
        else:
            rolle["ausnahmen"] = {k: v for k, v in rolle["ausnahmen"].items() if k != eid}
        await self.neu_ermitteln()


def _kopie(felder: Mapping[str, Any]) -> dict[str, Any]:
    """Vorgaben ohne gemeinsame Listen."""
    return {k: (v.copy() if isinstance(v, (list, dict)) else v) for k, v in felder.items()}
