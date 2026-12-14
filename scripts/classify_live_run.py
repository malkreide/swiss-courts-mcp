#!/usr/bin/env python3
"""Was hat der geplante Live-Lauf festgestellt — clear, finding oder unknown?

WARUM DAS EIN SKRIPT IST UND KEIN YAML-BLOCK
--------------------------------------------
`if: failure()` kennt zwei Antworten: rot und nicht rot. Ein Live-Lauf hat
drei, und die dritte ist die, die zaehlt:

  clear    Die Suite ist gelaufen und war gruen.
  finding  Die Suite ist gelaufen und etwas ist gefallen.
  unknown  Die Suite ist NICHT gelaufen — und niemand weiss, ob der Vertrag
           mit der Quelle noch haelt.

Ein gescheitertes `pip install`, ein Timeout, eine umbenannte Marke: alles
`unknown`, alles sieht unter `if: failure()` aus wie ein gebrochener Vertrag.
Und ein Lauf, in dem jeder Test uebersprungen wurde, sieht unter jedem
Exit-Code-Check aus wie Erfolg.

Diese Einordnung entscheidet, ob ein Issue aufgeht oder zugeht. Sie in einen
`run:`-Block zu schreiben hiesse, den einzigen Teil des Workflows, der etwas
behauptet, an die einzige Stelle zu legen, an der ihn niemand testen kann.
Deshalb steht sie hier, neben ihrem Test.

DER UEBERSPRUNGENE LAUF
-----------------------
Gemessen am 7.8.2026 an `swiss-transport-mcp`: Ohne `TRANSPORT_API_KEY`
ueberspringt die Live-Suite alle sechs Tests, und pytest endet mit 0. Ein
woechentlicher Job haette gemeldet: gruen. Geprueft haette er nichts — und ein
offenes Issue haette er zugemacht, mit einem Vergleich, den es nie gab.

`tests - skipped == 0` ist deshalb `unknown` und nicht `clear`. Ein Secret, das
niemand gesetzt hat, ist kein gruener Vertrag mit der Quelle; es ist gar keiner.

DIE QUELLE IST DAS JUNIT-XML, NICHT DER EXIT-CODE
-------------------------------------------------
Der Exit-Code von pytest sagt 0 fuer «alles gruen» und fuer «alles
uebersprungen» dasselbe. Das XML zaehlt Tests, Fehler, Fehlschlaege und
Uebersprungene getrennt, also wird es gelesen. Fehlt es, ist pytest gar nicht
bis zum Schreiben gekommen — auch das ist `unknown`, und zwar mit Grund.

HAT DIE QUELLE UEBERHAUPT GEANTWORTET?
-------------------------------------
`finding` umfasst zweierlei: einen geaenderten Vertrag mit der Quelle und eine
Quelle, die gerade aus ist. Beides gehoert gesehen, nur das Erste gehoert
gefixt — und der Zaehler `2 Fehlschlaege` sagt nicht, welches. Am 19.9.2026
(Zenodo, `httpx.ReadTimeout`) und am 2.10.2026 (entscheidsuche.ch,
`httpx.ConnectTimeout`) ging je ein Issue auf, und beide Male zeigte erst das
Nachpruefen, dass die Quelle schlicht nicht geantwortet hatte; am Folgetag war
der Lauf von selbst gruen.

Der Grund nennt deshalb, wie viele der Fehlschlaege Transportfehler sind. Am
Zustand aendert das nichts: auch ein reiner Ausfall bleibt `finding`, macht
den Job rot und oeffnet das Issue. Ein laengerer Ausfall soll nicht leiser
werden, nur seine Diagnose soll im Issue stehen statt im Log.

EIN ZWEITER VERSUCH, ABER NUR NACH EINEM REINEN AUSFALL
-------------------------------------------------------
Die Diagnose allein hat die Alarme nicht weniger gemacht. Vom 19.9. bis
23.10.2026 waren 4 von 35 geplanten Laeufen rot (Issues #81, #91, #93, #95),
alle vier ausschliesslich durch Transportfehler, alle vier am Folgetag von
selbst gruen. Ein Issue, das sich jedes Mal selbst schliesst, liest beim
fuenften Mal niemand mehr — auch nicht, wenn das fuenfte der geaenderte
Vertrag ist.

`wiederholen` sagt deshalb dem Workflow, ob er die Suite nach einer Pause ein
zweites Mal fahren soll. Wahr ist es nur, wenn JEDER Fehlschlag und jeder
Fehler ein Ausfall der Quelle ist: ein Transportfehler oder ein HTTP-5xx
(dazu der naechste Abschnitt). Ein gemischter Lauf wird nicht wiederholt:
Sein inhaltlicher Rest ist genau das, wofuer es die Suite gibt, und er geht
sofort raus. Faellt auch der zweite Versuch, wird er eingeordnet wie bisher —
ein Ausfall, der die Pause ueberdauert, bleibt laut.

EIN 5XX IST EIN AUSFALL, EIN 4XX NICHT
-------------------------------------
Am 13.12.2026 (#99) antwortete Zenodo auf `/api/records/7793043/versions/latest`
mit `500 INTERNAL SERVER ERROR`; am Folgetag lieferte derselbe Aufruf wieder
den gewohnten Redirect. Kein Transportfehler — die Quelle hatte geantwortet —,
aber auch kein Vertrag, der sich geaendert hatte: Ein 5xx meldet eine Stoerung
auf ihrer Seite. Er zaehlt deshalb fuer `wiederholen` wie ein Transportfehler
und steht im Grund getrennt davon als «Serverfehler».

Ein 4xx zaehlt nicht. Er ist eine Antwort auf genau diese Anfrage — ein
fehlender Parameter, ein verschobener Pfad — und wiederholt sich zehn Minuten
spaeter genauso; ihn zu wiederholen hiesse, einem geaenderten Vertrag eine
Pause zu goennen. Und auch ein 5xx kann deterministisch sein, etwa wenn die
Quelle an einer bestimmten Anfrage verlaesslich scheitert: Dann faellt er im
zweiten Versuch wieder und geht raus wie jeder andere Befund.

Mit `--vorlauf` bekommt der Grund des zweiten Versuchs den des ersten
angehaengt. Sonst saehe ein gruener zweiter Versuch aus wie ein gewoehnlicher
gruener Lauf, und der Aussetzer davor waere nirgends mehr zu finden.

Aufruf:
    python scripts/classify_live_run.py live-report.xml
    python scripts/classify_live_run.py live-report.xml --pytest-exit 1
    python scripts/classify_live_run.py live-report.xml --vorlauf live-report-1.xml

Gibt `state=...`, `reason=...` und `wiederholen=true|false` auf stdout aus und
haengt alle drei an `$GITHUB_OUTPUT` an, wenn die Variable gesetzt ist. Der
Exit-Code ist immer 0: Ueber rot oder gruen entscheidet der Workflow, nicht
dieser Reporter.
"""

from __future__ import annotations

import argparse
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

CLEAR = "clear"
FINDING = "finding"
UNKNOWN = "unknown"

# Ausnahmen, bei denen die Quelle nicht oder nicht rechtzeitig geantwortet hat.
# Bewusst eng: `RemoteProtocolError` oder `ReadError` heissen, dass eine
# Verbindung stand und etwas zurueckkam — darueber laesst sich nicht sagen, die
# Quelle habe geschwiegen. Ein HTTP-Status ist ohnehin eine Antwort; die 5xx
# darunter zaehlen gesondert als Serverfehler (siehe unten). Und nur,
# was aufgezeichnet ist: `WriteTimeout` oder `PoolTimeout` gehoerten dem Sinn
# nach dazu, sind aber nie beobachtet worden; ein Eintrag ohne Aufzeichnung
# liesse sich entfernen, ohne dass ein Test es merkt.
TRANSPORTFEHLER = frozenset({"httpx.ConnectError", "httpx.ConnectTimeout", "httpx.ReadTimeout"})

# pytest schreibt den Ausnahmetyp an den Anfang von `message`: `httpx.ReadTimeout:
# timed out` bei einem Fehlschlag, `failed on setup with "httpx.ConnectError:
# ..."` bei einem Fehler in einer Fixture. Beides aufgezeichnet, siehe
# tests/fixtures/junit/gemischt.xml.
_AUSNAHMETYP = re.compile(r'^(?:failed on \w+ with ")?([A-Za-z_][\w.]*)')

# `raise_for_status()` schreibt den Status als erste Zahl in Hochkommata:
# `httpx.HTTPStatusError: Server error '500 Internal Server Error' for url ...`.
# Gelesen wird die Zahl, nicht das Wort davor — `Server error` und `Client
# error` sind httpx-Prosa, der Status ist der Vertrag. Aufgezeichnet als
# Fehlschlag und als Setup-Fehler, siehe tests/fixtures/junit/nur_server.xml.
_HTTP_STATUS = re.compile(r'^(?:failed on \w+ with ")?httpx\.HTTPStatusError: [^\']*\'(\d{3}) ')

TRANSPORT = "Transportfehler"
SERVER = "Serverfehler"


def _ausnahmetyp(element: ET.Element) -> str:
    treffer = _AUSNAHMETYP.match(element.get("message") or "")
    return treffer.group(1) if treffer else ""


def _testsuites(root: ET.Element) -> list[ET.Element]:
    return [root] if root.tag == "testsuite" else list(root.iter("testsuite"))


def _ausfall(element: ET.Element) -> tuple[str, str] | None:
    """(Klasse, Bezeichnung), wenn der Befund auf einen Ausfall der Quelle geht."""
    typ = _ausnahmetyp(element)
    if typ in TRANSPORTFEHLER:
        return TRANSPORT, typ
    status = _HTTP_STATUS.match(element.get("message") or "")
    if status and status.group(1).startswith("5"):
        return SERVER, f"HTTP {status.group(1)}"
    return None


def _befunde(suites: list[ET.Element]) -> tuple[list[ET.Element], dict[str, Counter[str]]]:
    """Alle <failure>/<error> und, davon, die Ausfaelle je Klasse nach Art gezaehlt."""
    befunde = [el for s in suites for el in s.iter() if el.tag in ("failure", "error")]
    ausfaelle: dict[str, Counter[str]] = {TRANSPORT: Counter(), SERVER: Counter()}
    for treffer in filter(None, map(_ausfall, befunde)):
        ausfaelle[treffer[0]][treffer[1]] += 1
    return befunde, ausfaelle


def _ausfall_anteil(suites: list[ET.Element]) -> str:
    """Zusatz zum Grund: wie viele Fehlschlaege auf einen Ausfall der Quelle gehen."""
    befunde, ausfaelle = _befunde(suites)
    teile = {
        klasse: (sum(arten.values()), ", ".join(f"{k} x{v}" for k, v in sorted(arten.items())))
        for klasse, arten in ausfaelle.items()
        if arten
    }
    n = sum(zahl for zahl, _ in teile.values())
    if not n:
        return ""
    if n < len(befunde):
        was = " und ".join(f"{zahl} durch {k} ({liste})" for k, (zahl, liste) in teile.items())
        return (
            f" — davon {was}; die uebrigen {len(befunde) - n} sind inhaltlich und zuerst anzusehen"
        )
    if len(teile) == 1:
        ((klasse, (_, liste)),) = teile.items()
        was = f"alle {n} durch {klasse} ({liste})"
    else:
        was = f"alle {n}: " + " und ".join(
            f"{zahl} durch {k} ({liste})" for k, (zahl, liste) in teile.items()
        )
    deutung = {
        frozenset({TRANSPORT}): "Die Quelle hat nicht geantwortet",
        frozenset({SERVER}): "Die Quelle hat geantwortet, aber mit einer Stoerung auf ihrer Seite",
        frozenset({TRANSPORT, SERVER}): (
            "Die Quelle hat nicht oder nur mit einer Stoerung auf ihrer Seite geantwortet"
        ),
    }[frozenset(teile)]
    return (
        f" — {was}: {deutung}. Ein geaenderter Vertrag ist damit weder belegt noch ausgeschlossen"
    )


def classify(report: Path, pytest_exit: int | None = None) -> tuple[str, str]:
    """(state, reason) aus einem JUnit-XML und optional dem pytest-Exit-Code."""
    if not report.is_file():
        return (
            UNKNOWN,
            f"kein Report unter {report} — pytest ist nicht bis zum Schreiben "
            "gekommen" + (f" (Exit {pytest_exit})" if pytest_exit is not None else ""),
        )
    try:
        root = ET.parse(report).getroot()
    except (ET.ParseError, OSError) as exc:
        return UNKNOWN, f"{report} ist nicht lesbar: {exc}"

    suites = _testsuites(root)
    if not suites:
        return UNKNOWN, f"{report} enthaelt keine testsuite"

    def total(attr: str) -> int:
        return sum(int(s.get(attr) or 0) for s in suites)

    tests, failures, errors, skipped = (
        total("tests"),
        total("failures"),
        total("errors"),
        total("skipped"),
    )

    if failures or errors:
        return (
            FINDING,
            f"{failures} Fehlschlag/Fehlschlaege und {errors} Fehler von {tests} Test(s)"
            + _ausfall_anteil(suites),
        )
    if tests == 0:
        return (
            UNKNOWN,
            "null Tests eingesammelt — die Marke oder die Dateien haben sich "
            "bewegt, und ein Erfolg ohne Test ist kein Erfolg",
        )
    if tests - skipped == 0:
        return (
            UNKNOWN,
            f"alle {tests} Test(s) uebersprungen — meist ein fehlendes Secret oder "
            "eine nicht erfuellte Vorbedingung. Geprueft wurde nichts",
        )
    return CLEAR, f"{tests - skipped} von {tests} Test(s) ausgefuehrt, alle gruen"


def wiederholen(report: Path) -> bool:
    """Ist der Lauf ausschliesslich an Ausfaellen der Quelle gescheitert?

    Ausfall heisst: Transportfehler oder HTTP-5xx. Ein 4xx ist eine Antwort
    und zaehlt nicht.

    Nur dann lohnt ein zweiter Versuch. Ein unlesbarer oder fehlender Report
    ist `unknown` und kein Ausfall der Quelle — dort wird nichts wiederholt,
    der Lauf ist ohnehin rot.
    """
    try:
        suites = _testsuites(ET.parse(report).getroot())
    except (ET.ParseError, OSError):
        return False
    befunde, ausfaelle = _befunde(suites)
    return bool(befunde) and sum(sum(a.values()) for a in ausfaelle.values()) == len(befunde)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="classify_live_run")
    ap.add_argument("report", type=Path, help="Pfad zum JUnit-XML von pytest")
    ap.add_argument("--pytest-exit", type=int, default=None)
    ap.add_argument(
        "--vorlauf",
        type=Path,
        default=None,
        help="JUnit-XML des ersten Versuchs, wenn dieser Report der zweite ist",
    )
    args = ap.parse_args(argv)

    state, reason = classify(args.report, args.pytest_exit)
    if args.vorlauf is not None:
        _, erster = classify(args.vorlauf)
        reason = f"{reason} — im zweiten Versuch; der erste: {erster}"
    nochmal = "true" if wiederholen(args.report) else "false"
    print(f"state={state}")
    print(f"reason={reason}")
    print(f"wiederholen={nochmal}")

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        # Zeilenumbruch raus, bevor der Grund in `$GITHUB_OUTPUT` geht: Die
        # `key=value`-Form endet an der ersten neuen Zeile, und was danach
        # steht, liest der Runner als naechstes Output. Ein Grund koennte so
        # ein `state=clear` nachschieben und den roten Lauf gruen faerben.
        flat = " ".join(reason.split())
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"state={state}\n")
            fh.write(f"reason={flat}\n")
            fh.write(f"wiederholen={nochmal}\n")
    # Immer 0: Ueber rot oder gruen entscheidet der Workflow.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
