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


if __name__ == "__main__":
    unittest.main()
