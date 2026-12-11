"""Device: MuMu instance, adb, taps and swipes, and the game app itself.

Where the values come from (first match wins):
  instance / adb / Android user   account file in the dashboard vault (emulator: …), then config.local.json
  MuMu folder                     config.local.json (emulator.mumu_path), then the dashboard config (mumu_path)
  game package                    config.local.json (app_package), else detected among the installed apps
The bot only ever starts the emulator instance and the game, nothing else.
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import time
from pathlib import Path

from core import konfig
from core.laufzeit import rt

STANDARD_PAKET = "com.supercell.clashofclans"
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class GeraetFehlt(RuntimeError):
    """Emulator or game not usable; the message tells the user what to do."""


class _Geraet:
    def __init__(self):
        self.mumu = ""
        self.instanz: int | None = None
        self.adb_ziel = ""
        self.nutzer = 0
        self._paket = ""

    def einrichten(self, account_meta: dict | None = None, config: dict | None = None,
                   account: str | None = None) -> None:
        if config is None:
            home = Path(os.environ.get("DASHBOARD_CONTROL_HOME") or Path.home() / ".bot-control-center")
            try:
                config = json.loads((home / "config.json").read_text(encoding="utf-8-sig"))
            except (FileNotFoundError, ValueError):
                config = {}
        self.mumu = ""
        for kand in (konfig.wert("emulator.mumu_path"), config.get("mumu_path")):
            if kand and _mumu_ok(str(kand)):
                self.mumu = str(kand)
                break
        if not self.mumu:
            self.mumu = mumu_suchen() or str(konfig.wert("emulator.mumu_path") or "")
        # config.local.json wins over the vault account file (the setup writes new instances there)
        emu = {k: v for k, v in ((account_meta or {}).get("emulator") or {}).items() if v not in (None, "")}
        emu.update({k: v for k, v in ((konfig.konto(account or (account_meta or {}).get("id")) or {})
                                      .get("emulator") or {}).items() if v not in (None, "")})
        self.instanz = None
        if emu.get("instance") is not None:
            self.instanz = int(emu["instance"])
        if self.instanz is not None:
            self.adb_ziel = str(emu.get("adb") or f"127.0.0.1:{16384 + 32 * self.instanz}")
        self.nutzer = int(emu.get("android_user") or 0)
        self._paket = str(konfig.wert("app_package") or "")

    def pruefen(self) -> str | None:
        """None when the device settings are complete, otherwise a hint for the user."""
        if not self.mumu or not Path(self.manager_exe).exists():
            return ("MuMu Player nicht gefunden – den Ordner in config.local.json (emulator.mumu_path) eintragen "
                    "oder den Installer erneut starten.")
        if self.instanz is None:
            return ("Keine MuMu-Instanz für diesen Account – im Dashboard unter Accounts das Gerät wählen "
                    "oder den Installer erneut starten.")
        return None

    @property
    def adb_exe(self) -> str:
        for teil in ("nx_main", "shell"):
            p = os.path.join(self.mumu, teil, "adb.exe")
            if os.path.exists(p):
                return p
        return os.path.join(self.mumu, "nx_main", "adb.exe")

    @property
    def manager_exe(self) -> str:
        for teil in ("nx_main", "shell"):
            p = os.path.join(self.mumu, teil, "MuMuManager.exe")
            if os.path.exists(p):
                return p
        return os.path.join(self.mumu, "nx_main", "MuMuManager.exe")

    @property
    def paket(self) -> str:
        """Game package: from the config, else the first installed app that looks like the game."""
        if not self._paket:
            self._paket = paket_suchen() or STANDARD_PAKET
        return self._paket


def _mumu_ok(pfad: str) -> bool:
    return any(os.path.exists(os.path.join(pfad, t, "MuMuManager.exe")) for t in ("nx_main", "shell"))


def mumu_suchen() -> str | None:
    """MuMu Player folder on any drive (Program Files\\Netease\\MuMuPlayer*), None if not installed."""
    import string
    for lw in string.ascii_uppercase[2:]:
        for pf in ("Program Files", "Program Files (x86)"):
            basis = Path(f"{lw}:/") / pf / "Netease"
            if not basis.is_dir():
                continue
            for d in sorted(basis.glob("MuMuPlayer*")):
                if _mumu_ok(str(d)):
                    return str(d)
    return None


geraet = _Geraet()


# ---------------------------------------------------------------------- adb
def adb(*a, binaer: bool = False, timeout: float = 30):
    r = subprocess.run([geraet.adb_exe, "-s", geraet.adb_ziel, *a], capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, creationflags=_NOWIN)
    return r.stdout if binaer else r.stdout.decode(errors="ignore")


def adb_verbinden() -> str:
    try:
        r = subprocess.run([geraet.adb_exe, "connect", geraet.adb_ziel], capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL, creationflags=_NOWIN)
        return r.stdout.strip()
    except Exception as e:
        return f"Fehler: {e}"


def pakete() -> list[str]:
    """Third-party packages installed for the account's Android user ([] if the instance is off)."""
    try:
        out = adb("shell", "pm", "list", "packages", "-3", "--user", str(geraet.nutzer), timeout=20)
    except Exception:
        return []
    return sorted(z.split(":", 1)[1].strip() for z in out.splitlines() if z.startswith("package:"))


def paket_suchen(liste: list[str] | None = None) -> str | None:
    """The game among the installed apps: the official package first, then any regional build."""
    liste = pakete() if liste is None else liste
    if STANDARD_PAKET in liste:
        return STANDARD_PAKET
    return next((p for p in liste if re.search(r"clash\W?of\W?clans", p, re.I)), None)


# ---------------------------------------------------------------------- input
def _streu(x: float, y: float, s: int) -> tuple[int, int]:
    return int(x + random.randint(-s, s)), int(y + random.randint(-s, s))


def tippe(x: float, y: float, streu: int = 3, warte: float = 0.6) -> None:
    """One tap with a small random offset. Does nothing in a dry run."""
    rt.sicherer_punkt()
    if rt.trocken:
        return
    adb("shell", "input", "tap", *map(str, _streu(x, y, streu)), timeout=15)
    rt.schlaf(warte)


def tippe_viele(punkte, abstand_ms: int = 60) -> None:
    """Many taps in ONE adb call (troop deployment): saves about 150 ms of process start per tap."""
    rt.sicherer_punkt()
    if rt.trocken or not punkte:
        return
    teile = []
    for x, y in punkte:
        px, py = _streu(x, y, 4)
        teile.append(f"input tap {px} {py}")
        if abstand_ms:
            teile.append(f"sleep {abstand_ms / 1000:.2f}")
    adb("shell", "; ".join(teile), timeout=60)


def wische(x1, y1, x2, y2, ms: int = 400, warte: float = 0.6) -> None:
    rt.sicherer_punkt()
    if rt.trocken:
        return
    adb("shell", "input", "swipe", str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(ms), timeout=15)
    rt.schlaf(warte)


def zurueck(warte: float = 0.8) -> None:
    rt.sicherer_punkt()
    if rt.trocken:
        return
    adb("shell", "input", "keyevent", "4", timeout=15)
    rt.schlaf(warte)


# ---------------------------------------------------------------------- emulator
def emulator_info() -> dict:
    """MuMuManager info (read only). {} when the manager or the instance is missing."""
    if geraet.instanz is None or not os.path.exists(geraet.manager_exe):
        return {}
    try:
        r = subprocess.run([geraet.manager_exe, "info", "-v", str(geraet.instanz)], capture_output=True, timeout=30,
                           stdin=subprocess.DEVNULL, creationflags=_NOWIN)
        return json.loads(r.stdout.decode("utf-8", errors="ignore") or "{}")
    except Exception as e:
        rt.log(f"Gerät: MuMuManager antwortet nicht ({e})", level="warn")
        return {}


def emulator_laeuft() -> bool:
    return bool(emulator_info().get("is_android_started"))


def emulator_starten(warte_s: float = 180) -> bool:
    """Start the instance if it is off and wait until Android runs."""
    hinweis = geraet.pruefen()
    if hinweis:
        raise GeraetFehlt(hinweis)
    if emulator_laeuft():
        return True
    if rt.trocken:
        rt.log(f"Gerät: Instanz {geraet.instanz} ist aus (Testlauf: wird nicht gestartet)")
        return False
    rt.log(f"Gerät: Instanz {geraet.instanz} ist aus – starte sie", action="geraet")
    subprocess.run([geraet.manager_exe, "control", "-v", str(geraet.instanz), "launch"], capture_output=True,
                   timeout=60, stdin=subprocess.DEVNULL, creationflags=_NOWIN)
    ende = time.time() + warte_s
    while time.time() < ende:
        rt.schlaf(5)
        if emulator_laeuft():
            rt.schlaf(10)
            adb_verbinden()
            return True
    rt.log(f"Gerät: Instanz {geraet.instanz} läuft nach {warte_s:.0f} s noch nicht – in MuMu nachsehen",
           level="error")
    return False


# ---------------------------------------------------------------------- game
def spiel_installiert() -> bool:
    try:
        return geraet.paket in adb("shell", "pm", "list", "packages", "--user", str(geraet.nutzer), geraet.paket,
                                   timeout=20)
    except Exception:
        return False


def spiel_vorne() -> bool:
    try:
        return geraet.paket in adb("shell", "dumpsys window | grep mCurrentFocus", timeout=15)
    except Exception:
        return False


def spiel_starten() -> None:
    rt.log("Spiel wird geöffnet", action="spiel")
    if not rt.trocken:
        adb("shell", "monkey", "-p", geraet.paket, "-c", "android.intent.category.LAUNCHER", "1")


def spiel_beenden() -> None:
    rt.log("Spiel wird neu gestartet", action="spiel")
    if not rt.trocken:
        adb("shell", "am", "force-stop", geraet.paket)


def sicherstellen() -> bool:
    """Emulator on, adb connected, game in front."""
    if not emulator_starten():
        return False
    adb_verbinden()
    if not spiel_installiert():
        rt.log(f"Das Spiel ({geraet.paket}) ist auf Instanz {geraet.instanz} nicht installiert – "
               "in MuMu installieren oder app_package in config.local.json prüfen", level="error", action="spiel")
        return False
    if not spiel_vorne():
        spiel_starten()
        for _ in range(12):
            rt.schlaf(5)
            if spiel_vorne():
                break
        rt.schlaf(15)                                  # loading screen
    return spiel_vorne()
