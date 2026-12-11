"""Runtime: everything a bot step reports to or asks from the dashboard link.

One object `rt` per process. Works without a link as well (tools, tests): then it prints to the console.

- schlaf(s)        pause that reacts to Stop at once
- sicherer_punkt() check for Stop and wait out a Pause (between two actions)
- melde()          loop node + activity + status
- log()            console + dashboard log
- zaehle()         daily and total counters in runtime/fortschritt_<account>.json (survive restarts)
Settings are read from the link on every call, so changes in the dashboard apply without a restart.
"""
from __future__ import annotations

import datetime
import json
import threading
import time
from pathlib import Path

HIER = Path(__file__).resolve().parent.parent
RUNTIME = HIER / "runtime"
TEMPO = {"normal": 1.0, "vorsichtig": 1.5, "schnell": 0.75, "turbo": 0.5}

# Dashboard shortcut "Wall farming". When it is not "aus", these values win over the single settings
# (which stay stored and apply again once the shortcut is back on "aus").
MAUERN_FARMEN = {
    "hauptdorf": {                         # attack non-stop, put the loot straight into walls, nothing else
        "angriff.an": True, "angriff.stopp_wenn_voll": False, "angriff.bedarf": False,
        "angriff.max_pro_tag": 0, "angriff.max_pro_stunde": 0, "angriff.warten_min": 0,
        "upgrade.an": True, "upgrade.gebaeude": False, "upgrade.labor": False, "upgrade.mauern": True,
        "upgrade.mauern_ab": 0, "upgrade.mauern_ressource": "beides", "upgrade.mauern_max": 50,
        "upgrade.intervall_min": 1,
        "nachtdorf.an": False,
    },
    "nachtdorf": {                         # builder base only: attack and walls, no stop limits
        "angriff.an": False, "upgrade.an": False,
        "reise.an": True, "nachtdorf.an": True, "nachtdorf.angriffe": True, "nachtdorf.mauern": True,
        "nachtdorf.nur_wenn_voll": False, "nachtdorf.bis_voll": False, "nachtdorf.bis_kronen": False,
        "nachtdorf.ziel_elixier": 0, "nachtdorf.max_angriffe": 0, "nachtdorf.mauern_rest": 0,
        "nachtdorf.pro_besuch": 50,
    },
}


class Abbruch(Exception):
    """Stop from the user: the bot ends, game and emulator stay open."""


class _Laufzeit:
    def __init__(self):
        self.link = None
        self.account = "main"
        self.trocken = False
        self.knoten = "start"
        self._haupt = threading.get_ident()
        self._lock = threading.RLock()
        self._fs: dict = {}
        self.hauptdorf_voll = 0.0         # monotonic: last time all home village storages were full
        self.nd_voll = 0.0                # monotonic: builder base finished for now (storage full or star bonus)

    # ------------------------------------------------------------------ setup
    def einrichten(self, link=None, account: str = "main", trocken: bool = False) -> None:
        self.link, self.account, self.trocken = link, account, trocken
        self._haupt = threading.get_ident()
        self._fs_laden()

    @property
    def im_haupt(self) -> bool:
        return threading.get_ident() == self._haupt

    # ------------------------------------------------------------------ settings
    def wert(self, key: str, default=None):
        if self.link is None:
            return default
        if not key.startswith("allgemein."):
            modus = str(self.link.get("allgemein.mauern_farmen", "aus") or "aus")
            vorrang = MAUERN_FARMEN.get(modus)
            if vorrang is not None:
                if key in vorrang:
                    return vorrang[key]
                if modus == "hauptdorf" and key == "upgrade.mauern_bis_level":
                    return int(self.link.get("allgemein.mauern_farmen_bis", 0) or 0)
        v = self.link.get(key, default)
        return default if v is None else v

    @property
    def tempo(self) -> float:
        return TEMPO.get(str(self.wert("allgemein.tempo", "normal")), 1.0)

    # ------------------------------------------------------------------ control
    def pruefe(self) -> None:
        if self.im_haupt and self.link is not None and self.link.stop_requested:
            raise Abbruch("Stopp angefordert")

    def schlaf(self, s: float) -> None:
        """Short in-game pauses (<= 5 s) follow the play speed, long waits do not."""
        if s <= 0:
            return
        if s <= 5:
            s *= self.tempo
        if not self.im_haupt or self.link is None:
            time.sleep(s)
            return
        self.pruefe()
        if not self.link.sleep(s):
            raise Abbruch("Stopp angefordert")

    def sicherer_punkt(self) -> None:
        self.pruefe()
        if self.link is not None and self.link.paused:
            self.log("Pausiert – wartet auf Weiter", action="pause")
            if not self.link.wait_if_paused():
                raise Abbruch("Stopp angefordert")
            self.log("Weiter nach Pause", action="pause")
        self.pruefe()

    def warte(self, sekunden: float, knoten: str, text: str) -> None:
        """Long planned wait (status waiting). Reacts to Stop, Pause and dashboard buttons."""
        self.melde(knoten, text, status="waiting")
        ende = time.time() + sekunden
        while time.time() < ende:
            self.sicherer_punkt()
            if self.link is not None and not self.link._forced.empty():
                return                                     # button pressed: continue at once
            rest = min(5.0, ende - time.time())
            if rest > 0 and self.link is not None and not self.link.sleep(rest):
                raise Abbruch("Stopp angefordert")
            elif rest > 0 and self.link is None:
                time.sleep(rest)

    # ------------------------------------------------------------------ reporting
    def melde(self, knoten: str, aktivitaet: str, status: str = "running") -> None:
        self.knoten = knoten
        if self.link is not None:
            self.link.update(status=status, activity=aktivitaet, loop_node_id=knoten)
        else:
            print(f"[{knoten}] {aktivitaet}", flush=True)

    def log(self, text: str, level: str = "info", action: str = "bot") -> None:
        if self.link is not None:
            self.link.log(level, action, text, node=self.knoten)
        else:
            print(f"[{level}] {action}: {text}", flush=True)

    def kennzahl(self, **kz) -> None:
        if self.link is not None and kz:
            self.link.update(metrics=kz)

    # ------------------------------------------------------------------ counters (per day, per account)
    def _fs_datei(self) -> Path:
        return RUNTIME / f"fortschritt_{self.account}.json"

    def _fs_laden(self) -> None:
        try:
            self._fs = json.loads(self._fs_datei().read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self._fs = {}
        heute = datetime.date.today().isoformat()
        if self._fs.get("tag") != heute:
            self._fs = {"tag": heute, "heute": {}, "gesamt": self._fs.get("gesamt", {})}

    def speichere(self) -> None:
        with self._lock:
            RUNTIME.mkdir(parents=True, exist_ok=True)
            tmp = self._fs_datei().with_suffix(".tmp")
            tmp.write_text(json.dumps(self._fs, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._fs_datei())

    def heute(self, key: str) -> int:
        if self._fs.get("tag") != datetime.date.today().isoformat():
            self._fs_laden()
        return int(self._fs.get("heute", {}).get(key, 0))

    def zaehle(self, key: str, n: int = 1) -> int:
        """Raise the daily and total counter, report them as metric <key>_heute and progress <key>."""
        with self._lock:
            self.heute(key)
            self._fs.setdefault("heute", {})[key] = self.heute(key) + n
            g = self._fs.setdefault("gesamt", {})
            g[key] = int(g.get(key, 0)) + n
            self.speichere()
        if self.link is not None:
            self.link.update(metrics={f"{key}_heute": self.heute(key)}, progress={key: g[key]})
        return self.heute(key)

    def zaehler_melden(self, keys) -> None:
        if self.link is None:
            return
        g = self._fs.get("gesamt", {})
        self.link.update(metrics={f"{k}_heute": self.heute(k) for k in keys},
                         progress={k: int(g.get(k, 0)) for k in keys})

    # ------------------------------------------------------------------ images
    @staticmethod
    def jpeg(b, breite: int = 540, qualitaet: int = 60) -> bytes:
        import cv2
        if b is None:
            return b""
        h, w = b.shape[:2]
        if w > breite:
            b = cv2.resize(b, (breite, h * breite // w), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", b, [cv2.IMWRITE_JPEG_QUALITY, qualitaet])
        return buf.tobytes() if ok else b""

    def beweisbild(self, b, tag: str) -> None:
        if self.link is not None and b is not None:
            try:
                self.link.save_screenshot(self.jpeg(b, 860, 75), tag)
            except Exception:
                pass


rt = _Laufzeit()
