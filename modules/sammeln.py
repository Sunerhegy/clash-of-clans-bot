"""Collect resources: tap the bubbles above full gold mines, elixir collectors and dark elixir drills.

A full collector shows a small beige speech bubble with the resource symbol (gold coin, pink drop, black drop).
The bubbles are found by colour: a beige frame (H 22-38, low saturation) around a centre in the resource colour.
After the taps the resources are read again; if nothing came in twice in a row, the module pauses for a few hours
so a wrong match never turns into endless taps. Only the home village; never a tap into the UI areas.
"""
from __future__ import annotations

import time

import cv2
import numpy as np

from core.bild import bild
from core.dorf import K, dorf_melden, texte
from core.geraet import tippe
from core.laufzeit import rt
from modules import Modul

# UI areas where a tap would open something else (name/level, resources, shield/chat, shop, buttons at the bottom)
SPERRE = ((0, 0, 260, 125), (620, 0, 860, 215), (0, 300, 110, 470), (760, 320, 860, 430), (0, 610, 860, 732))


def _gesperrt(x: int, y: int) -> bool:
    return any(x1 <= x <= x2 and y1 <= y <= y2 for x1, y1, x2, y2 in SPERRE)


def blasen(b) -> list[tuple[str, int, int]]:
    """(resource, x, y) of collector bubbles in a village screenshot."""
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    rahmen = ((h >= 20) & (h <= 40) & (s >= 20) & (s <= 95) & (v >= 120) & (v <= 215)).astype(np.uint8)
    rahmen = cv2.morphologyEx(rahmen, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(rahmen, 8)
    out = []
    for i in range(1, n):
        x, y, w, hh, fl = stats[i]
        if not (20 <= w <= 48 and 20 <= hh <= 52 and 0.6 <= w / hh <= 1.5 and fl >= 0.25 * w * hh):
            continue
        cx, cy = x + w // 2, y + hh // 2 - 2
        if _gesperrt(cx, cy):
            continue
        mh, ms, mv = (a[cy - 6:cy + 6, cx - 6:cx + 6] for a in (h, s, v))
        if mh.size == 0:
            continue
        if ((mh >= 135) & (mh <= 170) & (ms >= 120) & (mv >= 110)).mean() > 0.35:
            art = "elixier"
        elif ((mh >= 15) & (mh <= 34) & (ms >= 140) & (mv >= 170)).mean() > 0.35:
            art = "gold"
        elif ((mv <= 70) & (ms <= 160)).mean() > 0.45:
            art = "dunkles_elixier"
        else:
            continue
        out.append((art, int(cx), int(cy)))
    return out


class Sammeln(Modul):
    id = "sammeln"
    label = "Sammeln"
    icon = "plus"
    description = "Leert volle Goldminen, Elixiersammler und Dunkle-Elixier-Bohrer im Hauptdorf."
    settings = [
        {"key": "an", "type": "toggle", "label": "Ressourcen einsammeln", "default": True},
        {"key": "intervall_min", "type": "number", "label": "Wieder prüfen nach", "default": 30, "min": 5,
         "max": 720, "unit": "min"},
    ]
    kennzahlen = [{"key": "gesammelt_heute", "label": "Eingesammelt heute"}]
    knoten = [{"id": "sammeln", "label": "Sammler leeren", "kind": "action",
               "description": "Blasen über vollen Sammlern antippen"}]
    zaehler = ["sammeln"]

    def __init__(self):
        super().__init__()
        self.leer_in_folge = 0

    def laufen(self, dorf: dict) -> bool:
        from modules.nachtdorf import im_nachtdorf
        b = bild()
        if im_nachtdorf(b):
            self.spaeter(5)
            return False
        gefunden = blasen(b)
        self.spaeter(float(self.wert("intervall_min")))
        if not gefunden:
            return False
        rt.melde("sammeln", f"Sammelt Ressourcen ({len(gefunden)} Sammler)")
        vorher = {k: dorf.get(k) or 0 for k in ("gold", "elixier", "dunkles_elixier")}
        for _art, x, y in gefunden[:12]:
            tippe(x, y, streu=2, warte=0.5)
        tippe(*K["weg"], streu=1, warte=0.8)                     # close a building info that may have opened
        _, t = texte()
        nachher = dorf_melden(t)
        plus = {k: (nachher.get(k) or 0) - v for k, v in vorher.items() if nachher.get(k) and v}
        if any(p > 0 for p in plus.values()):
            self.leer_in_folge = 0
            n = rt.zaehle("sammeln")
            rt.kennzahl(gesammelt_heute=n)
            rt.log("Sammler geleert: " + ", ".join(f"{k} +{p:,}".replace(",", ".") for k, p in plus.items() if p > 0),
                   action="sammeln")
            return True
        self.leer_in_folge += 1
        rt.log(f"Sammler: {len(gefunden)} Blase(n) angetippt, aber nichts kam hinzu", level="warn", action="sammeln")
        rt.beweisbild(b, "sammeln_ohne_ertrag")
        if self.leer_in_folge >= 2:
            rt.log("Sammler: pausiert 6 h, die Erkennung passt hier nicht", level="warn", action="sammeln")
            self.spaeter(360)
        return False
