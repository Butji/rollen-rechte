"""Ermittelt aus Dashboards und Reitern, welche Rechte sie brauchen."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path
import re
from typing import Any
from urllib.parse import unquote

from homeassistant.components.lovelace.const import LOVELACE_DATA, ConfigNotFound
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)

from .const import (
    BEDIENBAR,
    BEDIENEN,
    ENTITAETS_DOMAINS,
    HEIKLE_AKTIONEN,
    HEIKLE_DOMAINS,
    KRITISCH,
    LESEN,
    SPERREN,
)
from .js_scan import PLATZHALTER, Bibliothek, Datei, Fund

_LOGGER = logging.getLogger(__name__)

STANDARD_DASHBOARD = "lovelace"

_DOMAINS = "|".join(sorted(ENTITAETS_DOMAINS, key=len, reverse=True))
_ENTITAET = re.compile(rf"(?<![\w.])(?:{_DOMAINS})\.[a-z0-9_]+(?![\w])")
_ENTITAET_GANZ = re.compile(rf"^(?:{_DOMAINS})\.[a-z0-9_]+$")
_ENTITAET_MUSTER = re.compile(rf"^(?:{_DOMAINS})\.[a-z0-9_{PLATZHALTER}]+$")
_AKTION = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_BEFEHL = re.compile(r"^[a-z0-9_]+(?:/[a-z0-9_]+)+$")
_ZIELE = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
_KARTENLISTEN = ("cards", "sections", "badges", "elements", "chips")
_AKTIONSNAMEN = ("perform-action", "call-service")
_MEDIEN = "media-source://media_source/"
# Diese Adressen prüft der Wächter ohnehin je Entität oder gibt sie allgemein frei.
_HTTP_OHNEHIN = (
    "/api/camera_proxy", "/api/image_proxy", "/api/media_player_proxy", "/api/calendars",
    "/api/map_tiles", "/api/states", "/api/services", "/api/history", "/api/image/serve",
)  # fmt: skip

# Bubble-Card-Arten, die von sich aus etwas schalten.
_BUBBLE_SCHALTET = {"cover", "climate", "select", "media-player"}
_BUBBLE_KNOPF_SCHALTET = {"switch", "slider"}
_ZEILEN_KARTEN = {"entities"}
_IMMER_BEDIENEN = {
    "alarm-panel", "button", "climate", "humidifier", "light", "media-control",
    "thermostat", "todo-list", "shopping-list",
}  # fmt: skip


def ist_vorlage(text: str) -> bool:
    """Ob ein Text eine Jinja-Vorlage ist, die HA selbst auswertet."""
    return "{{" in text or "{%" in text


def vorlage_kennung(text: str) -> str:
    """Kurzer Fingerabdruck einer Vorlage.

    Karten lösen Rückstriche teils schon im Browser auf, deshalb zählen sie nicht mit.
    """
    return hashlib.sha256(text.replace("\\", "").strip().encode()).hexdigest()


def vorlagen_aus(text: str) -> set[str]:
    """Fingerabdrücke aller Formen, in denen eine Karte diesen Text an HA schickt.

    Üblich ist der ganze Text. Bubble Card schickt bei Gestaltungsregeln nur den
    Teil vom ersten bis zum letzten Jinja-Zeichen, getrennt an JavaScript ``${…}``.
    """
    formen = {vorlage_kennung(text)}
    i, n = 0, len(text)
    erste = letzte = -1

    def abschliessen() -> None:
        nonlocal erste, letzte
        if erste >= 0:
            formen.add(vorlage_kennung(text[erste:letzte]))
        erste = letzte = -1

    while i < n:
        zwei = text[i : i + 2]
        if zwei[:1] == "\\":
            i += 2
        elif zwei in ("{{", "{%", "{#") and text[i : i + 3] != "{{%":
            ende = _ende_jinja(text, i, {"{{": "}}", "{%": "%}", "{#": "#}"}[zwei])
            erste = i if erste < 0 else erste
            letzte = i = ende
        elif zwei == "${":
            abschliessen()
            tiefe, i = 1, i + 2
            while i < n and tiefe:
                tiefe += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
        else:
            i += 1
    abschliessen()
    return formen


def _ende_jinja(text: str, i: int, schluss: str) -> int:
    """Stelle nach dem schließenden Jinja-Zeichen; Texte in Anführungszeichen zählen nicht."""
    i += 2
    while i < len(text):
        zeichen = text[i]
        if schluss != "#}" and zeichen in "\"'":
            i += 1
            while i < len(text) and text[i] != zeichen:
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif text.startswith(schluss, i):
            return i + 2
        else:
            i += 1
    return len(text)


def reiter_schluessel(ansicht: Mapping[str, Any], nummer: int) -> str:
    """Fester Name eines Reiters; ohne Pfad bleibt nur die Stelle."""
    pfad = ansicht.get("path")
    return str(pfad) if pfad not in (None, "") else f"#{nummer}"


def bedingung_trifft(bedingung: Any, benutzer_id: str) -> bool | None:
    """Ob eine Sichtbarkeitsbedingung für einen Benutzer feststeht.

    True und False gibt es nur, wenn allein die Benutzerliste entscheidet. Alles,
    was vom Zustand, vom Bildschirm oder von der Uhrzeit abhängt, bleibt offen (None).
    """
    if not isinstance(bedingung, Mapping):
        return None
    art = bedingung.get("condition")
    if art == "user":
        benutzer = bedingung.get("users")
        return benutzer_id in benutzer if isinstance(benutzer, list) else None
    if art not in ("and", "or", "not"):
        return None
    teile = bedingung.get("conditions")
    if not isinstance(teile, list):
        return None
    if art == "and":
        return bedingungen_treffen(teile, benutzer_id)
    werte = [bedingung_trifft(teil, benutzer_id) for teil in teile]
    if art == "or":
        if any(w is True for w in werte):
            return True
        return False if all(w is False for w in werte) else None
    # „not“ nur dort entscheiden, wo es auf die Lesart nicht ankommt.
    if werte and all(w is True for w in werte):
        return False
    if werte and all(w is False for w in werte):
        return True
    return None


def bedingungen_treffen(bedingungen: Any, benutzer_id: str) -> bool | None:
    """Eine Liste von Bedingungen; alle müssen zutreffen."""
    if not isinstance(bedingungen, list):
        return None
    werte = [bedingung_trifft(teil, benutzer_id) for teil in bedingungen]
    if any(w is False for w in werte):
        return False
    return True if all(w is True for w in werte) else None


def ist_ausgeblendet(karte: Mapping[str, Any], benutzer: Iterable[str]) -> bool:
    """Ob eine Karte, ein Abschnitt oder ein Badge für keinen dieser Benutzer erscheint.

    Ohne Benutzer lässt sich das nicht sagen, dann zählt die Karte mit.
    """
    benutzer = list(benutzer)
    if not benutzer:
        return False
    listen = [karte.get("visibility")]
    if karte.get("type") == "conditional":
        listen.append(karte.get("conditions"))
    return any(
        isinstance(liste, list) and all(bedingungen_treffen(liste, b) is False for b in benutzer)
        for liste in listen
    )


@dataclass
class Bedarf:
    """Alles, was eine Rolle für ihre Dashboards und Freigaben braucht."""

    entitaeten: dict[str, dict[str, Any]] = field(default_factory=dict)
    aktionen: dict[str, dict[str, Any]] = field(default_factory=dict)
    vorlagen: set[str] = field(default_factory=set)
    befehle: set[str] = field(default_factory=set)
    http: set[str] = field(default_factory=set)
    medien: set[str] = field(default_factory=set)
    systemdaten: set[str] = field(default_factory=set)
    hintergrund: dict[str, dict[str, Any]] = field(default_factory=dict)
    hinweise: list[dict[str, str]] = field(default_factory=list)
    # Karten, die für die Benutzer der Rolle ausgeblendet sind und deshalb nicht mitzählen.
    ausgeblendet: list[str] = field(default_factory=list)
    unvollstaendig: bool = False
    # Medienquelle, mögliche Ordnernamen, Karte: wird zum Schluss am Datenträger geprüft.
    medien_offen: list[tuple[str, set[str], str]] = field(default_factory=list)

    def entitaet(self, entity_id: str, recht: str, grund: str) -> None:
        """Recht auf eine Entität vormerken; das höhere Recht gewinnt."""
        eintrag = self.entitaeten.setdefault(entity_id, {"recht": LESEN, "gruende": []})
        if recht == BEDIENEN and eintrag["recht"] != BEDIENEN:
            eintrag["recht"] = BEDIENEN
            # Der Grund für das höhere Recht soll vorne stehen.
            eintrag["gruende"] = [grund, *(g for g in eintrag["gruende"] if g != grund)]
        elif grund not in eintrag["gruende"]:
            eintrag["gruende"].append(grund)
        del eintrag["gruende"][6:]

    def aktion(self, name: str, grund: str, daten: dict[str, Any] | None) -> None:
        """Aktion vormerken; ohne Daten sind beliebige Angaben erlaubt."""
        eintrag = self.aktionen.setdefault(name, {"frei": False, "daten": [], "gruende": []})
        if daten is None:
            eintrag["frei"] = True
        elif daten not in eintrag["daten"]:
            eintrag["daten"].append(daten)
        if grund not in eintrag["gruende"]:
            eintrag["gruende"].append(grund)
            del eintrag["gruende"][6:]

    def hinweis(self, art: str, text: str) -> None:
        """Hinweis für die Verwaltungsseite."""
        eintrag = {"art": art, "text": text}
        if eintrag not in self.hinweise:
            self.hinweise.append(eintrag)

    def als_dict(self) -> dict[str, Any]:
        """Für Speicher und Oberfläche."""
        return {
            "entitaeten": self.entitaeten,
            "aktionen": self.aktionen,
            "vorlagen": sorted(self.vorlagen),
            "befehle": sorted(self.befehle),
            "http": sorted(self.http),
            "medien": sorted(self.medien),
            "systemdaten": sorted(self.systemdaten),
            "hintergrund": self.hintergrund,
            "hinweise": self.hinweise,
            "ausgeblendet": self.ausgeblendet,
        }


def _lies_ressource(www: str, url: str) -> str | None:
    """Quelltext einer Ressource, sofern er lokal vorliegt."""
    if url.startswith("data:"):
        kopf, _, inhalt = url.partition(",")
        try:
            if ";base64" in kopf:
                return base64.b64decode(inhalt).decode("utf-8", "replace")
            return unquote(inhalt)
        except binascii.Error, ValueError:
            return None
    pfad = url.split("?", 1)[0]
    # Große Fremdkarten sind verpackt und enthalten nur Beispiele. Ihre Rechte
    # ergeben sich aus der Kartenkonfiguration.
    if not pfad.startswith("/local/") or pfad.startswith("/local/community/"):
        return None
    wurzel = Path(www).resolve()
    datei = (wurzel / unquote(pfad.removeprefix("/local/"))).resolve()
    if not datei.is_relative_to(wurzel) or not datei.is_file():
        return None
    return datei.read_text("utf-8", "replace")


class Analyse:
    """Liest Dashboards und Karten und leitet daraus den Bedarf ab."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Vorbereiten."""
        self.hass = hass
        self._bibliothek = Bibliothek()
        self._dateien: dict[str, Datei] = {}

    # -- Dashboards ------------------------------------------------------------

    def _dashboards(self) -> dict[str, Any]:
        """Alle Dashboards nach ihrer Adresse."""
        daten = self.hass.data.get(LOVELACE_DATA)
        if daten is None:
            return {}
        return {(pfad or STANDARD_DASHBOARD): d for pfad, d in daten.dashboards.items()}

    async def _konfiguration(self, pfad: str) -> dict[str, Any] | None:
        """Konfiguration eines Dashboards oder None, wenn es keine gibt."""
        dashboard = self._dashboards().get(pfad)
        if dashboard is None:
            return None
        try:
            return await dashboard.async_load(False)
        except ConfigNotFound:
            return None

    async def uebersicht(self) -> list[dict[str, Any]]:
        """Dashboards mit ihren Reitern für die Auswahl."""
        liste = []
        for pfad, dashboard in self._dashboards().items():
            info = dashboard.config or {}
            try:
                konfiguration = await self._konfiguration(pfad)
            except HomeAssistantError:
                konfiguration = None
            if konfiguration is None and pfad == STANDARD_DASHBOARD:
                continue
            reiter = [
                {
                    "schluessel": reiter_schluessel(a, i),
                    "titel": a.get("title") or a.get("path") or f"Reiter {i + 1}",
                    "icon": a.get("icon"),
                    "unteransicht": bool(a.get("subview")),
                }
                for i, a in enumerate((konfiguration or {}).get("views") or [])
                if isinstance(a, dict)
            ]
            liste.append(
                {
                    "pfad": pfad,
                    "titel": info.get("title") or ("Übersicht" if pfad == STANDARD_DASHBOARD else pfad),
                    "icon": info.get("icon"),
                    "nur_admin": bool(info.get("require_admin")),
                    "automatisch": bool((konfiguration or {}).get("strategy")),
                    "reiter": reiter,
                }
            )
        return liste

    # -- Ressourcen --------------------------------------------------------------

    async def ressourcen_laden(self) -> None:
        """Karten-Skripte einlesen; unveränderte bleiben im Zwischenspeicher."""
        daten = self.hass.data.get(LOVELACE_DATA)
        if daten is None:
            return
        ressourcen = daten.resources
        if not getattr(ressourcen, "loaded", True):
            await ressourcen.async_load()
            ressourcen.loaded = True
        urls = [r.get("url") or "" for r in ressourcen.async_items() or []]
        www = self.hass.config.path("www")
        alt = self._dateien

        def lesen() -> dict[str, Datei]:
            neu: dict[str, Datei] = {}
            for url in urls:
                quelle = _lies_ressource(www, url)
                if quelle is None:
                    continue
                kennung = hashlib.sha256(quelle.encode()).hexdigest()
                neu[kennung] = alt.get(kennung) or Datei(quelle)
            return neu

        self._dateien = await self.hass.async_add_executor_job(lesen)
        self._bibliothek.setze(self._dateien)

    # -- Rolle ---------------------------------------------------------------------

    async def rolle(self, rolle: Mapping[str, Any]) -> Bedarf:
        """Bedarf einer Rolle ermitteln."""
        bedarf = Bedarf()
        for pfad, auswahl in (rolle.get("dashboards") or {}).items():
            await self._dashboard(bedarf, pfad, auswahl, rolle)
        self._freigaben(bedarf, rolle)
        self._grundrechte(bedarf, rolle)
        self._ausnahmen(bedarf, rolle)
        self._skripte(bedarf)
        self._pruefen(bedarf)
        await self._medienordner(bedarf)
        return bedarf

    async def _dashboard(self, bedarf: Bedarf, pfad: str, auswahl: Any, rolle: Mapping[str, Any]) -> None:
        """Ein Dashboard oder ausgewählte Reiter daraus auswerten."""
        try:
            konfiguration = await self._konfiguration(pfad)
        except HomeAssistantError as err:
            bedarf.unvollstaendig = True
            bedarf.hinweis("fehler", f"Dashboard „{pfad}“ ließ sich nicht lesen: {err}")
            return
        if konfiguration is None:
            bedarf.unvollstaendig = pfad in self._dashboards()
            bedarf.hinweis("fehlt", f"Dashboard „{pfad}“ gibt es nicht oder es ist leer.")
            return
        dashboard = self._dashboards()[pfad]
        titel = (dashboard.config or {}).get("title") or pfad
        if (dashboard.config or {}).get("require_admin"):
            bedarf.hinweis(
                "nur_admin",
                f"Dashboard „{titel}“ steht in HA auf „Nur Administratoren“ und fehlt deshalb in der "
                "Seitenleiste dieser Rolle. Ändern unter Einstellungen › Dashboards.",
            )

        if strategie := konfiguration.get("strategy"):
            self._strategie(bedarf, titel, strategie)
            return

        rahmen = {k: v for k, v in konfiguration.items() if k != "views"}
        self._karte(bedarf, rahmen, titel, None)

        erlaubt = None if auswahl is True else set(auswahl or [])
        vorhanden = set()
        for nummer, ansicht in enumerate(konfiguration.get("views") or []):
            if not isinstance(ansicht, dict):
                continue
            schluessel = reiter_schluessel(ansicht, nummer)
            vorhanden.add(schluessel)
            if erlaubt is not None and schluessel not in erlaubt:
                continue
            name = f"{titel} › {ansicht.get('title') or schluessel}"
            if ansicht.get("strategy"):
                self._strategie(bedarf, name, ansicht["strategy"])
                continue
            self._karte(bedarf, ansicht, name, None, rolle=rolle, ansicht=True)
        for fehlt in sorted((erlaubt or set()) - vorhanden):
            bedarf.hinweis("fehlt", f"Reiter „{fehlt}“ gibt es in „{titel}“ nicht mehr.")

    def _strategie(self, bedarf: Bedarf, name: str, strategie: Mapping[str, Any]) -> None:
        """Automatisch erzeugte Ansichten haben keine feste Kartenliste."""
        art = strategie.get("type")
        if art == "map":
            for zustand in self.hass.states.async_all():
                if zustand.attributes.get("latitude") is not None:
                    bedarf.entitaet(zustand.entity_id, LESEN, f"{name}: Karte")
            return
        if art == "iframe":
            return
        bedarf.hinweis(
            "strategie",
            f"„{name}“ stellt HA selbst zusammen ({art}). Welche Entitäten darin sichtbar "
            "sind, bitte über Geräte, Bereiche oder Labels freigeben.",
        )

    # -- Karten ----------------------------------------------------------------------

    def _karte(
        self,
        bedarf: Bedarf,
        karte: Any,
        ort: str,
        entitaet: str | None,
        *,
        rolle: Mapping[str, Any] | None = None,
        ansicht: bool = False,
    ) -> None:
        """Eine Karte und alles darin auswerten."""
        if isinstance(karte, list):
            for teil in karte:
                self._karte(bedarf, teil, ort, entitaet, rolle=rolle)
            return
        if not isinstance(karte, dict):
            if isinstance(karte, str):
                self._text(bedarf, karte, ort)
            return

        art = karte.get("type") if isinstance(karte.get("type"), str) else ""
        if rolle is not None and not ansicht and ist_ausgeblendet(karte, rolle.get("benutzer") or []):
            # Wer die Karte nie sieht, braucht auch nichts von dem, was sie zeigt oder auslöst.
            eintrag = f"{ort}: {_bezeichnung(karte, art)}"
            if eintrag not in bedarf.ausgeblendet and len(bedarf.ausgeblendet) < 40:
                bedarf.ausgeblendet.append(eintrag)
            return
        fund: Fund | None = None
        name = ort
        if art.startswith("custom:"):
            element = art.removeprefix("custom:")
            name = f"{ort}: {element}"
            if ergebnis := self._bibliothek.fund(element):
                fund, genau = ergebnis
                self._kartenskript(bedarf, element, fund, name, karte)
                if not genau:
                    bedarf.hinweis(
                        "grob",
                        f"Karte „{element}“ ließ sich nur grob auswerten. "
                        "Bitte die ermittelten Rechte ansehen.",
                    )
        elif art and not ansicht:
            name = f"{ort}: {art}"

        eigene = karte.get("entity") if isinstance(karte.get("entity"), str) else None
        if eigene and _ENTITAET_GANZ.match(eigene):
            entitaet = eigene
            recht = self._recht_der_karte(karte, art, fund, eigene)
            bedarf.entitaet(eigene, recht, name)
        liste = karte.get("entities")
        if isinstance(liste, list) and not ansicht:
            self._entitaetenliste(bedarf, karte, art, fund, liste, name)
        if art == "custom:auto-entities" or art == "entity-filter":
            bedarf.hinweis(
                "strategie",
                f"„{name}“ wählt Entitäten selbst aus. Fehlende bitte zusätzlich freigeben.",
            )

        if isinstance(karte.get("action"), str):
            self._aktion(bedarf, karte, name, entitaet, rolle)
            return

        for schluessel, wert in karte.items():
            if schluessel in ("type", "entity"):
                continue
            if schluessel == "visible" and ansicht:
                continue
            if isinstance(wert, str):
                self._text(bedarf, wert, name)
                if wert.startswith("script.") and _ENTITAET_GANZ.match(wert) and art.startswith("custom:"):
                    bedarf.aktion(wert, name, None)
                    bedarf.entitaet(wert, BEDIENEN, name)
            elif isinstance(wert, (dict, list)):
                if schluessel == "card" or schluessel in _KARTENLISTEN:
                    self._karte(bedarf, wert, ort, None, rolle=rolle)
                else:
                    self._karte(bedarf, wert, name, entitaet, rolle=rolle)

    def _entitaetenliste(
        self,
        bedarf: Bedarf,
        karte: Mapping[str, Any],
        art: str,
        fund: Fund | None,
        liste: list[Any],
        name: str,
    ) -> None:
        """Karten mit mehreren Entitäten."""
        for eintrag in liste:
            eid = eintrag.get("entity") if isinstance(eintrag, dict) else eintrag
            if not isinstance(eid, str) or not _ENTITAET_GANZ.match(eid):
                continue
            domain = eid.partition(".")[0]
            if art in _ZEILEN_KARTEN:
                recht = BEDIENEN if domain in BEDIENBAR and domain != "automation" else LESEN
                if isinstance(eintrag, dict) and eintrag.get("type") in (
                    "attribute", "simple-entity", "section", "text",
                ):  # fmt: skip
                    recht = LESEN
            else:
                quelle = eintrag if isinstance(eintrag, dict) else {}
                recht = self._recht_der_karte({**karte, **quelle}, art, fund, eid)
            bedarf.entitaet(eid, recht, name)

    def _recht_der_karte(self, karte: Mapping[str, Any], art: str, fund: Fund | None, eid: str) -> str:
        """Ob eine Karte ihre Entität bedient oder nur zeigt."""
        domain = eid.partition(".")[0]
        if domain not in BEDIENBAR:
            return LESEN
        aktionen = [
            a.get("action")
            for k, a in self._aktionen_von(karte)
            if isinstance(a, dict) and isinstance(a.get("action"), str)
        ]
        if "toggle" in aktionen:
            return BEDIENEN
        if art == "custom:bubble-card":
            if (
                karte.get("card_type") in _BUBBLE_SCHALTET
                or karte.get("button_type") in _BUBBLE_KNOPF_SCHALTET
            ):
                return BEDIENEN
        elif art in _IMMER_BEDIENEN or karte.get("features"):
            # Eine Knopfkarte schaltet von sich aus, außer man stellt es ab.
            if not (art == "button" and aktionen and "more-info" not in aktionen):
                return BEDIENEN
        if domain in KRITISCH:
            return LESEN
        if fund is not None:
            passt = domain in fund.dienst_domains or fund.dienst_variabel
            return BEDIENEN if passt or "more-info" in aktionen else LESEN
        if not aktionen or "more-info" in aktionen:
            # Das Detailfenster bietet die Bedienung an.
            return BEDIENEN
        return LESEN

    @staticmethod
    def _aktionen_von(karte: Mapping[str, Any]) -> Iterable[tuple[str, Any]]:
        """Aktionen, die direkt an einer Karte hängen."""
        for schluessel, wert in karte.items():
            if schluessel.endswith("_action") and isinstance(wert, dict):
                if "action" in wert:
                    yield schluessel, wert
                else:
                    yield from (
                        (k, w) for k, w in wert.items() if isinstance(w, dict) and k.endswith("_action")
                    )

    def _text(self, bedarf: Bedarf, text: str, grund: str) -> None:
        """Freitext: Vorlagen merken, sonst genannte Entitäten lesen."""
        if ist_vorlage(text):
            bedarf.vorlagen |= vorlagen_aus(text)
            return
        if "." not in text:
            return
        for treffer in _ENTITAET.findall(text):
            bedarf.entitaet(treffer, LESEN, grund)

    def _aktion(
        self,
        bedarf: Bedarf,
        aktion: Mapping[str, Any],
        name: str,
        entitaet: str | None,
        rolle: Mapping[str, Any] | None,
    ) -> None:
        """Eine Tipp-Aktion auswerten."""
        art = aktion["action"]
        eigene = aktion.get("entity")
        ziel = eigene if isinstance(eigene, str) and _ENTITAET_GANZ.match(eigene) else entitaet
        if art == "toggle" and ziel:
            bedarf.entitaet(ziel, BEDIENEN, name)
        elif art == "more-info" and ziel:
            domain = ziel.partition(".")[0]
            recht = BEDIENEN if domain in BEDIENBAR and domain not in KRITISCH else LESEN
            bedarf.entitaet(ziel, recht, name)
        elif art == "navigate" and rolle is not None:
            self._verweis(bedarf, str(aktion.get("navigation_path") or ""), name, rolle)
        elif art == "assist":
            bedarf.hinweis("assist", f"„{name}“ öffnet Assist. Der Sprachassistent ist für Rollen gesperrt.")
        elif art in _AKTIONSNAMEN or _AKTION.match(art):
            dienst = aktion.get("perform_action") or aktion.get("service") or art
            if not isinstance(dienst, str) or not _AKTION.match(dienst):
                bedarf.hinweis("variabel", f"„{name}“ ruft eine wechselnde Aktion auf: {dienst}")
                return
            daten = {
                **(aktion.get("service_data") or {}),
                **(aktion.get("data") or {}),
                **(aktion.get("target") or {}),
            }
            self._dienst(bedarf, dienst.lower(), daten, name)

    def _dienst(self, bedarf: Bedarf, dienst: str, daten: dict[str, Any], name: str) -> None:
        """Eine fest hinterlegte Aktion samt Zielen freigeben."""
        domain, _, dienstname = dienst.partition(".")
        if domain == "script" and dienstname not in ("turn_on", "turn_off", "toggle", "reload"):
            bedarf.aktion(dienst, name, None)
            bedarf.entitaet(dienst, BEDIENEN, name)
        else:
            bedarf.aktion(dienst, name, daten)
        for eid in self._ziele(daten):
            bedarf.entitaet(eid, BEDIENEN, name)

    def _ziele(self, daten: Mapping[str, Any]) -> set[str]:
        """Entitäten, die eine Aktion anspricht."""
        auswahl = {k: daten[k] for k in _ZIELE if daten.get(k) and not ist_vorlage(str(daten[k]))}
        if not auswahl or auswahl.get("entity_id") in ("all", "none"):
            return set()
        gefunden = async_extract_referenced_entity_ids(self.hass, TargetSelection(auswahl), False)
        return gefunden.referenced | gefunden.indirectly_referenced

    def _verweis(self, bedarf: Bedarf, ziel: str, name: str, rolle: Mapping[str, Any]) -> None:
        """Verweis auf einen Reiter, der nicht freigegeben ist."""
        teile = ziel.split("#", 1)[0].split("?", 1)[0].strip("/").split("/")
        if not ziel.startswith("/") or not teile[0]:
            return
        dashboards = rolle.get("dashboards") or {}
        if teile[0] not in self._dashboards():
            return
        auswahl = dashboards.get(teile[0])
        reiter = teile[1] if len(teile) > 1 else None
        if auswahl is True or (auswahl and (reiter is None or reiter in auswahl)):
            return
        reiter = reiter or ""
        if any(
            h["art"] == "verweis" and h["dashboard"] == teile[0] and h["reiter"] == reiter
            for h in bedarf.hinweise
        ):
            return
        bedarf.hinweise.append(
            {
                "art": "verweis",
                "text": f"„{name}“ verweist auf „/{'/'.join(teile[:2])}“. "
                "Das ist für diese Rolle nicht freigegeben.",
                "dashboard": teile[0],
                "reiter": reiter,
            }
        )

    # -- Kartenskripte -------------------------------------------------------------------

    def _kartenskript(
        self, bedarf: Bedarf, element: str, fund: Fund, name: str, karte: Mapping[str, Any]
    ) -> None:
        """Was der Quelltext einer eigenen Karte braucht."""
        grund = f"{name} (Kartenskript)"
        eintraege = er.async_get(self.hass).entities
        skripte = {z.entity_id.partition(".")[2] for z in self.hass.states.async_all("script")} | {
            e.partition(".")[2] for e in eintraege if e.startswith("script.")
        }
        ruft_skripte = "script" in fund.dienst_domains or fund.dienst_variabel

        def recht_fuer(eid: str) -> str:
            domain = eid.partition(".")[0]
            eintrag = eintraege.get(eid)
            if domain in fund.dienst_domains or (
                eintrag is not None and eintrag.platform in fund.dienst_domains
            ):
                return BEDIENEN
            return LESEN

        for text in fund.texte:
            if ist_vorlage(text) and PLATZHALTER not in text:
                bedarf.vorlagen |= vorlagen_aus(text)
                continue
            if _ENTITAET_GANZ.match(text) and not text.endswith("_"):
                if text.startswith("script.") and ruft_skripte:
                    bedarf.aktion(text, grund, None)
                    bedarf.entitaet(text, BEDIENEN, grund)
                else:
                    bedarf.entitaet(text, recht_fuer(text), grund)
            elif _ENTITAET_MUSTER.match(text):
                # Zusammengesetzter Name: nur mit genug festem Text auflösen.
                fest = text.partition(".")[2].replace(PLATZHALTER, "")
                if len(fest.strip("_")) < 4:
                    continue
                muster = re.compile(
                    "^"
                    + re.escape(text).replace(re.escape(PLATZHALTER), "[a-z0-9_]+")
                    + ("[a-z0-9_]*$" if text.endswith("_") else "$")
                )
                for eid in {*self.hass.states.async_entity_ids(), *eintraege}:
                    if muster.match(eid):
                        bedarf.entitaet(eid, recht_fuer(eid), grund)
            elif ruft_skripte and text in skripte:
                bedarf.aktion(f"script.{text}", grund, None)
                bedarf.entitaet(f"script.{text}", BEDIENEN, grund)
            elif text.startswith("/api/"):
                pfad = text.split("?", 1)[0].split(PLATZHALTER, 1)[0]
                if "{" not in pfad and not pfad.startswith(_HTTP_OHNEHIN):
                    bedarf.http.add(pfad)
            elif text.startswith(_MEDIEN):
                quelle, _, ordner = text.removeprefix(_MEDIEN).partition("/")
                ordner = ordner.split(PLATZHALTER, 1)[0].strip("/.")
                if ordner:
                    bedarf.medien.add(f"{_MEDIEN}{quelle}/{ordner}")
                elif quelle:
                    # Der Ordner kommt aus einer Konstante, der Konfiguration
                    # oder einem Textfeld, das die Karte liest.
                    namen = {t for t in fund.texte if PLATZHALTER not in t}
                    namen |= {w for w in karte.values() if isinstance(w, str)}
                    namen |= {
                        z.state
                        for t in fund.texte
                        if t.startswith(("input_text.", "input_select."))
                        and (z := self.hass.states.get(t)) is not None
                    }
                    bedarf.medien_offen.append((quelle, namen, element))
            elif _BEFEHL.match(text) and self._befehl_offen(text):
                bedarf.befehle.add(text)

        for domain, dienst in fund.dienste:
            if domain == "script":
                if dienst in skripte:
                    bedarf.aktion(f"script.{dienst}", grund, None)
                    bedarf.entitaet(f"script.{dienst}", BEDIENEN, grund)
                continue
            aktion = f"{domain}.{dienst}"
            if domain in HEIKLE_DOMAINS or aktion in HEIKLE_AKTIONEN:
                bedarf.hinweis(
                    "heikel",
                    f"Karte „{element}“ ruft „{aktion}“ auf. Das gebe ich nicht von selbst "
                    "frei. Falls nötig, bitte unter „Zusätzliche Aktionen“ eintragen.",
                )
                continue
            bedarf.aktion(aktion, grund, None)

        if fund.texte & {"frontend/get_system_data", "frontend/subscribe_system_data"}:
            bedarf.systemdaten.update(w for k, w in karte.items() if k != "type" and isinstance(w, str))

    def _befehl_offen(self, name: str) -> bool:
        """Ob es den Befehl gibt und HA ihn nicht Administratoren vorbehält."""
        eintrag = self.hass.data.get("websocket_api", {}).get(name)
        if eintrag is None:
            return False
        funktion = eintrag[0]
        while funktion is not None:
            if getattr(getattr(funktion, "__code__", None), "co_name", "") == "with_admin":
                return False
            funktion = getattr(funktion, "__wrapped__", None)
        return True

    async def _medienordner(self, bedarf: Bedarf) -> None:
        """Mögliche Ordnernamen gegen die vorhandenen Medienordner prüfen."""
        quellen = dict(self.hass.config.media_dirs)

        def pruefen() -> list[tuple[str, str, set[str]]]:
            ergebnis = []
            for quelle, namen, element in bedarf.medien_offen:
                wurzel = quellen.get(quelle)
                treffer = set()
                for name in namen:
                    rein = name.strip().strip("/")
                    if not 2 < len(rein) < 120 or ".." in rein or not re.match(r"^[\w][\w .\-/]*$", rein):
                        continue
                    if wurzel and (Path(wurzel) / rein).is_dir():
                        treffer.add(rein)
                ergebnis.append((quelle, element, treffer))
            return ergebnis

        if not bedarf.medien_offen:
            return
        for quelle, element, treffer in await self.hass.async_add_executor_job(pruefen):
            for name in treffer:
                bedarf.medien.add(f"{_MEDIEN}{quelle}/{name}")
            if not treffer:
                bedarf.hinweis(
                    "medien",
                    f"Karte „{element}“ zeigt Dateien aus „{quelle}“. Den Ordner dazu gibt es "
                    "noch nicht oder er ist nicht erkennbar. Sobald er existiert, kommt er beim "
                    "nächsten Auslesen dazu.",
                )

    # -- Freigaben von Hand -----------------------------------------------------------------

    def _freigaben(self, bedarf: Bedarf, rolle: Mapping[str, Any]) -> None:
        """Geräte, Bereiche, Labels und einzelne Entitäten freigeben."""
        namen = {
            "entity_id": "Entität", "device_id": "Gerät", "area_id": "Bereich",
            "floor_id": "Etage", "label_id": "Label",
        }  # fmt: skip
        for ziel in rolle.get("ziele") or []:
            art, kennung, recht = ziel.get("art"), ziel.get("id"), ziel.get("recht", LESEN)
            if art not in namen or not kennung:
                continue
            gefunden = async_extract_referenced_entity_ids(self.hass, TargetSelection({art: kennung}), False)
            for eid in gefunden.referenced | gefunden.indirectly_referenced:
                bedarf.entitaet(
                    eid,
                    BEDIENEN if recht == BEDIENEN and eid.partition(".")[0] in BEDIENBAR else LESEN,
                    f"Freigabe: {namen[art]}",
                )
        for aktion in rolle.get("aktionen") or []:
            if _AKTION.match(aktion):
                bedarf.aktion(aktion, "Freigabe von Hand", None)
                if aktion.startswith("script."):
                    bedarf.entitaet(aktion, BEDIENEN, "Freigabe von Hand")
        bedarf.befehle.update(rolle.get("befehle") or [])
        bedarf.http.update(rolle.get("http") or [])
        bedarf.medien.update(m.rstrip("/") for m in rolle.get("medien") or [])

    def _grundrechte(self, bedarf: Bedarf, rolle: Mapping[str, Any]) -> None:
        """Was jede Oberfläche braucht."""
        bedarf.entitaet("zone.home", LESEN, "Grundlage")
        bedarf.entitaet("sun.sun", LESEN, "Grundlage")
        benutzer = set(rolle.get("benutzer") or [])
        for zustand in self.hass.states.async_all("person"):
            if zustand.attributes.get("user_id") in benutzer:
                bedarf.entitaet(zustand.entity_id, LESEN, "Eigene Person")

    def _ausnahmen(self, bedarf: Bedarf, rolle: Mapping[str, Any]) -> None:
        """Von Hand gesetzte Abweichungen haben das letzte Wort."""
        for eid, recht in (rolle.get("ausnahmen") or {}).items():
            if recht == SPERREN:
                bedarf.entitaeten.pop(eid, None)
                bedarf.aktionen.pop(eid, None)
            elif eid in bedarf.entitaeten:
                bedarf.entitaeten[eid]["recht"] = recht
                bedarf.entitaeten[eid]["gruende"].insert(0, "Von Hand festgelegt")
                if recht == LESEN:
                    bedarf.aktionen.pop(eid, None)
            else:
                bedarf.entitaeten[eid] = {"recht": recht, "gruende": ["Von Hand festgelegt"]}

    # -- Skripte im Hintergrund ----------------------------------------------------------------

    def _skripte(self, bedarf: Bedarf) -> None:
        """Zeigen, was freigegebene Skripte im Hintergrund auslösen."""
        komponente = self.hass.data.get("script")
        if not hasattr(komponente, "get_entity"):
            return
        offen = [
            e for e, w in bedarf.entitaeten.items() if e.startswith("script.") and w["recht"] == BEDIENEN
        ]
        while offen:
            eid = offen.pop()
            if eid in bedarf.hintergrund:
                continue
            skript = komponente.get_entity(eid)
            konfiguration = getattr(skript, "raw_config", None)
            if not konfiguration:
                continue
            aktionen, entitaeten = _im_skript(konfiguration.get("sequence") or [])
            entitaeten -= aktionen
            nur_admin = sorted(a for a in aktionen if self._nur_admin(a))
            bedarf.hintergrund[eid] = {
                "aktionen": sorted(aktionen),
                "entitaeten": sorted(entitaeten),
            }
            if nur_admin:
                bedarf.hinweis(
                    "nur_admin",
                    f"Skript „{eid}“ ruft {', '.join(nur_admin)} auf. Das lässt HA nur "
                    "Administratoren zu, bei allen anderen bricht das Skript dort ab.",
                )
            offen.extend(
                a
                for a in aktionen
                if a.startswith("script.")
                and a not in ("script.turn_on", "script.turn_off", "script.toggle", "script.reload")
            )
            if aktionen & {"script.turn_on", "script.toggle"}:
                offen.extend(e for e in entitaeten if e.startswith("script."))

    def _nur_admin(self, aktion: str) -> bool:
        """Ob HA diese Aktion Administratoren vorbehält."""
        domain, _, name = aktion.partition(".")
        dienst = self.hass.services.async_services_for_domain(domain).get(name)
        if dienst is None:
            return False
        ziel = getattr(dienst.job, "target", None)
        return getattr(getattr(ziel, "func", None), "__name__", "") == "_async_admin_handler"

    def _pruefen(self, bedarf: Bedarf) -> None:
        """Verweise auf Dinge, die es nicht gibt."""
        eintraege = er.async_get(self.hass).entities
        fehlend = sorted(
            e
            for e in bedarf.entitaeten
            if self.hass.states.get(e) is None and e not in eintraege and e != "sun.sun"
        )
        for eid in fehlend:
            bedarf.entitaeten[eid]["fehlt"] = True


def _bezeichnung(karte: Mapping[str, Any], art: str) -> str:
    """Kurzer Name einer Karte oder eines Abschnitts für die Verwaltungsseite."""
    inhalt = karte.get("cards")
    abschnitt = isinstance(inhalt, list) and art in ("", "grid")
    kandidaten = [karte.get(k) for k in ("name", "title", "heading")]
    if abschnitt:
        kandidaten += [
            k.get("heading") for k in inhalt if isinstance(k, Mapping) and k.get("type") == "heading"
        ]
    kandidaten.append(karte.get("entity"))
    titel = next((k for k in kandidaten if isinstance(k, str) and k and not ist_vorlage(k)), "")
    wort = "Abschnitt" if abschnitt else art.removeprefix("custom:") or "Karte"
    return f"{wort} „{titel[:60]}“" if titel else wort


def _im_skript(teil: Any) -> tuple[set[str], set[str]]:
    """Aktionen und Entitäten in einer Skriptfolge, auch verschachtelt."""
    aktionen: set[str] = set()
    entitaeten: set[str] = set()
    offen = [teil]
    while offen:
        teil = offen.pop()
        if isinstance(teil, Mapping):
            aktion = teil.get("action") or teil.get("service")
            if isinstance(aktion, str) and ("." in aktion or ist_vorlage(aktion)):
                aktionen.add(aktion)
            offen.extend(teil.values())
        elif isinstance(teil, (list, tuple)):
            offen.extend(teil)
        elif isinstance(teil, str):
            entitaeten.update(_ENTITAET.findall(teil))
    return aktionen, entitaeten
