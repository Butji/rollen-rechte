"""Liest aus Karten-Skripten (JavaScript), was eine einzelne Karte benötigt.

Eine Ressource enthält oft viele Karten. Damit ein Reiter nur die Rechte
seiner eigenen Karten bekommt, wird die Datei in ihre Deklarationen zerlegt
und ab der Klasse der Karte nur das verfolgt, was sie wirklich benutzt.

Lässt sich eine Datei nicht sauber zerlegen, gilt die ganze Datei als
benutzt. Dann sind es eher zu viele Rechte, und ein Hinweis macht das sichtbar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

PLATZHALTER = "\0"

_WORT = re.compile(r"[A-Za-z_$][\w$]*")
_ZAHL = re.compile(r"\d[\w.]*")
_ELEMENT = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")
_ELEMENT_IN_TEXT = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+")
_REGEX_NACH_WORT = {
    "return", "typeof", "case", "in", "of", "delete", "void", "throw", "new",
    "else", "do", "yield", "await",
}  # fmt: skip


class NichtZerlegbar(Exception):
    """Die Datei passt nicht zu dem, was der Zerleger versteht."""


@dataclass(slots=True)
class Zeichen:
    """Ein Bestandteil des Quelltexts."""

    art: str  # wort, text, zeichen
    wert: str
    ebene: int = 0
    block: int = 0


@dataclass
class Fund:
    """Was ein Stück Quelltext benutzt."""

    texte: set[str] = field(default_factory=set)
    dienste: set[tuple[str, str]] = field(default_factory=set)
    dienst_domains: set[str] = field(default_factory=set)
    dienst_variabel: bool = False

    def dazu(self, anderer: Fund) -> None:
        """Einen weiteren Fund aufnehmen."""
        self.texte |= anderer.texte
        self.dienste |= anderer.dienste
        self.dienst_domains |= anderer.dienst_domains
        self.dienst_variabel = self.dienst_variabel or anderer.dienst_variabel


def _zerlege(quelle: str) -> list[Zeichen]:
    """Quelltext in Bestandteile zerlegen."""
    aus: list[Zeichen] = []
    n = len(quelle)

    def regex_moeglich() -> bool:
        if not aus:
            return True
        letztes = aus[-1]
        if letztes.art == "text":
            return False
        if letztes.art == "wort":
            return letztes.wert in _REGEX_NACH_WORT
        return letztes.wert not in (")", "]", "}")

    def lies(i: int, ende: str | None) -> int:
        """Bis zum schließenden Zeichen lesen, Rückgabe: Stelle danach."""
        tiefe = 0
        while i < n:
            c = quelle[i]
            if c in " \t\r\n\ufeff":
                i += 1
                continue
            if c == "/" and i + 1 < n and quelle[i + 1] == "/":
                j = quelle.find("\n", i)
                i = n if j < 0 else j
                continue
            if c == "/" and i + 1 < n and quelle[i + 1] == "*":
                j = quelle.find("*/", i + 2)
                if j < 0:
                    raise NichtZerlegbar("Kommentar ohne Ende")
                i = j + 2
                continue
            if c in "\"'":
                teile = []
                j = i + 1
                while j < n and quelle[j] != c:
                    if quelle[j] == "\\":
                        folge = quelle[j + 1] if j + 1 < n else ""
                        teile.append({"n": "\n", "t": "\t", "r": ""}.get(folge, folge))
                        j += 2
                        continue
                    if quelle[j] == "\n":
                        raise NichtZerlegbar("Text ohne Ende")
                    teile.append(quelle[j])
                    j += 1
                if j >= n:
                    raise NichtZerlegbar("Text ohne Ende")
                aus.append(Zeichen("text", "".join(teile)))
                i = j + 1
                continue
            if c == "`":
                teile = []
                platz = len(aus)
                j = i + 1
                while True:
                    if j >= n:
                        raise NichtZerlegbar("Vorlage ohne Ende")
                    d = quelle[j]
                    if d == "\\":
                        folge = quelle[j + 1] if j + 1 < n else ""
                        teile.append({"n": "\n", "t": "\t"}.get(folge, folge))
                        j += 2
                    elif d == "`":
                        j += 1
                        break
                    elif d == "$" and j + 1 < n and quelle[j + 1] == "{":
                        teile.append(PLATZHALTER)
                        aus.append(Zeichen("zeichen", "("))
                        j = lies(j + 2, "}")
                        aus.append(Zeichen("zeichen", ")"))
                    else:
                        teile.append(d)
                        j += 1
                aus.insert(platz, Zeichen("text", "".join(teile)))
                # Damit danach ein Schrägstrich als Division gilt.
                aus.append(Zeichen("text", ""))
                i = j
                continue
            if c == "/" and regex_moeglich():
                j = i + 1
                klasse = False
                while j < n:
                    d = quelle[j]
                    if d == "\\":
                        j += 2
                        continue
                    if d == "\n":
                        raise NichtZerlegbar("Muster ohne Ende")
                    if d == "[":
                        klasse = True
                    elif d == "]":
                        klasse = False
                    elif d == "/" and not klasse:
                        break
                    j += 1
                j += 1
                while j < n and quelle[j].isalpha():
                    j += 1
                aus.append(Zeichen("text", ""))
                i = j
                continue
            if treffer := _WORT.match(quelle, i):
                aus.append(Zeichen("wort", treffer.group()))
                i = treffer.end()
                continue
            if treffer := _ZAHL.match(quelle, i):
                aus.append(Zeichen("text", ""))
                i = treffer.end()
                continue
            if c in "([{":
                tiefe += 1
            elif c in ")]}":
                if tiefe == 0:
                    if ende == c:
                        return i + 1
                    raise NichtZerlegbar(f"Unerwartetes {c}")
                tiefe -= 1
            aus.append(Zeichen("zeichen", c))
            i += 1
        if ende is not None or tiefe:
            raise NichtZerlegbar("Klammer ohne Ende")
        return i

    lies(0, None)

    ebene = 0
    bloecke = [0]
    zaehler = 0
    for z in aus:
        if z.art == "zeichen" and z.wert in "([{":
            z.ebene, z.block = ebene, bloecke[-1]
            ebene += 1
            zaehler += 1
            bloecke.append(zaehler)
        elif z.art == "zeichen" and z.wert in ")]}":
            ebene -= 1
            bloecke.pop()
            z.ebene, z.block = ebene, bloecke[-1]
        else:
            z.ebene, z.block = ebene, bloecke[-1]
    return aus


def _ende_der_deklaration(z: list[Zeichen], i: int) -> int:
    """Stelle nach der Deklaration, die bei i beginnt."""
    ebene = z[i].ebene
    wort = z[i].wert
    j = i + 1
    if wort in ("class", "function", "async"):
        while j < len(z):
            if z[j].art == "zeichen" and z[j].wert == "}" and z[j].ebene == ebene:
                return j + 1
            j += 1
        return j
    while j < len(z):
        if z[j].ebene < ebene:
            return j
        if z[j].art == "zeichen" and z[j].wert == ";" and z[j].ebene == ebene:
            return j + 1
        if (
            z[j].art == "wort"
            and z[j].ebene == ebene
            and z[j].wert in ("class", "const", "let", "var", "function")
            and z[j - 1].art == "zeichen"
            and z[j - 1].wert == "}"
        ):
            return j
        j += 1
    return j


def _fund(z: list[Zeichen]) -> Fund:
    """Texte und Aktionsaufrufe eines Abschnitts sammeln."""
    fund = Fund()
    for i, t in enumerate(z):
        if t.art == "text" and t.wert:
            fund.texte.add(t.wert)
        elif t.art == "wort" and t.wert == "callService":
            arg = z[i + 2] if i + 2 < len(z) and z[i + 1].wert == "(" else None
            if arg is None:
                continue
            if arg.art != "text" or not arg.wert or PLATZHALTER in arg.wert:
                fund.dienst_variabel = True
                continue
            fund.dienst_domains.add(arg.wert)
            zweites = z[i + 4] if i + 4 < len(z) and z[i + 3].wert == "," else None
            danach = z[i + 5].wert if i + 5 < len(z) else ""
            if (
                zweites is not None
                and zweites.art == "text"
                and zweites.wert
                and PLATZHALTER not in zweites.wert
                and danach in (",", ")")
            ):
                fund.dienste.add((arg.wert, zweites.wert))
            else:
                fund.dienst_domains.add(arg.wert)
    return fund


class Datei:
    """Eine zerlegte Ressource."""

    def __init__(self, quelle: str) -> None:
        """Quelltext zerlegen."""
        self.vollstaendig = True
        self.elemente: dict[str, str] = {}
        self.globale: dict[str, set[str]] = {}
        self._namen: dict[str, tuple[Fund, set[str], set[str]]] = {}
        self._rest: tuple[Fund, set[str], set[str]] = (Fund(), set(), set())
        try:
            zeichen = _zerlege(quelle)
            self._ordne(zeichen)
        except NichtZerlegbar, RecursionError, IndexError:
            self.vollstaendig = False
            self._grob(quelle)

    def _grob(self, quelle: str) -> None:
        """Ersatz: alles in der Datei gilt für jede Karte darin."""
        fund = Fund()
        for treffer in re.finditer(r"\"([^\"\n\\]{1,400})\"|'([^'\n\\]{1,400})'|`([^`\\]{1,2000})`", quelle):
            text = next(g for g in treffer.groups() if g is not None)
            fund.texte.add(re.sub(r"\$\{[^}]*\}", PLATZHALTER, text))
        for treffer in re.finditer(r"callService\(\s*[\"']([\w]+)[\"']\s*,\s*(?:[\"'](\w+)[\"'])?", quelle):
            fund.dienst_domains.add(treffer.group(1))
            if treffer.group(2):
                fund.dienste.add((treffer.group(1), treffer.group(2)))
        fund.dienst_variabel = "callService(" in quelle
        self._namen = {"*": (fund, set(), set())}
        for text in list(fund.texte):
            if _ELEMENT.match(text):
                self.elemente.setdefault(text, "*")

    def _ordne(self, z: list[Zeichen]) -> None:
        """Deklarationen finden und Karten ihren Klassen zuordnen."""
        # Ebenen, auf denen Klassen stehen: Datei selbst oder ein Hüllblock.
        bloecke = {
            t.block
            for i, t in enumerate(z)
            if t.art == "wort"
            and t.wert == "class"
            and (i == 0 or z[i - 1].wert not in (".", "?."))
            and i + 1 < len(z)
            and z[i + 1].art == "wort"
        }
        bloecke.add(0)
        abschnitte: list[tuple[int, int, list[str]]] = []
        belegt = [False] * len(z)
        i = 0
        while i < len(z):
            t = z[i]
            if (
                t.art == "wort"
                and t.block in bloecke
                and t.wert in ("class", "function", "async", "const", "let", "var")
                and (i == 0 or z[i - 1].wert not in (".", "?.", "("))
            ):
                if t.wert == "async" and (i + 1 >= len(z) or z[i + 1].wert != "function"):
                    i += 1
                    continue
                ende = _ende_der_deklaration(z, i)
                namen = self._deklarierte(z, i, ende)
                # Ein Hüllblock um Klassen darf nicht als Ganzes zählen.
                if namen and not any(
                    z[k].block in bloecke and z[k].wert == "class" and z[k].ebene > t.ebene
                    for k in range(i + 1, ende)
                    if z[k].art == "wort"
                ):
                    abschnitte.append((i, ende, namen))
                    for k in range(i, ende):
                        belegt[k] = True
                    i = ende
                    continue
            i += 1

        alle = {name for _, _, namen in abschnitte for name in namen}
        for start, ende, namen in abschnitte:
            teil = z[start:ende]
            eintrag = (_fund(teil), self._bezuege(teil, alle) - set(namen), self._fenster(teil))
            for name in namen:
                if name in self._namen:
                    alt = self._namen[name]
                    alt[0].dazu(eintrag[0])
                    self._namen[name] = (alt[0], alt[1] | eintrag[1], alt[2] | eintrag[2])
                else:
                    self._namen[name] = eintrag

        rest = [t for i, t in enumerate(z) if not belegt[i]]
        self._rest = (_fund(rest), set(), self._fenster(rest))

        # Kartennamen: ein Elementname, auf den der Name einer Klasse folgt.
        for i, t in enumerate(z):
            if t.art != "text" or not _ELEMENT.match(t.wert):
                continue
            for k in range(i + 1, min(i + 4, len(z))):
                if z[k].art == "wort":
                    if z[k].wert in alle and z[k].wert[:1].isupper():
                        self.elemente.setdefault(t.wert, z[k].wert)
                    break
                if z[k].wert not in (",", ":", "]"):
                    break

        # window.NAME = ... : andere Dateien greifen darauf zu.
        for i, t in enumerate(z):
            if (
                t.art == "wort"
                and t.wert == "window"
                and i + 3 < len(z)
                and z[i + 1].wert == "."
                and z[i + 3].wert == "="
                and z[i + 4 if i + 4 < len(z) else i + 3].wert != "="
            ):
                ende = i + 4
                while ende < len(z) and not (
                    (z[ende].wert == ";" and z[ende].ebene == t.ebene) or z[ende].ebene < t.ebene
                ):
                    ende += 1
                self.globale.setdefault(z[i + 2].wert, set()).update(self._bezuege(z[i + 4 : ende], alle))

    @staticmethod
    def _deklarierte(z: list[Zeichen], i: int, ende: int) -> list[str]:
        """Namen, die eine Deklaration einführt."""
        wort = z[i].wert
        if wort == "async":
            i += 1
            wort = "function"
        if wort in ("class", "function"):
            j = i + 1
            if j < ende and z[j].wert == "*":
                j += 1
            return [z[j].wert] if j < ende and z[j].art == "wort" else []
        namen: list[str] = []
        ebene = z[i].ebene
        erwartet = True
        j = i + 1
        while j < ende:
            t = z[j]
            if erwartet:
                if t.art == "wort":
                    namen.append(t.wert)
                elif t.wert in ("{", "["):
                    # Zerlegende Zuweisung: alle Namen darin aufnehmen.
                    j += 1
                    while j < ende and not (z[j].wert in ("}", "]") and z[j].ebene == ebene):
                        if z[j].art == "wort":
                            namen.append(z[j].wert)
                        j += 1
                erwartet = False
            elif t.wert == "," and t.ebene == ebene:
                erwartet = True
            j += 1
        return namen

    @staticmethod
    def _bezuege(teil: list[Zeichen], alle: set[str]) -> set[str]:
        """Welche Deklarationen der Datei ein Abschnitt benutzt."""
        return {
            t.wert
            for i, t in enumerate(teil)
            if t.art == "wort"
            and t.wert in alle
            and (i == 0 or teil[i - 1].wert != "." or (i > 1 and teil[i - 2].wert == "."))
        }

    @staticmethod
    def _fenster(teil: list[Zeichen]) -> set[str]:
        """Welche globalen Namen (window.X) ein Abschnitt benutzt."""
        return {
            teil[i + 2].wert
            for i, t in enumerate(teil)
            if t.art == "wort"
            and t.wert == "window"
            and i + 2 < len(teil)
            and teil[i + 1].wert == "."
            and teil[i + 2].art == "wort"
        }

    def huelle(self, namen: set[str]) -> tuple[Fund, set[str]]:
        """Alles, was von diesen Deklarationen aus erreichbar ist."""
        fund = Fund()
        fenster: set[str] = set()
        offen = list(namen)
        gesehen: set[str] = set()
        while offen:
            name = offen.pop()
            if name in gesehen or name not in self._namen:
                continue
            gesehen.add(name)
            teil, weiter, fremd = self._namen[name]
            fund.dazu(teil)
            fenster |= fremd
            offen.extend(weiter - gesehen)
        return fund, fenster


class Bibliothek:
    """Alle Ressourcen zusammen."""

    def __init__(self) -> None:
        """Leere Bibliothek anlegen."""
        self._dateien: dict[str, Datei] = {}
        self._funde: dict[str, tuple[Fund, bool]] = {}

    def setze(self, dateien: dict[str, Datei]) -> None:
        """Den Bestand austauschen."""
        self._dateien = dateien
        self._funde = {}

    def kennt(self, element: str) -> bool:
        """Ob eine Ressource diese Karte enthält."""
        return any(element in d.elemente for d in self._dateien.values())

    def fund(self, element: str) -> tuple[Fund, bool] | None:
        """Was eine Karte samt der Karten darin benutzt; False = nur grob ermittelt."""
        if element in self._funde:
            return self._funde[element]
        if not self.kennt(element):
            return None
        gesamt = Fund()
        genau = True
        offen_elemente = [element]
        gesehen_elemente: set[str] = set()
        gesehen_fenster: set[str] = set()
        while offen_elemente:
            name = offen_elemente.pop()
            if name in gesehen_elemente:
                continue
            gesehen_elemente.add(name)
            for datei in self._dateien.values():
                if name not in datei.elemente:
                    continue
                genau = genau and datei.vollstaendig
                fund, fenster = datei.huelle({datei.elemente[name]})
                teile = [fund]
                offen_fenster = list(fenster)
                while offen_fenster:
                    glob = offen_fenster.pop()
                    if glob in gesehen_fenster:
                        continue
                    gesehen_fenster.add(glob)
                    for andere in self._dateien.values():
                        if glob in andere.globale:
                            mehr, fenster_mehr = andere.huelle(andere.globale[glob])
                            teile.append(mehr)
                            offen_fenster.extend(fenster_mehr)
                for teil in teile:
                    gesamt.dazu(teil)
                    for text in teil.texte:
                        if "-" not in text:
                            continue
                        # Auch Karten in HTML-Schnipseln: <bma-trupp-card …>
                        for kandidat in _ELEMENT_IN_TEXT.findall(text):
                            if kandidat not in gesehen_elemente and self.kennt(kandidat):
                                offen_elemente.append(kandidat)
                break
        self._funde[element] = (gesamt, genau)
        return self._funde[element]
