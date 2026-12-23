"""Setzt die Rechte im HA-Kern durch, unabhängig vom Zugangsweg.

Vier Stellen, an denen jeder Zugriff eines angemeldeten Benutzers vorbeikommt:

1. Aktionsaufrufe (``ServiceRegistry.async_call``): Oberfläche, REST, App-Webhook.
2. WebSocket-Befehle (``ActiveConnection``): alles Unbekannte ist gesperrt.
3. HTTP-Adressen (innerste Schicht der aiohttp-Kette, nach der Anmeldung).
4. Webhook der Companion-App, der ohne Anmeldung auskommt.

Dazu kommen die HA-eigenen Gruppenrechte (gruppen.py). Sie bleiben auch dann
bestehen, wenn dieser Wächter einmal nicht geladen ist.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
import inspect
import ipaddress
import json
import logging
import re
import time
from typing import Any
from urllib.parse import unquote

from aiohttp import web, web_app

from homeassistant.auth.permissions import AbstractPermissions
from homeassistant.components.websocket_api import ActiveConnection
from homeassistant.components.websocket_api.messages import message_to_json_bytes, result_message
from homeassistant.core import Context, HomeAssistant, ServiceRegistry, callback
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.http import current_request
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)

from .analyse import STANDARD_DASHBOARD, reiter_schluessel, vorlage_kennung
from .const import (
    AKTIONEN_FREI,
    BEDIENEN,
    DOMAIN,
    HTTP_ENTITAET,
    HTTP_FREI,
    IMMER_SEITEN,
    LESEN,
    NETZ_INTERNET,
    NETZ_LOKAL,
    NETZ_TAILSCALE,
    NETZE,
    PROTOKOLL_MAX,
    SYSTEMDATEN_FREI,
    WS_BESONDERS,
    WS_ENTITAET,
    WS_FREI,
    WS_GLOCKE,
    WS_STILL,
)

_LOGGER = logging.getLogger(__name__)

DATEN_WAECHTER = f"{DOMAIN}_waechter"

# (Benutzer, Tiefe): 1 = vom Benutzer selbst, ab 2 = von einem freigegebenen
# Skript oder Gerät ausgelöst.
_TIEFE: ContextVar[tuple[str, int] | None] = ContextVar("rollen_rechte_tiefe", default=None)

_ZIELE = ("entity_id", "device_id", "area_id", "floor_id", "label_id")
_TAILSCALE = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
_HTTP_FREI = tuple((m, re.compile(p + r"$")) for m, p in HTTP_FREI)
_HTTP_ENTITAET = tuple(re.compile(p + r"$") for p in HTTP_ENTITAET)
_EREIGNISSE_DER_APP = ("mobile_app", "ios.", "android.", "tag_scanned")
_ENTITAET_IM_TEXT = re.compile(r"(?<![\w.])[a-z_]+\.[a-z0-9_]+(?!\w)")


def netz_von(adresse: str | None) -> str:
    """Zugangsweg aus der Absenderadresse ableiten."""
    try:
        ip = ipaddress.ip_address((adresse or "").split("%", 1)[0])
    except ValueError:
        return NETZ_INTERNET
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if any(ip.version == n.version and ip in n for n in _TAILSCALE):
        return NETZ_TAILSCALE
    if ip.is_loopback or ip.is_private or ip.is_link_local:
        return NETZ_LOKAL
    return NETZ_INTERNET


@dataclass
class Rechte:
    """Fertige Rechte eines Benutzers aus allen seinen Rollen."""

    benutzer_id: str
    name: str = ""
    rollen: tuple[str, ...] = ()
    aktiv: bool = False
    gesperrt: bool = False
    lesen: frozenset[str] = frozenset()
    bedienen: frozenset[str] = frozenset()
    aktionen: dict[str, dict[str, Any]] = field(default_factory=dict)
    aktionen_gesperrt: frozenset[str] = frozenset()
    vorlagen: frozenset[str] = frozenset()
    befehle: frozenset[str] = frozenset()
    http: tuple[str, ...] = ()
    medien: tuple[str, ...] = ()
    systemdaten: frozenset[str] = frozenset()
    dashboards: dict[str, frozenset[str] | None] = field(default_factory=dict)
    seiten: frozenset[str] = frozenset()
    startseite: str | None = None
    netze: frozenset[str] = frozenset(NETZE)
    glocke: bool = True

    def darf(self, entity_id: str, recht: str) -> bool:
        """Ob der Benutzer die Entität sehen oder bedienen darf."""
        return entity_id in (self.bedienen if recht == BEDIENEN else self.lesen)


class RollenBerechtigung(AbstractPermissions):
    """Ersetzt die Berechtigung am Benutzerobjekt.

    Was ein freigegebenes Skript im Hintergrund schaltet, muss der Benutzer
    nicht selbst bedienen dürfen. Direkt darauf zugreifen kann er weiterhin nicht.
    """

    def __init__(self, rechte: Rechte) -> None:
        """Rechte übernehmen."""
        self._rechte = rechte

    def access_all_entities(self, key: str) -> bool:
        """Nie pauschal alles."""
        return False

    def check_entity(self, entity_id: str, key: str) -> bool:
        """Einzelne Entität prüfen."""
        tiefe = _TIEFE.get()
        if tiefe is not None and tiefe[0] == self._rechte.benutzer_id and tiefe[1] >= 2:
            return True
        if key == "read":
            return entity_id in self._rechte.lesen
        if key == "control":
            return entity_id in self._rechte.bedienen
        return False


class _Verbindung:
    """Reicht an die echte Verbindung durch und filtert dabei die Antwort."""

    def __init__(
        self, echt: ActiveConnection, msg_id: int, filtern: Callable[[Any], Any], ereignisse: bool = False
    ) -> None:
        self._echt = echt
        self._id = msg_id
        self._filtern = filtern
        self._ereignisse = ereignisse

    def __getattr__(self, name: str) -> Any:
        return getattr(self._echt, name)

    def send_result(self, msg_id: int, result: Any | None = None) -> None:
        """Ergebnis filtern."""
        self.send_message(message_to_json_bytes(result_message(msg_id, result)))

    def send_event(self, msg_id: int, event: Any | None = None) -> None:
        """Ereignis filtern."""
        self.send_message({"id": msg_id, "type": "event", "event": event})

    def send_message(self, msg: bytes | str | dict[str, Any]) -> None:
        """Fertige Nachricht filtern."""
        inhalt = msg
        if isinstance(inhalt, (bytes, str)):
            inhalt = json.loads(inhalt)
        elif isinstance(inhalt, dict):
            inhalt = json.loads(message_to_json_bytes(inhalt))
        if isinstance(inhalt, dict) and inhalt.get("id") == self._id:
            if inhalt.get("type") == "result" and inhalt.get("success"):
                inhalt["result"] = self._filtern(inhalt.get("result"))
            elif self._ereignisse and inhalt.get("type") == "event":
                inhalt["event"] = self._filtern(inhalt.get("event"))
        self._echt.send_message(message_to_json_bytes(inhalt))


class _Befehle:
    """Befehlsliste einer eingeschränkten Verbindung."""

    def __init__(self, waechter: Waechter, echt: Mapping[str, Any]) -> None:
        self.waechter = waechter
        self.echt = echt

    def get(self, name: str, sonst: Any = None) -> Any:
        """Jeder Befehl läuft durch den Wächter, auch später hinzugekommene."""
        if (eintrag := self.echt.get(name)) is None:
            return sonst
        handler, schema = eintrag
        return partial(self.waechter.ws_befehl, name, handler), schema

    def __contains__(self, name: object) -> bool:
        return name in self.echt

    def __getitem__(self, name: str) -> Any:
        if (eintrag := self.get(name)) is None:
            raise KeyError(name)
        return eintrag

    def __iter__(self) -> Any:
        return iter(self.echt)


class Waechter:
    """Prüft jeden Zugriff von Benutzern mit Rolle."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Vorbereiten."""
        self.hass = hass
        self.rechte: dict[str, Rechte] = {}
        self.protokoll: deque[dict[str, Any]] = deque(maxlen=PROTOKOLL_MAX)
        self.bei_ablehnung: Callable[[], None] | None = None
        self.probleme: list[str] = []
        self._verbindungen: dict[str, set[ActiveConnection]] = {}
        self._rueckbau: list[Callable[[], None]] = []

    # -- Ein- und Ausbau -----------------------------------------------------------

    @callback
    def einbauen(self) -> None:
        """An allen vier Stellen einhängen."""
        self.hass.data[DATEN_WAECHTER] = self
        for name, schritt in (
            ("Aktionen", self._baue_aktionen),
            ("WebSocket", self._baue_websocket),
            ("HTTP", self._baue_http),
            ("Companion-App", self._baue_webhook),
        ):
            try:
                schritt()
            except Exception:
                _LOGGER.exception("Schutzschicht „%s“ ließ sich nicht einbauen", name)

    @callback
    def ausbauen(self) -> None:
        """Alles auf den Stand vor dem Einbau bringen."""
        for schritt in reversed(self._rueckbau):
            try:
                schritt()
            except Exception:
                _LOGGER.exception("Schutzschicht ließ sich nicht sauber ausbauen")
        self._rueckbau.clear()
        self.hass.data.pop(DATEN_WAECHTER, None)

    def _baue_aktionen(self) -> None:
        original = ServiceRegistry.async_call
        erwartet = [
            "self", "domain", "service", "service_data", "blocking", "context", "target",
            "return_response",
        ]  # fmt: skip
        if list(inspect.signature(original).parameters) != erwartet:
            raise RuntimeError("ServiceRegistry.async_call hat sich geändert")

        async def async_call(
            registry: ServiceRegistry,
            domain: str,
            service: str,
            service_data: dict[str, Any] | None = None,
            blocking: bool = False,
            context: Context | None = None,
            target: dict[str, Any] | None = None,
            return_response: bool = False,
        ) -> Any:
            waechter: Waechter | None = registry._hass.data.get(DATEN_WAECHTER)
            rechte = (
                waechter.rechte.get(context.user_id)
                if waechter is not None and context is not None and context.user_id
                else None
            )
            if rechte is None:
                return await original(
                    registry, domain, service, service_data, blocking, context, target, return_response
                )
            tiefe = _TIEFE.get()
            stufe = tiefe[1] if tiefe is not None and tiefe[0] == rechte.benutzer_id else 0
            if stufe == 0:
                waechter.pruefe_aktion(rechte, domain, service, service_data, target, context)
            marke = _TIEFE.set((rechte.benutzer_id, stufe + 1))
            try:
                return await original(
                    registry, domain, service, service_data, blocking, context, target, return_response
                )
            finally:
                _TIEFE.reset(marke)

        async_call._rollen_rechte = True  # type: ignore[attr-defined]
        ServiceRegistry.async_call = async_call  # type: ignore[method-assign]

        def zurueck() -> None:
            if ServiceRegistry.async_call is async_call:
                ServiceRegistry.async_call = original  # type: ignore[method-assign]

        self._rueckbau.append(zurueck)

    def _baue_websocket(self) -> None:
        original = ActiveConnection.async_handle
        if "handlers" not in ActiveConnection.__slots__ or "user" not in ActiveConnection.__slots__:
            raise RuntimeError("ActiveConnection hat sich geändert")

        @callback
        def async_handle(verbindung: ActiveConnection, msg: Any) -> None:
            waechter: Waechter | None = verbindung.hass.data.get(DATEN_WAECHTER)
            if waechter is not None:
                waechter.binde(verbindung)
            original(verbindung, msg)

        async_handle._rollen_rechte = True  # type: ignore[attr-defined]
        ActiveConnection.async_handle = async_handle  # type: ignore[method-assign]

        def zurueck() -> None:
            if ActiveConnection.async_handle is async_handle:
                ActiveConnection.async_handle = original  # type: ignore[method-assign]

        self._rueckbau.append(zurueck)

    def _baue_http(self) -> None:
        app = self.hass.http.app
        if not isinstance(getattr(app, "_middlewares_handlers", None), tuple):
            if app.frozen:
                raise RuntimeError("aiohttp hat sich geändert")
            # Der Webserver läuft noch nicht: ganz normal anmelden.
            app.middlewares.append(self._http_schicht())
            return
        eintrag = (self._http_schicht(), True)
        # Vorne in der Liste heißt: nach der Anmeldung, direkt vor der Zieladresse.
        app._middlewares_handlers = (eintrag, *app._middlewares_handlers)
        app._run_middlewares = True
        web_app._cached_build_middleware.cache_clear()

        def zurueck() -> None:
            app._middlewares_handlers = tuple(e for e in app._middlewares_handlers if e is not eintrag)
            web_app._cached_build_middleware.cache_clear()

        self._rueckbau.append(zurueck)

    def _http_schicht(self) -> Any:
        hass = self.hass

        @web.middleware
        async def rollen_rechte(request: web.Request, handler: Any) -> web.StreamResponse:
            waechter: Waechter | None = hass.data.get(DATEN_WAECHTER)
            benutzer = request.get("hass_user")
            if waechter is not None and benutzer is not None:
                rechte = waechter.rechte.get(benutzer.id)
                if rechte is not None and (grund := waechter.pruefe_http(rechte, request)):
                    if waechter.ablehnen(
                        rechte, "http", f"{request.method} {request.path}", grund, request.remote
                    ):
                        return web.json_response({"message": f"Keine Berechtigung: {grund}"}, status=403)
            return await handler(request)

        return rollen_rechte

    def _baue_webhook(self) -> None:
        if "mobile_app" not in self.hass.config.components:
            return
        from homeassistant.components.mobile_app.webhook import WEBHOOK_COMMANDS  # noqa: PLC0415

        hass = self.hass

        def huelle(art: str, original: Any) -> Any:
            async def geprueft(hass_: HomeAssistant, eintrag: Any, daten: dict[str, Any]) -> Any:
                waechter: Waechter | None = hass.data.get(DATEN_WAECHTER)
                rechte = waechter.rechte.get(eintrag.data.get("user_id")) if waechter else None
                if rechte is not None:
                    request = current_request.get()
                    adresse = request.remote if request is not None else None
                    grund = waechter.pruefe_webhook(rechte, art, daten, adresse)
                    if grund and waechter.ablehnen(rechte, "app", art, grund, adresse):
                        return web.json_response(
                            {"success": False, "error": {"code": "unauthorized", "message": grund}},
                            status=403,
                        )
                return await original(hass_, eintrag, daten)

            geprueft._rollen_rechte = original  # type: ignore[attr-defined]
            return geprueft

        for art, original in list(WEBHOOK_COMMANDS.items()):
            if hasattr(original, "_rollen_rechte"):
                original = original._rollen_rechte  # noqa: PLW2901
            WEBHOOK_COMMANDS[art] = huelle(art, original)

        def zurueck() -> None:
            for art, handler in list(WEBHOOK_COMMANDS.items()):
                if hasattr(handler, "_rollen_rechte"):
                    WEBHOOK_COMMANDS[art] = handler._rollen_rechte

        self._rueckbau.append(zurueck)

    @callback
    def selbsttest(self) -> list[str]:
        """Prüfen, ob alle Schichten sitzen."""
        probleme = []
        if not hasattr(ServiceRegistry.async_call, "_rollen_rechte"):
            probleme.append("Aktionsaufrufe werden nicht geprüft")
        if not hasattr(ActiveConnection.async_handle, "_rollen_rechte"):
            probleme.append("WebSocket-Befehle werden nicht geprüft")
        schichten = [getattr(m, "__name__", "") for m, _ in self.hass.http.app._middlewares_handlers or ()]
        if not schichten or schichten[0] != "rollen_rechte":
            probleme.append("HTTP-Adressen werden nicht geprüft")
        if "mobile_app" in self.hass.config.components:
            from homeassistant.components.mobile_app.webhook import WEBHOOK_COMMANDS  # noqa: PLC0415

            if not all(hasattr(h, "_rollen_rechte") for h in WEBHOOK_COMMANDS.values()):
                # Eine andere Integration hat sich danach eingehängt: wieder nach vorn.
                self._baue_webhook()
            if not all(hasattr(h, "_rollen_rechte") for h in WEBHOOK_COMMANDS.values()):
                probleme.append("Der Webhook der Companion-App wird nicht geprüft")
        self.probleme = probleme
        return probleme

    # -- Rechte und Verbindungen ------------------------------------------------------

    @callback
    def setze_rechte(self, rechte: dict[str, Rechte]) -> None:
        """Neue Rechte übernehmen und betroffene Verbindungen neu aufbauen."""
        alt = self.rechte
        self.rechte = rechte
        for benutzer_id in {*alt, *rechte}:
            if alt.get(benutzer_id) != rechte.get(benutzer_id):
                self.trenne(benutzer_id)

    @callback
    def trenne(self, benutzer_id: str) -> None:
        """Offene Verbindungen schließen, damit alte Abonnements enden.

        Die Anmeldung bleibt erhalten, die Oberfläche verbindet sich neu.
        """
        for verbindung in list(self._verbindungen.get(benutzer_id, ())):
            verbindung.async_auth_revoked()
        self.hass.async_create_task(self._trenne_uebrige(benutzer_id), eager_start=True)

    async def _trenne_uebrige(self, benutzer_id: str) -> None:
        """Auch Verbindungen aus der Zeit vor dem Einbau erreichen."""
        benutzer = await self.hass.auth.async_get_user(benutzer_id)
        rueckrufe = getattr(self.hass.auth, "_revoke_callbacks", None)
        if benutzer is None or not isinstance(rueckrufe, dict):
            return
        for token_id in benutzer.refresh_tokens:
            for rueckruf in list(rueckrufe.get(token_id, ())):
                if isinstance(getattr(rueckruf, "__self__", None), ActiveConnection):
                    rueckruf()

    @callback
    def binde(self, verbindung: ActiveConnection) -> None:
        """Verbindung passend zum Benutzer mit oder ohne Prüfung führen."""
        rechte = self.rechte.get(verbindung.user.id)
        if rechte is None:
            if isinstance(verbindung.handlers, _Befehle):
                verbindung.handlers = verbindung.handlers.echt
            return
        if not isinstance(verbindung.handlers, _Befehle):
            verbindung.handlers = _Befehle(self, verbindung.handlers)
        merker = self._verbindungen.setdefault(verbindung.user.id, set())
        if verbindung not in merker:
            merker.add(verbindung)
            verbindung.subscriptions[DOMAIN] = lambda: merker.discard(verbindung)

    # -- Protokoll ------------------------------------------------------------------------

    @callback
    def ablehnen(
        self,
        rechte: Rechte,
        art: str,
        was: str,
        grund: str,
        adresse: str | None,
        still: bool = False,
        detail: str = "",
    ) -> bool:
        """Ablehnung merken. Rückgabe: ob wirklich gesperrt wird."""
        if not still:
            for eintrag in self.protokoll:
                if (
                    eintrag["benutzer_id"] == rechte.benutzer_id
                    and eintrag["was"] == was
                    and eintrag["grund"] == grund
                    and eintrag["detail"] == detail
                    and eintrag["gesperrt"] == rechte.aktiv
                ):
                    eintrag["anzahl"] += 1
                    eintrag["zeit"] = time.time()
                    eintrag["netz"] = netz_von(adresse)
                    break
            else:
                self.protokoll.appendleft(
                    {
                        "zeit": time.time(),
                        "benutzer_id": rechte.benutzer_id,
                        "benutzer": rechte.name,
                        "art": art,
                        "was": was,
                        "grund": grund,
                        "detail": detail,
                        "netz": netz_von(adresse),
                        "gesperrt": rechte.aktiv,
                        "anzahl": 1,
                        "rollen": list(rechte.rollen),
                        "vorschlag": _vorschlag(art, was, grund),
                    }
                )
            if self.bei_ablehnung is not None:
                self.bei_ablehnung()
        return rechte.aktiv

    @staticmethod
    def zugang(rechte: Rechte, adresse: str | None) -> str | None:
        """Sperre und Zugangsweg prüfen."""
        if rechte.gesperrt:
            return "Dieses Konto ist gesperrt"
        if (netz := netz_von(adresse)) not in rechte.netze:
            weg = {
                NETZ_LOKAL: "das lokale Netz",
                NETZ_TAILSCALE: "Tailscale",
                NETZ_INTERNET: "das Internet",
            }[netz]
            return f"Zugriff über {weg} ist für diese Rolle nicht erlaubt"
        return None

    # -- 1. Aktionen --------------------------------------------------------------------------

    @callback
    def pruefe_aktion(
        self,
        rechte: Rechte,
        domain: str,
        service: str,
        daten: Mapping[str, Any] | None,
        ziel: Mapping[str, Any] | None,
        context: Context | None = None,
    ) -> None:
        """Aktionsaufruf eines Benutzers prüfen."""
        request = current_request.get()
        adresse = request.remote if request is not None else None
        name = f"{domain}.{service}".lower()
        grund = self.aktion_grund(rechte, name, {**(daten or {}), **(ziel or {})})
        if grund and self.ablehnen(rechte, "aktion", name, grund, adresse):
            raise Unauthorized(
                context=context, user_id=rechte.benutzer_id, permission="control", perm_category="entities"
            )

    @callback
    def aktion_grund(self, rechte: Rechte, name: str, daten: Mapping[str, Any]) -> str | None:
        """Warum eine Aktion nicht erlaubt ist, oder None."""
        if rechte.gesperrt:
            return "Dieses Konto ist gesperrt"
        if name in rechte.aktionen_gesperrt:
            return "Aktion ist für diese Rolle gesperrt"
        if name in AKTIONEN_FREI:
            return None
        domain, _, service = name.partition(".")
        eids = daten.get("entity_id")
        if eids == "all" or (isinstance(eids, (list, tuple, set)) and "all" in eids):
            return "„Alle Entitäten“ ist nicht erlaubt"
        ziele: set[str] = set()
        if any(daten.get(k) for k in _ZIELE):
            try:
                gefunden = async_extract_referenced_entity_ids(self.hass, TargetSelection(daten), False)
            except Exception:  # noqa: BLE001
                return "Ziel der Aktion ist ungültig"
            ziele = {str(e).strip().lower() for e in gefunden.referenced | gefunden.indirectly_referenced}
            if fehlt := sorted(e for e in ziele if not rechte.darf(e, BEDIENEN)):
                return f"Kein Recht zum Bedienen: {', '.join(fehlt[:5])}"
            if not ziele and daten.get("entity_id") not in (None, "none", [], ""):
                return "Ziel der Aktion ist unbekannt"

        if eintrag := rechte.aktionen.get(name):
            if eintrag.get("frei") or any(_gleich(erlaubt, daten) for erlaubt in eintrag.get("daten") or []):
                return None
        if domain == "script" and service not in ("turn_on", "turn_off", "toggle", "reload"):
            if rechte.darf(name, BEDIENEN):
                return None
            return "Skript ist nicht freigegeben"
        if ziele:
            if domain == "homeassistant":
                if service in ("turn_on", "turn_off", "toggle", "update_entity"):
                    return None
                return "Aktion ist nicht freigegeben"
            eintraege = er.async_get(self.hass).entities
            if all(
                e.partition(".")[0] == domain
                or ((r := eintraege.get(e)) is not None and r.platform == domain)
                for e in ziele
            ):
                return None
        return "Aktion ist nicht freigegeben"

    # -- 2. WebSocket ---------------------------------------------------------------------------

    @callback
    def ws_befehl(
        self, name: str, handler: Any, hass: HomeAssistant, verbindung: ActiveConnection, msg: dict[str, Any]
    ) -> None:
        """Einen Befehl prüfen, ausführen und die Antwort filtern."""
        rechte = self.rechte.get(verbindung.user.id)
        if rechte is None:
            handler(hass, verbindung, msg)
            return
        adresse = getattr(verbindung, "remote", None)
        still = False
        if grund := self.zugang(rechte, adresse):
            was = "Anmeldung"
        else:
            was = name
            grund = self.ws_grund(rechte, name, msg)
            still = name in WS_STILL or name in WS_GLOCKE
        detail = ""
        if grund and name in ("render_template", "subscribe_condition"):
            detail = str(msg.get("template") or json.dumps(msg.get("condition"), default=str))[:600]
        if grund and self.ablehnen(rechte, "websocket", was, grund, adresse, still, detail):
            verbindung.send_error(msg["id"], "unauthorized", f"Keine Berechtigung: {grund}")
            return
        if not rechte.aktiv:
            handler(hass, verbindung, msg)
            return
        ersatz = getattr(self, "_ws_" + name.replace("/", "_"), None)
        if ersatz is not None and name in WS_BESONDERS:
            ersatz(rechte, handler, hass, verbindung, msg)
            return
        handler(hass, verbindung, msg)

    @callback
    def ws_grund(self, rechte: Rechte, name: str, msg: Mapping[str, Any]) -> str | None:
        """Warum ein Befehl nicht erlaubt ist, oder None."""
        if name in WS_FREI:
            return None
        if recht := WS_ENTITAET.get(name):
            return self._entitaet_grund(rechte, msg.get("entity_id"), recht)
        if name in WS_BESONDERS:
            pruefung = getattr(self, "_grund_" + name.replace("/", "_"), None)
            return pruefung(rechte, msg) if pruefung is not None else None
        if name in WS_GLOCKE:
            return None if rechte.glocke else "Benachrichtigungen sind ausgeblendet"
        if name in rechte.befehle:
            # Von einer freigegebenen Karte benutzt oder von Hand erlaubt.
            eid = msg.get("entity_id")
            return self._entitaet_grund(rechte, eid, LESEN) if eid else None
        return "Befehl ist nicht freigegeben"

    @staticmethod
    def _entitaet_grund(rechte: Rechte, eid: Any, recht: str) -> str | None:
        ids = eid if isinstance(eid, (list, tuple, set)) else [eid]
        for e in ids:
            if not isinstance(e, str) or not rechte.darf(e, recht):
                return f"Kein Recht zum {'Bedienen' if recht == BEDIENEN else 'Sehen'}: {e}"
        return None

    def _grund_auth_sign_path(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        pfad = unquote(str(msg.get("path") or "").split("?", 1)[0])
        return self.pfad_grund(rechte, "GET", pfad)

    def _grund_frontend_get_system_data(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        schluessel = msg.get("key")
        if schluessel in SYSTEMDATEN_FREI or schluessel in rechte.systemdaten:
            return None
        return f"Gemeinsame Daten „{schluessel}“ sind nicht freigegeben"

    _grund_frontend_subscribe_system_data = _grund_frontend_get_system_data

    def _grund_lovelace_config(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        pfad = msg.get("url_path") or STANDARD_DASHBOARD
        if pfad in rechte.dashboards:
            return None
        return f"Dashboard „{pfad}“ ist nicht freigegeben"

    def _grund_config_entity_registry_get_entries(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        return None

    def _grund_logbook_event_stream(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        if msg.get("device_ids"):
            geraete = self._sichtbare_geraete(rechte)
            if any(g not in geraete for g in msg["device_ids"]):
                return "Gerät ist nicht freigegeben"
        if not msg.get("entity_ids"):
            return None if msg.get("device_ids") else "Aktivitäten nur für freigegebene Entitäten"
        return self._entitaet_grund(rechte, msg["entity_ids"], LESEN)

    def _grund_logbook_get_events(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        if msg.get("context_id"):
            return "Aktivitäten nur für freigegebene Entitäten"
        return self._grund_logbook_event_stream(rechte, msg)

    def _grund_recorder_statistic_during_period(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        return self._entitaet_grund(rechte, msg.get("statistic_id"), LESEN)

    def _grund_recorder_statistics_during_period(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        return self._entitaet_grund(rechte, msg.get("statistic_ids") or [None], LESEN)

    _grund_recorder_get_statistics_metadata = _grund_recorder_statistics_during_period

    def _grund_media_source_browse_media(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        kennung = unquote(str(msg.get("media_content_id") or ""))
        if any(m.startswith(kennung.rstrip("./") + "/") for m in rechte.medien) and kennung:
            return None  # Oberordner: die Antwort zeigt nur freigegebene Ordner.
        return self._medien_grund(rechte, kennung)

    def _grund_media_source_resolve_media(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        return self._medien_grund(rechte, str(msg.get("media_content_id") or ""))

    @staticmethod
    def _medien_grund(rechte: Rechte, kennung: str) -> str | None:
        kennung = unquote(kennung)
        if ".." not in kennung and any(kennung == m or kennung.startswith(m + "/") for m in rechte.medien):
            return None
        return "Medienordner ist nicht freigegeben"

    def _grund_render_template(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        vorlage = str(msg.get("template") or "")
        if not _hat_logik(vorlage):
            return None  # Reiner Text, etwa in einer Markdown-Karte.
        if vorlage_kennung(vorlage) not in rechte.vorlagen:
            return "Vorlage gehört zu keinem freigegebenen Reiter"
        # Variablen dürfen keine fremden Entitäten in eine erlaubte Vorlage bringen.
        return self._werte_grund(rechte, msg.get("variables") or {})

    def _grund_subscribe_condition(self, rechte: Rechte, msg: Mapping[str, Any]) -> str | None:
        """Die Oberfläche lässt HA damit die Sichtbarkeit von Karten auswerten."""
        return self._werte_grund(rechte, msg.get("condition"), bedingung=True)

    def _werte_grund(self, rechte: Rechte, wert: Any, bedingung: bool = False) -> str | None:
        """Alle Texte prüfen: nur freigegebene Entitäten und Vorlagen."""
        if isinstance(wert, Mapping):
            ziel = {k: wert[k] for k in _ZIELE[1:] if bedingung and wert.get(k)}
            if ziel:
                try:
                    gefunden = async_extract_referenced_entity_ids(self.hass, TargetSelection(ziel))
                except Exception:  # noqa: BLE001
                    return "Ziel der Bedingung ist ungültig"
                if grund := self._entitaet_grund(
                    rechte, sorted(gefunden.referenced | gefunden.indirectly_referenced), LESEN
                ):
                    return grund
            wert = wert.values()
        elif isinstance(wert, str):
            if _hat_logik(wert):
                if vorlage_kennung(wert) in rechte.vorlagen:
                    return None
                if bedingung:
                    return "Vorlage gehört zu keinem freigegebenen Reiter"
            for eid in _ENTITAET_IM_TEXT.findall(wert.lower()):
                if self.hass.states.get(eid) is not None and not rechte.darf(eid, LESEN):
                    return f"Kein Recht zum Sehen: {eid}"
            return None
        elif not isinstance(wert, (list, tuple, set)):
            # In Bedingungen stehen Vorlagen nach der Prüfung durch HA als Objekt.
            text = getattr(wert, "template", None)
            return self._werte_grund(rechte, text, bedingung) if isinstance(text, str) else None
        for teil in wert:
            if grund := self._werte_grund(rechte, teil, bedingung):
                return grund
        return None

    # Antworten, die gefiltert werden

    def _ws_media_source_browse_media(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        def filtern(antwort: Any) -> Any:
            if isinstance(antwort, dict) and isinstance(antwort.get("children"), list):
                antwort["children"] = [
                    k for k in antwort["children"]
                    if self._medien_grund(rechte, str(k.get("media_content_id") or "")) is None
                ]  # fmt: skip
            return antwort

        handler(hass, _Verbindung(v, msg["id"], filtern), msg)

    def _sichtbare_geraete(self, rechte: Rechte) -> set[str]:
        eintraege = er.async_get(self.hass).entities
        return {e.device_id for eid in rechte.lesen if (e := eintraege.get(eid)) is not None and e.device_id}

    def _ws_get_panels(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        def filtern(seiten: dict[str, Any]) -> dict[str, Any]:
            aus = {}
            for pfad, seite in seiten.items():
                if pfad in IMMER_SEITEN or pfad in rechte.dashboards or pfad in rechte.seiten:
                    aus[pfad] = seite
            return aus

        handler(hass, _Verbindung(v, msg["id"], filtern), msg)

    def _ws_lovelace_dashboards_list(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        handler(
            hass,
            _Verbindung(
                v, msg["id"], lambda liste: [d for d in liste if d.get("url_path") in rechte.dashboards]
            ),
            msg,
        )

    def _ws_lovelace_config(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        erlaubt = rechte.dashboards.get(msg.get("url_path") or STANDARD_DASHBOARD)

        def filtern(konfiguration: Any) -> Any:
            if not isinstance(konfiguration, dict) or not isinstance(konfiguration.get("views"), list):
                return konfiguration
            ansichten = []
            for nummer, ansicht in enumerate(konfiguration["views"]):
                if erlaubt is not None and reiter_schluessel(ansicht, nummer) not in erlaubt:
                    continue
                # Die Rolle entscheidet, nicht die Benutzerliste am Reiter.
                if isinstance(ansicht.get("visible"), list):
                    ansicht.pop("visible")
                ansichten.append(ansicht)
            konfiguration["views"] = ansichten
            return konfiguration

        handler(hass, _Verbindung(v, msg["id"], filtern), msg)

    def _ws_config_entity_registry_list(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        handler(
            hass,
            _Verbindung(v, msg["id"], lambda liste: [e for e in liste if e.get("entity_id") in rechte.lesen]),
            msg,
        )

    def _ws_config_entity_registry_list_for_display(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        def filtern(antwort: dict[str, Any]) -> dict[str, Any]:
            antwort["entities"] = [e for e in antwort.get("entities") or [] if e.get("ei") in rechte.lesen]
            return antwort

        handler(hass, _Verbindung(v, msg["id"], filtern), msg)

    def _ws_config_entity_registry_get_entries(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        handler(
            hass,
            _Verbindung(
                v, msg["id"], lambda antwort: {k: w for k, w in antwort.items() if k in rechte.lesen}
            ),
            msg,
        )

    def _ws_entity_source(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        self._ws_config_entity_registry_get_entries(rechte, handler, hass, v, msg)

    def _ws_config_device_registry_list(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        geraete = self._sichtbare_geraete(rechte)
        handler(
            hass, _Verbindung(v, msg["id"], lambda liste: [g for g in liste if g.get("id") in geraete]), msg
        )

    def _ws_person_list(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        eintraege = er.async_get(hass).entities
        personen = {
            e.unique_id for e in eintraege.values()
            if e.entity_id.startswith("person.") and e.entity_id in rechte.lesen
        }  # fmt: skip

        def filtern(antwort: dict[str, Any]) -> dict[str, Any]:
            return {k: [p for p in liste if p.get("id") in personen] for k, liste in antwort.items()}

        handler(hass, _Verbindung(v, msg["id"], filtern), msg)

    def _ws_recorder_list_statistic_ids(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        handler(
            hass,
            _Verbindung(
                v, msg["id"], lambda liste: [s for s in liste if s.get("statistic_id") in rechte.lesen]
            ),
            msg,
        )

    def _startseite(self, rechte: Rechte, wert: Any) -> Any:
        """Startseite auf ein freigegebenes Dashboard legen."""
        wert = dict(wert) if isinstance(wert, dict) else {}
        aktuell = wert.get("default_panel")
        erlaubt = set(rechte.dashboards) | rechte.seiten
        if rechte.startseite in erlaubt:
            if aktuell not in erlaubt:
                wert["default_panel"] = rechte.startseite
        elif aktuell not in erlaubt and rechte.dashboards:
            wert["default_panel"] = next(iter(rechte.dashboards))
        return wert

    def _ws_frontend_get_user_data(self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any) -> None:
        def filtern(antwort: Any) -> Any:
            if msg.get("key") == "core" and isinstance(antwort, dict):
                antwort["value"] = self._startseite(rechte, antwort.get("value"))
            elif "key" not in msg and isinstance(antwort, dict) and isinstance(antwort.get("value"), dict):
                antwort["value"]["core"] = self._startseite(rechte, antwort["value"].get("core"))
            return antwort

        handler(hass, _Verbindung(v, msg["id"], filtern, ereignisse=True), msg)

    def _ws_frontend_subscribe_user_data(
        self, rechte: Rechte, handler: Any, hass: Any, v: Any, msg: Any
    ) -> None:
        def filtern(antwort: Any) -> Any:
            if msg.get("key") == "core" and isinstance(antwort, dict) and "value" in antwort:
                antwort["value"] = self._startseite(rechte, antwort.get("value"))
            return antwort

        handler(hass, _Verbindung(v, msg["id"], filtern, ereignisse=True), msg)

    # -- 3. HTTP ------------------------------------------------------------------------------------

    @callback
    def pruefe_http(self, rechte: Rechte, request: web.Request) -> str | None:
        """Adresse eines angemeldeten Benutzers prüfen."""
        pfad = request.path
        if not pfad.startswith(("/api/", "/media/", "/ai_task/")):
            return None
        if pfad == "/api/websocket":
            return None  # Prüfung folgt je Befehl.
        return self.zugang(rechte, request.remote) or self.pfad_grund(rechte, request.method, pfad)

    @callback
    def pfad_grund(self, rechte: Rechte, methode: str, pfad: str) -> str | None:
        """Warum eine Adresse nicht erlaubt ist, oder None."""
        if ".." in pfad:
            return "Ungültige Adresse"
        if not pfad.startswith(("/api/", "/media/", "/ai_task/")):
            return None
        if methode in ("HEAD", "OPTIONS"):
            methode = "GET"
        for erlaubt, muster in _HTTP_FREI:
            if erlaubt in (methode, "*") and muster.match(pfad):
                return None
        for muster in _HTTP_ENTITAET:
            if treffer := muster.match(pfad):
                eid = treffer.group("eid").lower()
                recht = BEDIENEN if "/browse_media/" in pfad else LESEN
                return self._entitaet_grund(rechte, eid, recht)
        if pfad.startswith("/media/"):
            teile = pfad.removeprefix("/media/")
            return self._medien_grund(rechte, f"media-source://media_source/{teile}")
        for frei in rechte.http:
            if pfad == frei or (frei.endswith("/") and frei.count("/") > 2 and pfad.startswith(frei)):
                return None
        return "Adresse ist nicht freigegeben"

    # -- 4. Webhook der Companion-App ------------------------------------------------------------------

    @callback
    def pruefe_webhook(self, rechte: Rechte, art: str, daten: Any, adresse: str | None) -> str | None:
        """Aufrufe prüfen, die nur die Webhook-Kennung des Geräts brauchen."""
        daten = daten if isinstance(daten, Mapping) else {}
        # Standort und Sensoren dürfen auch bei gesperrtem Konto kommen:
        # Ein verlorenes Tablet soll sich weiter orten lassen.
        if art in ("update_location", "update_sensor_states", "register_sensor", "update_registration",
                   "enable_encryption", "get_config"):  # fmt: skip
            return None
        if grund := self.zugang(rechte, adresse):
            return grund
        if art == "call_service":
            return None  # prüft pruefe_aktion
        if art == "fire_event":
            ereignis = str(daten.get("event_type") or "")
            if ereignis.startswith(_EREIGNISSE_DER_APP):
                return None
            return f"Ereignis „{ereignis}“ ist nicht freigegeben"
        if art == "render_template":
            for vorlage in (daten.get("templates") or daten).values():
                text = vorlage.get("template") if isinstance(vorlage, Mapping) else None
                if vorlage_kennung(str(text or "")) not in rechte.vorlagen:
                    return "Vorlage gehört zu keinem freigegebenen Reiter"
            return None
        if art == "stream_camera":
            return self._entitaet_grund(rechte, daten.get("camera_entity_id"), LESEN)
        if art in ("get_zones", "scan_tag"):
            return None
        return "Funktion der App ist nicht freigegeben"


def _vorschlag(art: str, was: str, grund: str) -> dict[str, Any] | None:
    """Womit sich eine Ablehnung in der Rolle freigeben ließe."""
    if treffer := re.match(r"Kein Recht zum (Bedienen|Sehen): (.+)$", grund):
        ids = [e.strip() for e in treffer.group(2).split(",")]
        if all(re.match(r"^[a-z_]+\.[a-z0-9_]+$", e) for e in ids):
            recht = BEDIENEN if treffer.group(1) == "Bedienen" else LESEN
            return {"feld": "ausnahmen", "werte": ids, "recht": recht}
        return None
    if art == "aktion" and grund in ("Aktion ist nicht freigegeben", "Skript ist nicht freigegeben"):
        return {"feld": "aktionen", "werte": [was]}
    if art == "websocket" and grund == "Befehl ist nicht freigegeben":
        return {"feld": "befehle", "werte": [was]}
    if art == "http" and grund == "Adresse ist nicht freigegeben":
        return {"feld": "http", "werte": [was.partition(" ")[2]]}
    return None


def _hat_logik(text: str) -> bool:
    """Ob Jinja darin etwas auswertet."""
    return "{{" in text or "{%" in text or "{#" in text


def _normal(wert: Any) -> Any:
    """Werte vergleichbar machen; ein einzelnes Ziel gleicht einer Liste mit einem."""
    if isinstance(wert, Mapping):
        return {str(k): _normal(v) for k, v in wert.items()}
    if isinstance(wert, (list, tuple, set)):
        liste = [_normal(v) for v in wert]
        return liste[0] if len(liste) == 1 else liste
    return str(wert) if isinstance(wert, (int, float)) and not isinstance(wert, bool) else wert


def _gleich(erlaubt: Mapping[str, Any], daten: Mapping[str, Any]) -> bool:
    """Ob ein Aufruf genau den hinterlegten Daten entspricht."""
    return _normal(erlaubt) == _normal(daten)


def vereinige(mengen: Iterable[Iterable[str]]) -> frozenset[str]:
    """Mehrere Mengen zusammenlegen."""
    return frozenset(x for m in mengen for x in m)
