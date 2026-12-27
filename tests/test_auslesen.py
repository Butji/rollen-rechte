"""Prüft Kartenzerleger und Vorlagenvergleich ohne Home Assistant.

Aufruf: python -m unittest discover tests
"""

import ast
import importlib.util
from pathlib import Path
import sys
import unittest

ORDNER = Path(__file__).parent.parent / "custom_components" / "rollen_rechte"


def _lade(name):
    spec = importlib.util.spec_from_file_location(name, ORDNER / f"{name}.py")
    modul = importlib.util.module_from_spec(spec)
    sys.modules[name] = modul
    spec.loader.exec_module(modul)
    return modul


js_scan = _lade("js_scan")

KARTEN = r"""
// Zwei Karten in einer Datei, die sich eine Hilfsfunktion teilen
(() => {
  const SENSOR = "sensor.buch";
  const zeit = (t) => `${t}`.replace(/"\/[)}]/g, "");
  class Liste extends HTMLElement {
    set hass(h) { this.textContent = zeit(h.states[SENSOR].state); }
  }
  class Verwaltung extends HTMLElement {
    weg(nr) { this._h.callService("script", "buch_bearbeiten", { nr }); }
    set hass(h) { this._h = h; this.innerHTML = `<buch-liste></buch-liste>`; }
  }
  for (const [n, k] of [["buch-liste", Liste], ["buch-verwaltung", Verwaltung]]) customElements.define(n, k);
})();
"""


class KartenTest(unittest.TestCase):
    """Jede Karte bekommt nur ihre eigenen Rechte."""

    def setUp(self):
        self.bibliothek = js_scan.Bibliothek()
        self.bibliothek.setze({"a": js_scan.Datei(KARTEN)})

    def test_zerlegbar(self):
        self.assertTrue(js_scan.Datei(KARTEN).vollstaendig)

    def test_liste_ohne_skript(self):
        fund, genau = self.bibliothek.fund("buch-liste")
        self.assertTrue(genau)
        self.assertIn("sensor.buch", fund.texte)
        self.assertEqual(fund.dienste, set())

    def test_verwaltung_samt_eingebetteter_karte(self):
        fund, _ = self.bibliothek.fund("buch-verwaltung")
        self.assertEqual(fund.dienste, {("script", "buch_bearbeiten")})
        self.assertIn("sensor.buch", fund.texte)

    def test_unbekannte_karte(self):
        self.assertIsNone(self.bibliothek.fund("gibt-es-nicht"))

    def test_kaputte_datei_wird_grob_gelesen(self):
        datei = js_scan.Datei(
            'class A { x() { "sensor.a"; callService("light","turn_on") }  customElements.define("a-b", A)'
        )
        self.assertFalse(datei.vollstaendig)
        fund, _ = datei.huelle({datei.elemente["a-b"]})
        self.assertIn("sensor.a", fund.texte)


class VorlagenTest(unittest.TestCase):
    """Eine Vorlage gilt nur in den Formen, in denen Karten sie verschicken."""

    @classmethod
    def setUpClass(cls):
        # Nur die reinen Textfunktionen, der Rest des Moduls braucht Home Assistant.
        baum = ast.parse((ORDNER / "analyse.py").read_text("utf-8"))
        namen = {"vorlage_kennung", "vorlagen_aus", "_ende_jinja"}
        baum.body = [k for k in baum.body if isinstance(k, ast.FunctionDef) and k.name in namen]
        raum = {"hashlib": __import__("hashlib")}
        exec(compile(baum, "analyse", "exec"), raum)
        cls.kennung = staticmethod(raum["vorlage_kennung"])
        cls.formen = staticmethod(raum["vorlagen_aus"])

    def test_ganzer_text(self):
        self.assertIn(
            self.kennung("Stand {{ states('sensor.a') }} Uhr"),
            self.formen("Stand {{ states('sensor.a') }} Uhr"),
        )

    def test_teil_zwischen_javascript(self):
        text = ".a { color: {{ c }}; } ${state} .b { x: {% if '%}' == y %}1{% endif %} }"
        formen = self.formen(text)
        self.assertIn(self.kennung("{{ c }}"), formen)
        self.assertIn(self.kennung("{% if '%}' == y %}1{% endif %}"), formen)

    def test_abwandlung_zaehlt_nicht(self):
        self.assertNotIn(self.kennung("{{ states('cover.tor') }}"), self.formen("{{ states('sensor.a') }}"))


class SichtbarkeitTest(unittest.TestCase):
    """Eine Karte fällt nur weg, wenn sie für keinen Benutzer der Rolle erscheint."""

    ADMIN = {"condition": "user", "users": ["admin", "chef"]}

    @classmethod
    def setUpClass(cls):
        baum = ast.parse((ORDNER / "analyse.py").read_text("utf-8"))
        namen = {"bedingung_trifft", "bedingungen_treffen", "ist_ausgeblendet"}
        baum.body = [k for k in baum.body if isinstance(k, ast.FunctionDef) and k.name in namen]
        abc = __import__("collections.abc").abc
        raum = {"Mapping": abc.Mapping, "Iterable": abc.Iterable, "Any": object}
        exec(compile(baum, "analyse", "exec"), raum)
        cls.weg = staticmethod(raum["ist_ausgeblendet"])
        cls.trifft = staticmethod(raum["bedingungen_treffen"])

    def test_nur_fuer_andere_benutzer(self):
        self.assertTrue(self.weg({"type": "tile", "visibility": [self.ADMIN]}, ["tablet"]))

    def test_einer_der_rolle_sieht_sie(self):
        self.assertFalse(self.weg({"visibility": [self.ADMIN]}, ["tablet", "chef"]))

    def test_ohne_benutzer_zaehlt_die_karte(self):
        self.assertFalse(self.weg({"visibility": [self.ADMIN]}, []))

    def test_ohne_bedingung(self):
        self.assertFalse(self.weg({"type": "tile"}, ["tablet"]))
        self.assertFalse(self.weg({"type": "tile", "visibility": []}, ["tablet"]))

    def test_zustand_laesst_es_offen(self):
        zustand = {"condition": "state", "entity": "sensor.a", "state": "on"}
        self.assertFalse(self.weg({"visibility": [zustand]}, ["tablet"]))
        self.assertIsNone(self.trifft([zustand, {"condition": "user", "users": ["tablet"]}], "tablet"))

    def test_zustand_und_fremde_benutzerliste(self):
        zustand = {"condition": "numeric_state", "entity": "sensor.a", "above": 3}
        self.assertTrue(self.weg({"visibility": [zustand, self.ADMIN]}, ["tablet"]))

    def test_oder(self):
        bildschirm = {"condition": "screen", "media_query": "(min-width: 800px)"}
        offen = {"condition": "or", "conditions": [self.ADMIN, bildschirm]}
        self.assertFalse(self.weg({"visibility": [offen]}, ["tablet"]))
        nur = {"condition": "or", "conditions": [self.ADMIN, {"condition": "user", "users": ["x"]}]}
        self.assertTrue(self.weg({"visibility": [nur]}, ["tablet"]))
        self.assertFalse(self.weg({"visibility": [nur]}, ["x"]))

    def test_und_verschachtelt(self):
        zustand = {"condition": "state", "entity": "a.b", "state": "1"}
        und = {"condition": "and", "conditions": [zustand, self.ADMIN]}
        self.assertTrue(self.weg({"visibility": [und]}, ["tablet"]))
        self.assertFalse(self.weg({"visibility": [und]}, ["admin"]))

    def test_nicht(self):
        tablet = {"condition": "user", "users": ["tablet"]}
        nicht_tablet = {"condition": "not", "conditions": [tablet]}
        self.assertTrue(self.weg({"visibility": [nicht_tablet]}, ["tablet"]))
        self.assertFalse(self.weg({"visibility": [nicht_tablet]}, ["anderer"]))
        zustand = {"condition": "state", "entity": "a.b", "state": "1"}
        gemischt = {"condition": "not", "conditions": [tablet, zustand]}
        self.assertFalse(self.weg({"visibility": [gemischt]}, ["tablet"]))

    def test_bedingungskarte(self):
        karte = {"type": "conditional", "conditions": [self.ADMIN], "card": {"type": "tile"}}
        self.assertTrue(self.weg(karte, ["tablet"]))
        alt = {"type": "conditional", "conditions": [{"entity": "light.a", "state": "on"}], "card": {}}
        self.assertFalse(self.weg(alt, ["tablet"]))
        # Nur bei der Bedingungskarte heißt das Feld „conditions“.
        self.assertFalse(self.weg({"type": "tile", "conditions": [self.ADMIN]}, ["tablet"]))

    def test_unlesbares_zaehlt_mit(self):
        ohne_liste = {"condition": "user"}
        falsche_liste = {"condition": "user", "users": "tablet"}
        for kaputt in ("ja", [42], [ohne_liste], [falsche_liste], ohne_liste):
            self.assertFalse(self.weg({"visibility": kaputt}, ["tablet"]), kaputt)


if __name__ == "__main__":
    unittest.main()
