"""First start: get everything ready on its own and only ask the user for what a bot must never do.

Steps (each one is skipped when it is already done):
 1. MuMu Player installed?           no  -> ask the user to install it (the bot never downloads or runs installers)
 2. MuMu instance for the account?   no  -> create one (860x732, DPI 160, 2 cores, 3 GB) and store it in
                                            config.local.json
 3. Instance running?                no  -> launch it and wait for Android
 4. Android language German?         no  -> on an instance the bot created: set de-DE (root for this instance only)
 5. Game installed?                  no  -> open the game's Play Store page and press "Installieren";
                                            Google sign-in, payment setup and passwords stay with the user
 6. Game opens                            -> age, Supercell ID or the tutorial: the bot asks and waits
The user only sees short questions in the dashboard, each with the screenshot of the emulator.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

from core import konfig, ocr
from core.geraet import (STANDARD_PAKET, _NOWIN, adb, adb_verbinden, emulator_info, geraet, mumu_suchen,
                         spiel_installiert)
from core.laufzeit import rt

NAME = "Clash of Clans Bot"
EINSTELLUNGEN = {"resolution_mode": "custom", "resolution_width.custom": "860", "resolution_height.custom": "732",
                 "resolution_dpi.custom": "160", "performance_mode": "custom", "performance_cpu.custom": "2",
                 "performance_mem.custom": "3.000000"}


class Abgebrochen(Exception):
    """The user chose "Bot beenden" in a setup question."""


class EinrichtungFehler(RuntimeError):
    """A setup step failed; the message tells the user what to do."""


def _manager(*args: str, timeout: float = 120) -> str:
    r = subprocess.run([geraet.manager_exe, *args], capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, creationflags=_NOWIN)
    return r.stdout.decode("utf-8", errors="ignore")


def _fragen(text: str, knoepfe: list[str], bild: bool = True, fertig=None) -> str:
    """Question in the dashboard (with the current emulator screen). Without a dashboard: stop.
    fertig: optional check; once it returns True the question closes by itself (answer "auto")."""
    rt.melde("einrichtung", text, status="question")
    if rt.link is None:
        raise Abgebrochen(text)
    img = None
    if bild and geraet.instanz is not None and emulator_info().get("is_android_started"):
        try:
            from core.bild import bild_adb
            img = rt.jpeg(bild_adb(), 540, 70)
        except Exception:
            img = None
    extra = {"done": fertig, "done_every_s": 8.0} if fertig else {}
    antwort = rt.link.ask(text, knoepfe + ["Bot beenden"], image=img, **extra) if img else \
        rt.link.ask(text, knoepfe + ["Bot beenden"], **extra)
    if antwort == "Bot beenden":
        raise Abgebrochen("vom Nutzer beendet")
    return antwort


def _texte():
    from core.bild import bild_adb
    b = bild_adb()
    if b.shape[0] > b.shape[1]:
        import cv2
        b = cv2.rotate(b, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return b, ocr.lese(b)


def _tippe(x: float, y: float, warte: float = 1.5) -> None:
    if rt.trocken:
        return
    adb("shell", "input", "tap", str(int(x)), str(int(y)), timeout=15)
    rt.schlaf(warte)


# ---------------------------------------------------------------------- 1. MuMu
def mumu() -> None:
    while not geraet.mumu or not os.path.exists(geraet.manager_exe):
        gefunden = mumu_suchen()
        if gefunden:
            geraet.mumu = gefunden
            daten = json.loads(json.dumps(konfig.laden()))
            daten.setdefault("emulator", {})["mumu_path"] = gefunden
            konfig.speichern(daten)
            rt.log(f"Einrichtung: MuMu Player gefunden ({gefunden})", action="einrichtung")
            return
        _fragen("MuMu Player ist nicht installiert. Bitte von mumuplayer.com herunterladen und installieren, "
                "danach auf Weiter tippen.", ["Weiter"], bild=False)


# ---------------------------------------------------------------------- 2. instance
def _instanzen() -> dict[int, dict]:
    try:
        d = json.loads(_manager("info", "-v", "all") or "{}")
    except ValueError:
        return {}
    liste = [d] if "index" in d else [v for v in d.values() if isinstance(v, dict)]
    return {int(v["index"]): v for v in liste if "index" in v}


def instanz(account: str) -> None:
    vorhanden = _instanzen()
    if geraet.instanz is not None and geraet.instanz in vorhanden:
        return
    if not vorhanden:
        rt.schlaf(5)
        vorhanden = _instanzen()                 # MuMuManager may be busy right after a PC start
        if geraet.instanz is not None and (geraet.instanz in vorhanden or not vorhanden):
            return                               # never create a second instance on an empty answer
    if geraet.instanz is not None:
        rt.log(f"Einrichtung: MuMu-Instanz {geraet.instanz} gibt es nicht mehr – lege eine neue an",
               level="warn", action="einrichtung")
    if rt.trocken:
        rt.log("Testlauf: Beim echten Start legt der Bot eine MuMu-Instanz an (860×732, DPI 160), stellt Android auf "
               "Deutsch und installiert Clash of Clans aus dem Play Store. Du meldest dich dort nur mit Google an.",
               action="trockenlauf")
        return
    rt.melde("einrichtung", "Legt eine MuMu-Instanz an (dauert 1–3 min)")
    _manager("create", "-n", "1", "-ver", "12", timeout=900)
    neu = sorted(set(_instanzen()) - set(vorhanden))
    if not neu:
        raise EinrichtungFehler("MuMu konnte keine neue Instanz anlegen – bitte im MuMu Multi-Instanz-Manager eine "
                           "Android-12-Instanz anlegen und den Bot neu starten.")
    nr = neu[0]
    args = ["setting", "-v", str(nr)]
    for k, v in EINSTELLUNGEN.items():
        args += ["-k", k, "-val", v]
    _manager(*args)
    _manager("rename", "-v", str(nr), "-n", NAME)
    geraet.instanz, geraet.nutzer = nr, 0
    geraet.adb_ziel = f"127.0.0.1:{16384 + 32 * nr}"
    konfig.konto_setzen(account, {"instance": nr, "android_user": 0, "adb": geraet.adb_ziel, "angelegt": True})
    rt.log(f"Einrichtung: MuMu-Instanz {nr} „{NAME}“ angelegt (860×732, DPI 160)", action="einrichtung")


# ---------------------------------------------------------------------- 3. running
def starten() -> None:
    if emulator_info().get("is_android_started"):
        adb_verbinden()
        return
    if rt.trocken:
        rt.log(f"Testlauf: Instanz {geraet.instanz} ist aus – würde sie starten", action="trockenlauf")
        return
    rt.melde("einrichtung", f"Startet MuMu-Instanz {geraet.instanz}")
    _manager("control", "-v", str(geraet.instanz), "launch", timeout=60)
    ende = time.time() + 240
    while time.time() < ende:
        rt.schlaf(5)
        if emulator_info().get("is_android_started"):
            geraet_warten()
            rt.schlaf(15)   # Play services need a moment after the first boot
            return
    raise EinrichtungFehler(f"MuMu-Instanz {geraet.instanz} startet nicht – bitte in MuMu nachsehen.")


# ---------------------------------------------------------------------- 4. language
def android_sprache() -> str:
    for prop in ("persist.sys.locale", "ro.product.locale"):
        v = adb("shell", "getprop", prop, timeout=15).strip()
        if v:
            return v
    return ""


def sprache(account: str) -> None:
    """German Android, so a fresh game install starts in German. Only on instances the bot created itself."""
    if android_sprache().lower().startswith("de"):
        rt.log("Einrichtung: Android ist schon auf Deutsch", action="einrichtung")
        return
    eigen = bool((konfig.konto(account).get("emulator") or {}).get("angelegt"))
    if not eigen or rt.trocken:
        rt.log(f"Android-Sprache ist {android_sprache() or '?'} – das Spiel wird im Spiel auf Deutsch gestellt",
               action="einrichtung")
        return
    rt.melde("einrichtung", "Stellt Android auf Deutsch")
    _manager("setting", "-v", str(geraet.instanz), "-k", "root_permission", "-val", "true")
    _manager("control", "-v", str(geraet.instanz), "restart", timeout=60)
    geraet_warten()
    adb("shell", "su", "-c", "setprop persist.sys.locale de-DE", timeout=30)
    _manager("setting", "-v", str(geraet.instanz), "-k", "root_permission", "-val", "false")
    _manager("control", "-v", str(geraet.instanz), "restart", timeout=60)
    geraet_warten()
    rt.log(f"Einrichtung: Android-Sprache jetzt {android_sprache() or '?'}", action="einrichtung")


def geraet_warten(sek: float = 240) -> None:
    ende = time.time() + sek
    while time.time() < ende:
        rt.schlaf(5)
        if emulator_info().get("is_android_started"):
            adb_verbinden()
            if adb("shell", "getprop", "sys.boot_completed", timeout=15).strip() == "1":
                return


# ---------------------------------------------------------------------- 5. game
PLAY_ANMELDEN = ("melde dich an", "meldedichan", "sign in", "signin", "anmelden")
PLAY_UEBERSPRINGEN = ("überspringen", "uberspringen", "skip", "nicht jetzt", "nichtjetzt", "no thanks", "nein danke")
PLAY_KNOPF = ("installieren", "install")
PLAY_FERTIG = ("öffnen", "offnen", "spielen", "open", "play")


def spiel(paket: str) -> None:
    if spiel_installiert():
        return
    if rt.trocken:
        rt.log(f"Testlauf: Spiel ({paket}) fehlt – würde es aus dem Play Store installieren", action="trockenlauf")
        return
    rt.melde("einrichtung", "Installiert Clash of Clans aus dem Play Store")
    _manager("control", "-v", str(geraet.instanz), "show_window", timeout=30)
    gedrueckt = 0.0
    unbekannt = 0
    anmelden_getippt = 0
    ende = time.time() + 30 * 60
    while time.time() < ende:
        if spiel_installiert():
            rt.log("Einrichtung: Spiel installiert", action="einrichtung")
            return
        if not gedrueckt and not _google_seite():   # never close the user's open sign-in page
            adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", f"market://details?id={paket}",
                timeout=20)
            rt.schlaf(6)
        b, t = _texte()
        j = " ".join(ocr.norm(x[0]) for x in t)
        if ocr.gesperrt(t, nur_kauf=True) or ocr.hat(t, "zahlungs", "payment", "kreditkarte"):
            weg = ocr.finde(t, *PLAY_UEBERSPRINGEN)
            if weg:
                _tippe(*ocr.mitte(weg))
                continue
        google = _google_seite()
        if google or (any(w in j for w in PLAY_ANMELDEN) and not ocr.finde(t, *PLAY_KNOPF)):
            unbekannt = 0
            knopf = None if google else next((x for x in t if ocr.norm(x[0]).strip() in ("anmelden", "sign in")), None)
            if knopf and anmelden_getippt < 3:
                # opens Google's own sign-in page; the user types the rest. Right after boot the first tap can get lost.
                _tippe(*ocr.mitte(knopf), warte=8)
                anmelden_getippt += 1
                continue
            _fragen("Bitte im MuMu-Fenster mit deinem Google-Konto im Play Store anmelden. Der Bot merkt, wenn "
                    "du fertig bist, und installiert das Spiel dann selbst.", ["Weiter"], fertig=_angemeldet)
            continue
        if gedrueckt:
            prozent = re.search(r"(\d{1,3})\s?%", j)
            rt.melde("einrichtung", f"Lädt das Spiel herunter{f' ({prozent.group(1)} %)' if prozent else ''}")
            rt.schlaf(10)
            continue
        knopf = _install_knopf(t)
        if knopf:
            _tippe(*ocr.mitte(knopf), warte=4)
            gedrueckt = time.time()
            rt.log("Einrichtung: „Installieren“ im Play Store gedrückt", action="einrichtung")
            continue
        weg = ocr.finde(t, *PLAY_UEBERSPRINGEN)
        if weg:
            _tippe(*ocr.mitte(weg))
            continue
        # Loading screens (spinner, empty page) show nothing to read: wait about a minute before asking.
        unbekannt += 1
        if unbekannt < 6:
            rt.melde("einrichtung", "Wartet, bis der Play Store geladen ist")
            rt.schlaf(10)
            continue
        unbekannt = 0
        _fragen("Der Play Store zeigt etwas, das der Bot nicht kennt. Bitte im MuMu-Fenster Clash of Clans "
                "installieren und danach auf Weiter tippen.", ["Weiter"], fertig=_erkannt)
    raise EinrichtungFehler("Das Spiel wurde nach 30 min noch nicht installiert – bitte im Play Store nachsehen.")


def _angemeldet() -> bool:
    """True once the game page shows its install button (or the game is already there)."""
    try:
        if spiel_installiert():
            return True
        _, t = _texte()
        return _install_knopf(t) is not None
    except Exception:
        return False


def _google_seite() -> bool:
    """Google's account pages (e-mail, password, terms) belong to the user's sign-in."""
    try:
        akt = adb("shell", "dumpsys", "activity", "activities", timeout=15)
        zeile = next((z for z in akt.splitlines() if "topResumedActivity" in z or "mResumedActivity" in z), "")
        return "com.google.android.gms" in zeile
    except Exception:
        return False


def _erkannt() -> bool:
    """True once the screen is one the bot can handle again (sign-in, install button, game installed)."""
    try:
        if spiel_installiert():
            return True
        _, t = _texte()
        j = " ".join(ocr.norm(x[0]) for x in t)
        return _google_seite() or any(w in j for w in PLAY_ANMELDEN) or _install_knopf(t) is not None
    except Exception:
        return False


def _install_knopf(t):
    """The install button of the game itself: on the details page, never in "other devices" rows."""
    if ocr.hat(t, "weiteren geraten", "weiterengeraten", "other devices", "otherdevices"):
        titel = next((x for x in t if "clash of clans" in ocr.norm(x[0]).replace("  ", " ")), None)
        if titel is None:
            return None
        return next((x for x in t if ocr.hat([x], *PLAY_KNOPF) and abs(x[1][1] - titel[1][1]) < 40), None)
    knoepfe = [x for x in t if ocr.norm(x[0]).strip() in PLAY_KNOPF]
    return knoepfe[0] if len(knoepfe) == 1 else None


# ---------------------------------------------------------------------- all steps
def ausfuehren(account: str) -> None:
    """Run the first-time steps. Raises Abgebrochen when the user ends the bot in a question."""
    rt.melde("einrichtung", "Prüft die Einrichtung")
    mumu()
    instanz(account)
    if geraet.instanz is None:
        return
    starten()
    if rt.trocken and not emulator_info().get("is_android_started"):
        return
    sprache(account)
    spiel(str(konfig.wert("app_package") or geraet.paket or STANDARD_PAKET))
