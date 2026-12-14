#!/usr/bin/env python3
"""Tests fuer scripts/classify_live_run.py — die drei Antworten eines Live-Laufs.

Die Einordnung entscheidet, ob ein Issue aufgeht oder zugeht. Genau deshalb
steht sie in einem Skript und nicht in einem `run:`-Block: So kann jemand sie
gegen die Faelle halten, aus denen sie entstanden ist.

Der wichtigste Fall ist `test_alle_uebersprungen_ist_nicht_gruen`. Gemessen am
7.8.2026 an `swiss-transport-mcp`: Ohne `TRANSPORT_API_KEY` ueberspringt die
Live-Suite alle sechs Tests und pytest endet mit 0. Ein Job, der das als gruen
bucht, schliesst ein offenes Issue mit einem Vergleich, den es nie gab.

Nur Standardbibliothek, kein Netz.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import classify_live_run as clr  # noqa: E402

JUNIT = Path(__file__).resolve().parent / "fixtures" / "junit"


def write(tmp: Path, xml: str) -> Path:
    path = tmp / "live-report.xml"
    path.write_text(xml, encoding="utf-8")
    return path


def suite(tests: int, failures: int = 0, errors: int = 0, skipped: int = 0) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<testsuites><testsuite name="pytest" tests="{tests}" failures="{failures}" '
        f'errors="{errors}" skipped="{skipped}"></testsuite></testsuites>'
    )


class ClassifyTest(unittest.TestCase):
    def _state(self, xml: str) -> tuple[str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            return clr.classify(write(Path(tmp), xml))

    def test_alles_gruen_ist_clear(self):
        state, reason = self._state(suite(tests=3))
        self.assertEqual(state, clr.CLEAR)
        self.assertIn("3 von 3", reason)

    def test_ein_fehlschlag_ist_ein_finding(self):
        state, _ = self._state(suite(tests=3, failures=1))
        self.assertEqual(state, clr.FINDING)

    def test_ein_fehler_ist_ein_finding(self):
        state, _ = self._state(suite(tests=3, errors=1))
        self.assertEqual(state, clr.FINDING)

    def test_alle_uebersprungen_ist_nicht_gruen(self):
        """swiss-transport-mcp ohne TRANSPORT_API_KEY: 6 von 6 uebersprungen."""
        state, reason = self._state(suite(tests=6, skipped=6))
        self.assertEqual(state, clr.UNKNOWN)
        self.assertIn("uebersprungen", reason)

    def test_teilweise_uebersprungen_ist_gruen(self):
        """Ein einzelner Skip ist eine Entscheidung im Test, kein Ausfall."""
        state, reason = self._state(suite(tests=6, skipped=5))
        self.assertEqual(state, clr.CLEAR)
        self.assertIn("1 von 6", reason)

    def test_null_tests_ist_kein_erfolg(self):
        """Die Marke umbenannt, die Dateien verschoben — pytest meldet trotzdem 0."""
        state, reason = self._state(suite(tests=0))
        self.assertEqual(state, clr.UNKNOWN)
        self.assertIn("null Tests", reason)

    def test_ein_fehlschlag_schlaegt_uebersprungene(self):
        state, _ = self._state(suite(tests=6, skipped=5, failures=1))
        self.assertEqual(state, clr.FINDING)

    def test_mehrere_testsuites_werden_summiert(self):
        xml = (
            "<testsuites>"
            '<testsuite tests="2" failures="0" errors="0" skipped="2"/>'
            '<testsuite tests="3" failures="0" errors="0" skipped="0"/>'
            "</testsuites>"
        )
        state, _ = self._state(xml)
        self.assertEqual(state, clr.CLEAR)

    def test_eine_einzelne_testsuite_ohne_huelle(self):
        xml = '<testsuite tests="2" failures="0" errors="0" skipped="0"/>'
        state, _ = self._state(xml)
        self.assertEqual(state, clr.CLEAR)


class MissingReportTest(unittest.TestCase):
    """Kein Report heisst: pytest kam nicht bis zum Schreiben. Nie clear."""

    def test_fehlender_report_ist_unknown(self):
        state, reason = clr.classify(Path("/nonexistent/live-report.xml"), pytest_exit=4)
        self.assertEqual(state, clr.UNKNOWN)
        self.assertIn("Exit 4", reason)

    def test_kaputtes_xml_ist_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), "<testsuite tests=")
            state, _ = clr.classify(path)
        self.assertEqual(state, clr.UNKNOWN)

    def test_xml_ohne_testsuite_ist_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), "<irgendwas/>")
            state, _ = clr.classify(path)
        self.assertEqual(state, clr.UNKNOWN)


class AufgezeichneteReportsTest(unittest.TestCase):
    """Dieselbe Einordnung, aber gegen echte pytest-Ausgabe statt gegen Handarbeit.

    Alles oberhalb schreibt sein XML selbst — und belegt damit nur, dass die
    Einordnung mit der Annahme ihres Autors uebereinstimmt. Hiesse ein Zaehler
    `error` statt `errors`, fehlte die `<testsuites>`-Huelle oder stuenden die
    Zahlen an einer anderen Stelle, bliebe oben alles gruen, waehrend der
    geplante Lauf in der CI danebengreift.

    Die Dateien in `tests/fixtures/junit/` sind am 16.08.2026 mit pytest 9.1.1
    aufgezeichnet — je eine Form, die die Einordnung unterscheidet;
    `nur_transport.xml` und `gemischt.xml` am 04.10.2026, ebenfalls mit pytest
    9.1.1; `nur_server.xml`, `server_und_client.xml` und `ausfall_gemischt.xml`
    am 14.12.2026 mit pytest 9.2.0. Herkunft und SHA-256 stehen in
    `tests/fixtures/PROVENANCE.md`.
    """

    def _classify(self, name: str) -> tuple[str, str]:
        return clr.classify(JUNIT / name)

    def test_gruener_lauf_ist_clear(self):
        state, reason = self._classify("gruen.xml")
        self.assertEqual(state, clr.CLEAR)
        self.assertIn("2 von 2", reason)

    def test_fehlschlag_ist_ein_finding(self):
        state, _ = self._classify("fehlschlag.xml")
        self.assertEqual(state, clr.FINDING)

    def test_setup_fehler_ist_ein_finding(self):
        """pytest bucht einen Fixture-Fehler unter `errors`, nicht `failures`."""
        state, _ = self._classify("fehler.xml")
        self.assertEqual(state, clr.FINDING)

    def test_alle_uebersprungen_ist_unknown(self):
        """Der Fall, der mit Exit 0 endet und trotzdem nichts geprueft hat."""
        state, reason = self._classify("alle_uebersprungen.xml")
        self.assertEqual(state, clr.UNKNOWN)
        self.assertIn("uebersprungen", reason)

    def test_null_tests_ist_unknown(self):
        state, reason = self._classify("null_tests.xml")
        self.assertEqual(state, clr.UNKNOWN)
        self.assertIn("null Tests", reason)

    def test_fehlschlag_ohne_transportfehler_bleibt_beim_zaehler(self):
        """Gegenrichtung: ein inhaltlicher Fehlschlag bekommt keine Ausfall-Diagnose."""
        for name in ("fehlschlag.xml", "fehler.xml"):
            with self.subTest(name=name):
                _, reason = self._classify(name)
                self.assertNotIn("Transportfehler", reason)
                self.assertNotIn("Serverfehler", reason)

    def test_reiner_ausfall_bleibt_finding_und_sagt_es(self):
        """Die Form vom 2.10.2026: die echte Live-Suite, die Quelle unerreichbar.

        Bleibt `finding` — ein Ausfall soll das Issue weiter oeffnen. Nur steht
        jetzt im Grund, dass die Quelle gar nicht geantwortet hat.
        """
        state, reason = self._classify("nur_transport.xml")
        self.assertEqual(state, clr.FINDING)
        self.assertIn("alle 4 durch Transportfehler", reason)
        self.assertIn("httpx.ConnectTimeout x4", reason)
        self.assertIn("nicht geantwortet", reason)

    def test_gemischter_lauf_zeigt_auf_den_inhaltlichen_rest(self):
        """Ein Vertragsbruch darf hinter drei Timeouts nicht verschwinden.

        Gezaehlt wird auch der Fehler aus der Fixture (`failed on setup with
        "httpx.ConnectError: ..."`) und der `ReadTimeout` vom 19.9.2026.
        """
        state, reason = self._classify("gemischt.xml")
        self.assertEqual(state, clr.FINDING)
        self.assertIn("davon 3 durch Transportfehler", reason)
        self.assertIn("httpx.ConnectError x2", reason)
        self.assertIn("httpx.ReadTimeout x1", reason)
        self.assertIn("die uebrigen 1 sind inhaltlich", reason)
        self.assertNotIn("nicht geantwortet", reason)

    def test_reiner_serverfehler_bleibt_finding_und_sagt_es(self):
        """Die Form vom 13.12.2026 (#99): Zenodo antwortet mit HTTP 500.

        Gezaehlt wird auch der 503 aus der Fixture (`failed on setup with
        "httpx.HTTPStatusError: ..."`). Der Zustand bleibt `finding`; nur sagt
        der Grund jetzt, dass die Quelle geantwortet hat — mit einer Stoerung.
        """
        state, reason = self._classify("nur_server.xml")
        self.assertEqual(state, clr.FINDING)
        self.assertIn("alle 2 durch Serverfehler (HTTP 500 x1, HTTP 503 x1)", reason)
        self.assertIn("Stoerung auf ihrer Seite", reason)
        self.assertNotIn("nicht geantwortet", reason)
        self.assertNotIn("Transportfehler", reason)

    def test_clientfehler_ist_inhaltlich(self):
        """Ein 4xx ist eine Antwort auf genau diese Anfrage, kein Ausfall."""
        state, reason = self._classify("server_und_client.xml")
        self.assertEqual(state, clr.FINDING)
        self.assertIn("davon 1 durch Serverfehler (HTTP 500 x1)", reason)
        self.assertIn("die uebrigen 1 sind inhaltlich", reason)
        self.assertNotIn("HTTP 404", reason)

    def test_transport_und_serverfehler_zusammen(self):
        state, reason = self._classify("ausfall_gemischt.xml")
        self.assertEqual(state, clr.FINDING)
        self.assertIn(
            "alle 2: 1 durch Transportfehler (httpx.ConnectError x1) "
            "und 1 durch Serverfehler (HTTP 502 x1)",
            reason,
        )
        self.assertIn("nicht oder nur mit einer Stoerung", reason)

    def test_jede_aufzeichnung_steht_in_der_provenance(self):
        """Sonst waechst der Ordner und der Nachweis bleibt zurueck."""
        text = (JUNIT.parent / "PROVENANCE.md").read_text(encoding="utf-8")
        fehlend = [p.name for p in sorted(JUNIT.iterdir()) if f"## `junit/{p.name}`" not in text]
        self.assertEqual(fehlend, [], f"ohne Eintrag in PROVENANCE.md: {fehlend}")

    def test_jede_aufzeichnung_wird_von_einem_test_gefahren(self):
        """Die Gegenrichtung — eine Datei, die niemand liest, belegt nichts."""
        gefahren = {
            "gruen.xml",
            "fehlschlag.xml",
            "fehler.xml",
            "alle_uebersprungen.xml",
            "null_tests.xml",
            "nur_transport.xml",
            "gemischt.xml",
            "nur_server.xml",
            "server_und_client.xml",
            "ausfall_gemischt.xml",
        }
        vorhanden = {p.name for p in JUNIT.iterdir()}
        self.assertEqual(vorhanden, gefahren)


class WiederholenTest(unittest.TestCase):
    """Ein zweiter Versuch nur, wenn die Quelle in KEINEM Test geantwortet hat.

    Anlass: vom 19.9. bis 23.10.2026 vier rote Laeufe (#81, #91, #93, #95),
    alle allein durch Transportfehler, alle am Folgetag von selbst gruen.
    """

    def test_reiner_ausfall_wird_wiederholt(self):
        """Die Form vom 2.10.2026: die echte Live-Suite, die Quelle unerreichbar."""
        self.assertTrue(clr.wiederholen(JUNIT / "nur_transport.xml"))

    def test_reiner_serverfehler_wird_wiederholt(self):
        """Die Form vom 13.12.2026 (#99): HTTP 500, am Folgetag wieder gewohnt."""
        self.assertTrue(clr.wiederholen(JUNIT / "nur_server.xml"))

    def test_transport_und_serverfehler_zusammen_werden_wiederholt(self):
        self.assertTrue(clr.wiederholen(JUNIT / "ausfall_gemischt.xml"))

    def test_clientfehler_verhindert_die_wiederholung(self):
        """Ein 4xx kommt nach zehn Minuten genauso zurueck — er geht sofort raus."""
        self.assertFalse(clr.wiederholen(JUNIT / "server_und_client.xml"))

    def test_zenodos_schreibweise_vom_13_12(self):
        """Die Meldung woertlich aus dem Log von Lauf 49149683029.

        Zenodo schreibt den Status in Grossbuchstaben; gelesen wird die Zahl,
        nicht die Prosa. Handgeschrieben, weil der Lauf kein JUnit-Artefakt
        hochlaedt — die Form selbst belegt `nur_server.xml`.
        """
        meldung = (
            "httpx.HTTPStatusError: Server error '500 INTERNAL SERVER ERROR' for url "
            "'https://zenodo.org/api/records/7793043/versions/latest'"
        )
        xml = (
            '<testsuite tests="4" failures="1" errors="0" skipped="0">'
            '<testcase name="test_live_zenodo_latest_version">'
            f'<failure message="{meldung}"/></testcase></testsuite>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(clr.wiederholen(write(Path(tmp), xml)))

    def test_gemischter_lauf_wird_nicht_wiederholt(self):
        """Der inhaltliche Rest darf nicht zehn Minuten hinter drei Timeouts warten."""
        self.assertFalse(clr.wiederholen(JUNIT / "gemischt.xml"))

    def test_inhaltlicher_fehlschlag_wird_nicht_wiederholt(self):
        for name in ("fehlschlag.xml", "fehler.xml"):
            with self.subTest(name=name):
                self.assertFalse(clr.wiederholen(JUNIT / name))

    def test_gruen_und_unknown_werden_nicht_wiederholt(self):
        for name in ("gruen.xml", "alle_uebersprungen.xml", "null_tests.xml"):
            with self.subTest(name=name):
                self.assertFalse(clr.wiederholen(JUNIT / name))

    def test_fehlender_oder_kaputter_report_wird_nicht_wiederholt(self):
        """`unknown` ist kein Ausfall der Quelle — der Lauf ist ohnehin rot."""
        self.assertFalse(clr.wiederholen(Path("/nonexistent/live-report.xml")))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(clr.wiederholen(write(Path(tmp), "<testsuite tests=")))


class VorlaufTest(unittest.TestCase):
    """Nach einer Wiederholung haengt der Grund des ersten Versuchs am zweiten."""

    def _main(self, argv: list[str]) -> dict[str, str]:
        import os

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "gh-output"
            out.write_text("", encoding="utf-8")
            os.environ["GITHUB_OUTPUT"] = str(out)
            try:
                clr.main(argv)
            finally:
                del os.environ["GITHUB_OUTPUT"]
            zeilen = out.read_text(encoding="utf-8").splitlines()
        return dict(z.split("=", 1) for z in zeilen if z)

    def test_gruener_zweiter_versuch_verschweigt_den_ersten_nicht(self):
        """Sonst saehe er aus wie ein gewoehnlicher gruener Lauf."""
        out = self._main([str(JUNIT / "gruen.xml"), "--vorlauf", str(JUNIT / "nur_transport.xml")])
        self.assertEqual(out["state"], clr.CLEAR)
        self.assertIn("im zweiten Versuch", out["reason"])
        self.assertIn("httpx.ConnectTimeout x4", out["reason"])
        self.assertEqual(out["wiederholen"], "false")

    def test_roter_zweiter_versuch_bleibt_finding(self):
        """Ein Ausfall, der die Pause ueberdauert, bleibt laut."""
        out = self._main(
            [str(JUNIT / "nur_transport.xml"), "--vorlauf", str(JUNIT / "nur_transport.xml")]
        )
        self.assertEqual(out["state"], clr.FINDING)
        self.assertIn("im zweiten Versuch", out["reason"])

    def test_ohne_vorlauf_kein_zweiter_versuch_im_grund(self):
        out = self._main([str(JUNIT / "gruen.xml")])
        self.assertNotIn("zweiten Versuch", out["reason"])

    def test_wiederholen_steht_im_output(self):
        """Der Workflow liest es; fehlt die Zeile, wird nie wiederholt."""
        self.assertEqual(self._main([str(JUNIT / "nur_transport.xml")])["wiederholen"], "true")
        self.assertEqual(self._main([str(JUNIT / "gemischt.xml")])["wiederholen"], "false")


class GithubOutputTest(unittest.TestCase):
    """Der Workflow liest state und reason ueber $GITHUB_OUTPUT."""

    def test_beide_werte_werden_angehaengt(self):
        import os

        with tempfile.TemporaryDirectory() as tmp:
            report = write(Path(tmp), suite(tests=2))
            out = Path(tmp) / "gh-output"
            out.write_text("", encoding="utf-8")
            os.environ["GITHUB_OUTPUT"] = str(out)
            try:
                rc = clr.main([str(report)])
            finally:
                del os.environ["GITHUB_OUTPUT"]
            written = out.read_text(encoding="utf-8")
        self.assertEqual(rc, 0)
        self.assertIn("state=clear", written)
        self.assertIn("reason=", written)


class GithubOutputZeilenTest(unittest.TestCase):
    """Ein Grund mit Zeilenumbruch darf kein zweites Output nachschieben.

    `key=value` endet in `$GITHUB_OUTPUT` an der ersten neuen Zeile; was
    danach steht, liest der Runner als eigenen Output. Der Reportpfad kommt
    vom Aufrufer und steht woertlich im Grund — ein Umbruch darin schoebe
    sonst ein `state=clear` nach und faerbte den roten Lauf gruen.
    """

    def test_umbruch_im_grund_schiebt_kein_zweites_output_nach(self):
        import os

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "gh-output"
            out.write_text("", encoding="utf-8")
            os.environ["GITHUB_OUTPUT"] = str(out)
            try:
                clr.main([str(Path(tmp) / "live-report.xml") + "\nstate=clear"])
            finally:
                del os.environ["GITHUB_OUTPUT"]
            zeilen = [z for z in out.read_text(encoding="utf-8").splitlines() if z]
        self.assertEqual([z for z in zeilen if z.startswith("state=")], ["state=unknown"])
        self.assertEqual(len(zeilen), 3)


if __name__ == "__main__":
    unittest.main()
