"""Boat between the home village and the builder base.

 - Home village: the boat sits bottom left at the water. A speech bubble with a ship floats above it; a tap on it
   sails over at once (no confirm dialog).
 - Builder base: the boat sits top right at the pier behind the strip of forest.
 - The boat is found by template matching (red and white sail, vorlagen/hd_boot.png + nd_boot.png, several sizes).
   The camera is moved with slow swipes until the boat is in view.
The section "Reise" in the dashboard switches the trips off; then the builder base module cannot run.
"""
from __future__ import annotations

from pathlib import Path

import cv2

from core.bild import bild
from core.dorf import ins_dorf, zustand
from core.geraet import sicherstellen, spiel_beenden, tippe, wische
from core.laufzeit import rt

VORLAGEN = Path(__file__).resolve().parents[1] / "vorlagen"
WEG_HD = [None, (250, 550, 600, 250), (250, 550, 600, 250), (600, 250, 250, 550), (600, 550, 250, 250),
          (250, 250, 600, 550)]
WEG_ND = [None, (650, 250, 300, 450), (600, 200, 350, 500), (600, 200, 350, 500), (350, 500, 600, 200),
          (300, 450, 650, 250)]

# (file, threshold, scales): the ship bubble above the boat (same in both villages) first, then the boat itself
VORLAGE_LISTE = [("boot_blase.png", 0.75, (0.8, 0.9, 1.0, 1.1, 1.2)),
                 ("nd_boot.png", 0.62, (0.6, 0.7, 0.8, 0.9, 1.0, 1.15)),
                 ("hd_boot.png", 0.62, (0.5, 0.6, 0.7, 0.8, 0.9, 1.0))]

ID = "reise"
LABEL = "Reise"
ICON = "jump"
DESCRIPTION = "Fährt mit dem Boot zwischen Heimatdorf und Nachtdorf. Aus: der Bot bleibt im Heimatdorf."
SETTINGS = [
    {"key": "an", "type": "toggle", "label": "Mit dem Boot fahren", "default": True,
     "help": "Nötig für das Nachtdorf. Steht der Bot nach einem Neustart im Nachtdorf, fährt er damit zurück."},
]


def erlaubt() -> bool:
    return bool(rt.wert("reise.an", True))


def boot_finden(b, mit_wert: bool = False):
    """Centre of the bubble or boat in the image, or None."""
    feld = b[60:640]
    for n, schwelle, groessen in VORLAGE_LISTE:
        v = cv2.imread(str(VORLAGEN / n))
        if v is None:
            continue
        best = (0.0, None)
        for s in groessen:
            vv = cv2.resize(v, None, fx=s, fy=s)
            r = cv2.matchTemplate(feld, vv, cv2.TM_CCOEFF_NORMED)
            _, m, _, ort = cv2.minMaxLoc(r)
            if m > best[0]:
                best = (m, (ort[0] + vv.shape[1] // 2, ort[1] + 60 + vv.shape[0] // 2))
        if best[0] >= schwelle:
            return (best[1], n, round(best[0], 2)) if mit_wert else best[1]
    return None


def _fahren(ziel_nacht: bool) -> bool:
    from modules.nachtdorf import im_nachtdorf as ist_nachtdorf   # a covered bar does not count as home village
    name = "Nachtdorf" if ziel_nacht else "Heimatdorf"
    if not erlaubt():
        rt.log(f"Reise ins {name} ist im Dashboard ausgeschaltet", action="reise")
        return False
    for runde in range(2):
        if runde:                                              # camera lost: a game restart resets it
            rt.log(f"Boot ins {name} nicht gefunden – Spiel neu öffnen (Kamera zurücksetzen)", action="reise")
            spiel_beenden()
            rt.schlaf(3)
            sicherstellen()
            rt.schlaf(15)
        if not ins_dorf(4):
            continue
        b = bild()
        if ist_nachtdorf(b) == ziel_nacht:
            return True
        for w in (WEG_HD if ziel_nacht else WEG_ND):
            if w:
                tippe(175, 10, streu=1, warte=0.3)            # release the selection, otherwise the swipe moves nothing
                wische(*w, ms=1200, warte=1.5)                 # slow: fast swipes keep sliding
                b = bild()
            pos = boot_finden(b)
            if not pos:
                continue
            tippe(*pos, streu=4, warte=4.0)
            for _ in range(8):
                b = bild()
                if ist_nachtdorf(b) == ziel_nacht and zustand(b)[0] == "dorf":
                    rt.log(f"Mit dem Boot ins {name}", action="reise")
                    return True
                rt.schlaf(1.5)
            break                                              # the tap hit something else: back to the village
    rt.log(f"Boot ins {name} nicht gefunden", level="warn", action="reise")
    rt.beweisbild(bild(), "reise_" + ("nd" if ziel_nacht else "hd"))
    return False


def ins_nachtdorf() -> bool:
    return _fahren(True)


def ins_hauptdorf() -> bool:
    return _fahren(False)
