"""Clash of Clans Bot – single entry point (one process = one account).

  main.py --game clash-of-clans --account ID --profile just_play   bot run (started by the dashboard)
  main.py --publish                  build manifest, settings schema, preset and data/*.md from the modules
  main.py --discover                 check the instances (read only) and update accounts/<id>.md
  main.py --account ID --dry-run     test mode: load settings, take one screenshot, report what the bot
                                     recognises – never taps

Fixed in code: never gems, money, shop or magic items; never starts by itself;
Stop ends only the bot – game and emulator stay open.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
def _dashboard_python() -> Path | None:
    """Python link of the Bot Control Center. The installer puts the bot into <dashboard>/bots/<game>."""
    kand = [HIER.parents[1] / "shared" / "python"]
    if os.environ.get("BCC_APP_ROOT"):
        kand.insert(0, Path(os.environ["BCC_APP_ROOT"]) / "shared" / "python")
    try:
        home = Path(os.environ.get("DASHBOARD_CONTROL_HOME") or Path.home() / ".bot-control-center")
        kand.append(Path(json.loads((home / "install.json").read_text(encoding="utf-8-sig"))["app_dir"]) / "shared" / "python")
    except Exception:
        pass
    return next((k for k in kand if (k / "dashboard_link.py").exists()), None)


_DP = _dashboard_python()
if _DP is None:
    print("FEHLER: Bot Control Center (Dashboard) nicht gefunden - bitte zuerst das Dashboard installieren.\n"
          "ERROR: Bot Control Center (dashboard) not found - please install the dashboard first.", file=sys.stderr)
    sys.exit(3)
sys.path.insert(0, str(_DP))

import kein_fenster  # noqa: E402,F401  (no console windows for child processes)

SPIEL = "clash-of-clans"
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Clash of Clans Bot (Bot Control Center)")
    ap.add_argument("--game", default=os.environ.get("DASHBOARD_GAME", SPIEL))
    ap.add_argument("--account", default=os.environ.get("DASHBOARD_ACCOUNT"))
    ap.add_argument("--profile", default=os.environ.get("DASHBOARD_PROFILE", "custom"))
    ap.add_argument("--config", default=os.environ.get("DASHBOARD_CONFIG"))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap.parse_args()


def _stderr(ex: BaseException) -> None:
    """Technical details go to stderr only; the dashboard shows a short message."""
    traceback.print_exception(type(ex), ex, ex.__traceback__, file=sys.stderr)


# ====================================================================== --publish / --discover
def publish_cli() -> int:
    import publish
    for p in publish.veroeffentlichen():
        print(f"geschrieben: {p}", flush=True)
    probleme = publish.pruefen()
    for p in probleme:
        print(f"PUBLISH-PRUEFUNG: {p}", flush=True)
    print("PUBLISH-PRUEFUNG: ok" if not probleme else f"PUBLISH-PRUEFUNG: {len(probleme)} Problem(e)", flush=True)
    return 1 if probleme else 0


def discover_cli() -> int:
    """Read only: is the instance running, is the game installed? -> discovery_status/last_seen in accounts/*.md."""
    import yaml

    import publish
    from core import geraet as g
    ergebnis = []
    for datei in sorted((publish.vault() / SPIEL / "accounts").glob("*.md")):
        text = datei.read_text(encoding="utf-8")
        kopf = yaml.safe_load(text.split("---")[1]) or {}
        g.geraet.__init__()
        g.geraet.einrichten(kopf, account=kopf.get("id"))
        if g.geraet.pruefen():
            status = "geraet_fehlt"
        elif not g.emulator_info().get("is_android_started"):
            status = "emulator_aus"
        else:
            g.adb_verbinden()
            status = "gefunden" if g.spiel_installiert() else "spiel_fehlt"
        jetzt = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M")
        for feld, wert in (("discovery_status", status), ("last_seen", f'"{jetzt}"')):
            if re.search(rf"^{feld}:.*$", text, flags=re.M):
                text = re.sub(rf"^{feld}:.*$", f"{feld}: {wert}", text, count=1, flags=re.M)
            else:
                text = text.replace("\n---\n", f"\n{feld}: {wert}\n---\n", 1)
        publish.schreiben(datei, text)
        ergebnis.append({"id": kopf.get("id") or datei.stem, "status": status})
    print(json.dumps({"accounts": ergebnis}, ensure_ascii=False), flush=True)
    return 0


# ====================================================================== main loop
def _in_spielzeit() -> bool:
    from core.laufzeit import rt
    if not rt.wert("allgemein.spielzeit_aktiv", False):
        return True
    f = rt.wert("allgemein.spielzeit", {}) or {}
    von, bis = str(f.get("from", "00:00")), str(f.get("to", "23:59"))
    jetzt = datetime.datetime.now().strftime("%H:%M")
    return von <= jetzt <= bis if von <= bis else (jetzt >= von or jetzt <= bis)


def _befehle(module) -> None:
    """Buttons in the dashboard: make a module due at once."""
    from core.laufzeit import rt
    while rt.link is not None:
        t = rt.link.next_force_task()
        if not t:
            return
        rt.log(f"Befehl: {t}", action="befehl")
        for m in module:
            if t == f"{m.id}_jetzt":
                m.naechster = 0.0


def schleife(module) -> None:
    from core import ocr
    from core.dorf import dorf_melden, ins_dorf, zustand
    from core.geraet import GeraetFehlt, sicherstellen
    from core.laufzeit import rt

    fehler_in_folge = 0
    while True:
        rt.sicherer_punkt()
        _befehle(module)
        if not _in_spielzeit():
            rt.warte(300, "warten", "Außerhalb der Spielzeit")
            continue

        rt.melde("geraet", "Prüft Emulator und Spiel")
        try:
            bereit = sicherstellen()
        except GeraetFehlt as ex:
            rt.melde("geraet", str(ex), status="error")
            if rt.link is None:
                return
            antwort = rt.link.ask(str(ex), ["Nochmal versuchen", "Bot beenden"])
            if antwort == "Bot beenden":
                return
            continue
        if not bereit:
            from core.geraet import spiel_installiert
            if not spiel_installiert():                          # game removed meanwhile: install it again
                from core import einrichtung
                einrichtung.ausfuehren(rt.account)
                continue
            fehler_in_folge += 1
            rt.melde("heilung", "Spiel ist nicht im Vordergrund")
            if fehler_in_folge >= 3:
                antwort = rt.link.ask("Das Spiel lässt sich nicht öffnen. Ist es auf der MuMu-Instanz installiert "
                                      "und angemeldet?", ["Nochmal versuchen", "Bot beenden"]) \
                    if rt.link else "Bot beenden"
                if antwort == "Bot beenden":
                    return
                fehler_in_folge = 0
            rt.schlaf(20)
            continue

        z, t, b = zustand()
        if ocr.hat(t, "anderes gerät", "another device", "verbindung getrennt"):
            minuten = float(rt.wert("allgemein.handy_pause_min", 30))
            rt.log(f"Anderes Gerät angemeldet – Pause {minuten:.0f} min", action="handy")
            rt.warte(minuten * 60, "handy_pause", f"Handy-Pause ({minuten:.0f} min)")
            ziel = ocr.finde(zustand()[1], "neu laden", "erneut", "reload", "okay")
            if ziel:
                from core.geraet import tippe
                tippe(*ocr.mitte(ziel), warte=8)
            continue
        if z == "nutzer_noetig":
            rt.melde("heilung", "Das Spiel fragt nach Alter oder Anmeldung – wartet auf dich", status="question")
            if rt.link is None:
                return
            antwort = rt.link.ask("Das Spiel fragt nach Alter oder Anmeldung. Bitte selbst eingeben, der Bot tippt "
                                  "dort nichts.", ["Erledigt", "Bot beenden"], image=rt.jpeg(b, 540, 70))
            if antwort == "Bot beenden":
                return
            continue
        if z != "dorf":
            rt.melde("heilung", "Nicht im Dorf – geht zurück")
            if not ins_dorf():
                fehler_in_folge += 1
                rt.beweisbild(b, "nicht_im_dorf")
                if fehler_in_folge >= 4:
                    antwort = rt.link.ask("Der Bot findet nicht zurück ins Dorf. Bitte kurz nachsehen.",
                                          ["Weiter versuchen", "Bot beenden"], image=rt.jpeg(b, 540, 70)) \
                        if rt.link else "Bot beenden"
                    if antwort == "Bot beenden":
                        return
                    fehler_in_folge = 0
                continue
            z, t, b = zustand()
        fehler_in_folge = 0
        from modules.nachtdorf import im_nachtdorf
        if im_nachtdorf(b, t):                                   # e.g. after a restart the game opens the last village
            if not rt.wert("reise.an", True):
                rt.warte(600, "warten", "Steht im Nachtdorf, Reise ist aus – unter Reise einschalten oder "
                                        "selbst zurückfahren")
                continue
            from modules.reise import ins_hauptdorf
            rt.log("Steht im Nachtdorf – fährt zurück ins Hauptdorf", action="reise")
            ins_hauptdorf()
            continue

        if rt.wert("allgemein.deutsch", True):
            from core import sprache
            if sprache.erkennen(t) == "en":
                sprache.umstellen(rt.account)
                continue

        rt.melde("dorf", "Liest Ressourcen und Bauarbeiter")
        dorf = dorf_melden(t)
        for m in module:
            if m.faellig(dorf):
                rt.log(f"Modul {m.label}", action="modul")
                try:
                    m.laufen(dorf)
                except Exception as ex:
                    from core.laufzeit import Abbruch
                    if isinstance(ex, Abbruch):
                        raise
                    _stderr(ex)
                    rt.log(f"{m.label}: unerwarteter Fehler ({ex}) – nächster Versuch in 5 min", level="error",
                           action="modul")
                    m.spaeter(5)
                break                                           # read the village again afterwards
        else:
            naechst = min((m.naechster for m in module if m.an), default=time.monotonic() + 600)
            warte = max(30.0, min(900.0, naechst - time.monotonic()))
            rt.warte(warte, "warten", f"Nichts fällig – nächster Versuch in {warte / 60:.0f} min")


def trockenlauf(link, module) -> None:
    """Test mode: report settings, device and one read-only screenshot. rt.trocken blocks every tap and swipe."""
    import publish
    from core import geraet as g
    from core.laufzeit import rt
    rt.melde("start", "Testlauf: lädt Einstellungen")
    for m in module:
        rt.log(f"Testlauf: Modul {m.label} ({'an' if m.an else 'aus'}): "
               f"{ {s['key']: m.wert(s['key']) for s in m.settings} }", action="trockenlauf")
    rt.log(f"Testlauf: Reise {'an' if rt.wert('reise.an', True) else 'aus'}", action="trockenlauf")
    for p in publish.pruefen():
        rt.log(f"Testlauf: {p}", level="warn", action="trockenlauf")
    from core import einrichtung
    einrichtung.ausfuehren(rt.account)                      # dry run: only reports what it would do
    if g.geraet.instanz is None:
        rt.log("Testlauf fertig – mehr lässt sich ohne Instanz nicht prüfen", action="trockenlauf")
        return
    hinweis = g.geraet.pruefen()
    if hinweis:
        rt.log(f"Testlauf: {hinweis}", level="warn", action="trockenlauf")
        return
    info = g.emulator_info()
    if not info.get("is_android_started"):
        rt.log(f"Testlauf: MuMu-Instanz {g.geraet.instanz} ist aus – bitte in MuMu starten, der Testlauf startet "
               "nichts", level="warn", action="trockenlauf")
        return
    g.adb_verbinden()
    if not g.spiel_installiert():
        rt.log(f"Testlauf: Spiel ({g.geraet.paket}) nicht installiert – app_package in config.local.json prüfen",
               level="warn", action="trockenlauf")
        return
    rt.log(f"Testlauf: Instanz {g.geraet.instanz} ({info.get('name', '?')}), Spiel {g.geraet.paket} installiert, "
           f"{'im Vordergrund' if g.spiel_vorne() else 'nicht im Vordergrund'}", action="trockenlauf")
    if not g.spiel_vorne():
        return
    from core.bild import bild
    from core.dorf import bauarbeiter, ressourcen, zustand
    from modules.nachtdorf import im_nachtdorf, nd_ressourcen
    rt.melde("dorf", "Testlauf: liest den Bildschirm")
    z, t, b = zustand(bild())
    nacht = im_nachtdorf(b, t)
    res = nd_ressourcen(t) if nacht else ressourcen(t)
    ba = bauarbeiter(t)
    from core.sprache import erkennen
    from modules.sammeln import blasen
    rt.log(f"Testlauf: Bildschirm {z}, {'Nachtdorf' if nacht else 'Hauptdorf'}, Ressourcen {res}, "
           f"Bauarbeiter {f'{ba[0]}/{ba[1]} frei' if ba else 'nicht gelesen'}, Sprache {erkennen(t) or '?'}, "
           f"volle Sammler {len(blasen(b)) if not nacht else '-'}", action="trockenlauf")
    if z == "dorf" and not nacht:
        dorf = {**res, "bauarbeiter_frei": ba[0] if ba else None}
        for m in module:
            try:
                f = m.faellig(dorf)
            except Exception as ex:
                f = f"unklar ({ex})"
            rt.log(f"Testlauf: {m.label} wäre jetzt {'fällig' if f is True else 'nicht fällig' if not f else f}",
                   action="trockenlauf")
    rt.beweisbild(b, "testlauf")
    rt.log("Testlauf fertig – nichts getippt", action="trockenlauf")


def bot(a) -> int:
    import publish
    from dashboard_link import DashboardLink

    if a.game != SPIEL:
        raise SystemExit(f"Falsches Spiel: {a.game} (dieser Bot ist {SPIEL})")
    if not a.account:
        raise SystemExit("--account fehlt (oder DASHBOARD_ACCOUNT)")
    publish.veroeffentlichen()

    link = DashboardLink(a.game, a.account, a.profile, publish.VERSION, a.config).start()
    from core.laufzeit import Abbruch, rt
    grund, status, code = "Beendet", "stopped", 0
    try:
        if link.account_meta.get("enabled") is False:
            grund = f"Account {a.account} ist nicht freigegeben – im Dashboard unter Accounts aktivieren"
            link.log("warn", "start", grund)
            return 0
        from core.geraet import geraet
        from modules import alle
        rt.einrichten(link, a.account, trocken=a.dry_run)
        geraet.einrichten(link.account_meta, link.config, account=a.account)
        module = alle()
        rt.zaehler_melden([z for m in module for z in m.zaehler])
        _mf = str(rt.wert("allgemein.mauern_farmen", "aus") or "aus")
        if _mf != "aus":
            rt.log(f"Mauern farmen: {_mf} (bis Level {rt.wert('allgemein.mauern_farmen_bis', 0) or 'offen'}) – "
                   f"Einzel-Einstellungen werden übersteuert", action="start")
        rt.log(f"Start {SPIEL} {publish.VERSION} – Account {a.account}, Profil {a.profile}"
               + (" (Testlauf)" if a.dry_run else ""), action="start")
        if a.dry_run:
            trockenlauf(link, module)
            grund = "Testlauf fertig"
            return 0
        from core import einrichtung
        try:
            einrichtung.ausfuehren(a.account)
        except einrichtung.Abgebrochen as ex:
            grund = f"Einrichtung beendet ({ex})"
            return 0
        except einrichtung.EinrichtungFehler as ex:
            grund, status, code = str(ex), "error", 1
            link.error(str(ex), recoverable=False)
            return code
        hinweis = geraet.pruefen()
        if hinweis:
            grund, status, code = hinweis, "error", 1
            link.error(hinweis, recoverable=False)
            return code
        from core.bild import live_starten
        live_starten()
        schleife(module)
    except Abbruch as ab:
        grund = f"Gestoppt ({ab})"
    except KeyboardInterrupt:
        grund = "Abgebrochen (Strg+C)"
    except SystemExit as ex:
        grund, status, code = str(ex), "error", 1
        link.error(str(ex), recoverable=False)
    except Exception as ex:
        if type(ex).__name__ == "Abgebrochen":                  # user ended the bot in a setup question
            grund = f"Beendet ({ex})"
            return 0
        if type(ex).__name__ == "EinrichtungFehler":
            grund, status, code = str(ex), "error", 1            # setup hint for the user, no traceback needed
            link.error(str(ex), recoverable=False)
            return code
        _stderr(ex)
        grund, status, code = f"Unerwarteter Fehler: {ex}", "error", 1
        rt.log(f"Unerwarteter Fehler: {ex} – Details stehen in der Konsolen-Ausgabe", level="error", action="absturz")
        link.error(f"Unerwarteter Fehler: {ex}", recoverable=False)
    finally:
        rt.speichere()
        link.finish(grund, status=status)                       # game and emulator stay open
    return code


def main() -> int:
    a = _args()
    if a.publish:
        return publish_cli()
    if a.discover:
        return discover_cli()
    return bot(a)


if __name__ == "__main__":
    sys.exit(main())
