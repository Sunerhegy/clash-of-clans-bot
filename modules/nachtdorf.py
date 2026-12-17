"""Builder base: attacks for trophies, emptying the elixir cart, and walls paid with builder base resources.

Screen layout (German game language, 860x732 screenshots):
 - Detection: the builder base shows only gold, elixir and gems at the top right; the third bar carries a green gem
   icon (the home village shows dark elixir there).
 - Attack: "Kampf" (60,680) -> window "Angriff ausfuehren" -> "Jetzt suchen!" -> preparation "Kampf beginnt in".
   Cards at y=670: hero x=50, troops from x=140 in steps of 75. Two phases: phase 2 only after 100 % in phase 1
   (again "Kampf beginnt in"; the camera first moves through a tunnel, so the bot waits 3.5 s).
 - Magic items sit at y 550-590 left/centre: never deploy there.
 - Deploying: find the red border by colour, cast rays from the centre at 45/135/225/315 degrees and deploy 20 px
   behind the last red pixel. Troops are split over two sides; one stack dies to splash damage.
 - Elixir cart (top right by the water) = defence rewards: every own attack completes a defence and fills it.
 - Walls: build menu as in the home village; the wall dialog has a gold and an elixir button.
Fixed in code: never gems, never magic items or the shop, never upgrade buildings in the builder base.
"""
from __future__ import annotations

import math
import random
import re
import time
from pathlib import Path

import cv2
import numpy as np

from core import ocr
from core.bild import bild
from core.dorf import lager_max, rotes_x, texte
from core.geraet import tippe, wische, zurueck
from core.laufzeit import rt
from modules import Modul, nd_plan

SLOTS = [140, 215, 290, 365, 440, 515, 590, 665, 740, 815]
HELD = (50, 670)
MITTE = (430, 330)
SPERRE = (110, 530, 470, 605)          # magic items: never tap inside
KAMPF = (60, 680)
BOMBER_KARTE = (363, 430)              # star laboratory "upgrade units": bomber = 3rd card, top row
VORLAGEN = Path(__file__).resolve().parents[1] / "vorlagen"
# phase 2: edge points outside the outer wall; never "end battle" (15-125, 550-590)
RAND_P2 = [(45, 420), (815, 180), (200, 600), (45, 250), (815, 420), (660, 600)]
WEG_KARRE = [None, (430, 180, 430, 520), (560, 200, 360, 420), (360, 420, 560, 200), (300, 450, 600, 200)]
# full cart first: the bubble template alone can match an elixir collector bubble
VORLAGEN_KARRE = [VORLAGEN / n for n in
                  ("nd_karre_voll2.png", "nd_karre_leer2.png", "nd_karre_blase.png", "nd_karre_voll.png", "nd_karre.png")]


def ist_nachtdorf(b) -> bool:
    """Third resource bar at the top right with a green gem = builder base (home village: dark elixir)."""
    t = b[84:122, 812:856]
    hsv = cv2.cvtColor(t, cv2.COLOR_BGR2HSV)
    gruen = ((hsv[..., 0] >= 35) & (hsv[..., 0] <= 85) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120)).mean()
    return float(gruen) > 0.18


def im_nachtdorf(b, t=None) -> bool:
    """Like ist_nachtdorf, but also when a window covers the gem bar: star counter "n/10" at the bottom left."""
    if ist_nachtdorf(b):
        return True
    t = ocr.lese(b) if t is None else t
    return any(re.fullmatch(r"\W*\d{1,2}/10", x[0].strip()) and x[1][0] < 140 and x[1][1] > 560 for x in t) or \
        ocr.hat(t, "o.t.t.o", "sternbonus", "star bonus")


def nd_sterne(t) -> tuple[int, int] | None:
    """Star counter "n/10" above the attack button; it disappears after the bonus until the daily reset."""
    for x in t:
        m = re.fullmatch(r"\W*(\d{1,2})/(\d{1,2})", x[0].strip())
        if m and x[1][0] < 140 and x[1][1] > 560:
            return int(m.group(1)), int(m.group(2))
    return None


def nd_ressourcen(t) -> dict:
    """Gold/elixir at the top right by fixed row, so a missing gold number never shifts elixir into gold."""
    out = {}
    for x in t:
        z = ocr.zahl(x[0])
        if z is None or "/" in x[0] or x[1][0] < 640 or x[1][3] > 86:
            continue
        n = "gold" if x[1][1] < 44 else "elixier"
        out.setdefault(n, z)
    return out


def _n(s: str) -> str:
    return re.sub(r"[^a-z0-9%+\-]", "", ocr.norm(s))


def _rot(b):
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    return (((hsv[..., 0] < 8) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 110)).astype(np.uint8)


def _randpunkt(rot, w: float, ab: int = 20):
    """(x, y, border_radius) just outside the red border in direction w (degrees), or None."""
    a = math.radians(w)
    letzt = None
    for r in range(40, 650):
        x, y = int(MITTE[0] + r * math.cos(a)), int(MITTE[1] + r * math.sin(a))
        if not (0 <= x < 860 and 60 <= y < 625):
            break
        if rot[y, x]:
            letzt = r
    if letzt is None:
        return None
    r = letzt + ab
    x, y = int(MITTE[0] + r * math.cos(a)), int(MITTE[1] + r * math.sin(a))
    if not (5 <= x < 855 and 65 <= y < 620):
        return None
    if SPERRE[0] < x < SPERRE[2] and SPERRE[1] < y < SPERRE[3]:
        return None
    return x, y, letzt


def offene_karten(b, roh: bool = False) -> list:
    """Card bar during battle. The card colour depends on the troop (baby dragon green, P.E.K.K.A blue), the height
    does not: a deployed card moves up and covers the strip at y 631-633, a waiting one leaves it dark. Grey rim =
    dead, pale rim = empty slot. The selected waiting card is up as well, but clear blue without a health bar.
    Returns the x of the waiting cards."""
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    aus, werte = [], []
    for x in SLOTS:
        h, s_, v = (float(q) for q in np.median(hsv[655:690, x - 30:x - 24].reshape(-1, 3), axis=0))
        oben = float(np.median(hsv[631:634, x - 25:x + 25, 2]))
        z = hsv[640:655, x - 28:x + 28]
        balken = float(((z[..., 0] > 30) & (z[..., 0] < 65) & (z[..., 1] > 140) & (z[..., 2] > 120)).mean())
        werte.append((round(h), round(s_), round(v), round(oben), round(balken, 2)))
        lebt = s_ > 120 and v > 120
        if lebt and (oben < 120 or (h > 102 and balken < 0.05)):
            aus.append(x)
    return (aus, werte) if roh else aus


def held_offen(b) -> bool:
    """Hero card waiting to be deployed: coloured (not dead) and not lifted. A deployed hero card moves up and
    covers the dark strip at y 631-633."""
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    bunt = float((hsv[660:705, 25:75, 1] > 90).mean())
    return bunt > 0.35 and float(np.median(hsv[631:634, 25:75, 2])) < 80      # dark strip above = card is down


class Nachtdorf(Modul):
    id = "nachtdorf"
    label = "Nachtdorf"
    icon = "flag"
    ort = "nacht"
    description = ("Greift im Nachtdorf für Pokale an, leert regelmäßig die Elixierkarre und kann das "
                   "Nachtdorf-Elixier in Mauern stecken. Gebäude im Nachtdorf werden nie verbessert.")
    settings = [
        {"key": "an", "type": "toggle", "label": "Nachtdorf spielen", "default": False},
        {"key": "angriffe", "type": "toggle", "label": "Angreifen", "default": True,
         "help": "Jeder Angriff bringt Pokale und füllt die Elixierkarre."},
        {"key": "plan", "type": "dropdown", "label": "Truppen absetzen", "default": "gezielt",
         "help": "Geplant: sucht die Meisterhütte und greift die nächstgelegene Seite an. Außen zuerst, dann Held und "
                 "Mitte, die Karten 3 und 4 (z. B. Mauerbrecher) dahinter.",
         "options": [{"value": "gezielt", "label": "Geplant: Seite an der Meisterhütte"},
                     {"value": "faecher", "label": "Geplant: breiter Fächer (z. B. Babydrachen)"},
                     {"value": "zwei", "label": "Geplant: Fächer über zwei Seiten (z. B. Babydrachen)"},
                     {"value": "split", "label": "Auf zwei Seiten verteilt"},
                     {"value": "stapel", "label": "Alles an einer Seite"}]},
        {"key": "karre_alle", "type": "number", "label": "Elixierkarre leeren alle", "default": 5, "min": 1,
         "max": 30, "unit": "Angriffe"},
        {"key": "mauern", "type": "toggle", "label": "Mauern verbessern", "default": False},
        {"key": "mauern_ressource", "type": "dropdown", "label": "Mauern bezahlen mit", "default": "elixier",
         "options": [{"value": "elixier", "label": "Nur Elixier"}, {"value": "gold", "label": "Nur Gold"},
                     {"value": "beides", "label": "Was gerade mehr da ist"}]},
        {"key": "mauern_ab_elixier", "type": "number", "label": "Mauern erst ab Nachtdorf-Elixier", "default": 0,
         "min": 0, "max": 10000000, "help": "Erst sammeln, dann alles auf einmal in Mauern stecken. "
         "0 = nach jedem Angriff."},
        {"key": "mauern_rest", "type": "number", "label": "Mindestens übrig lassen", "default": 0, "min": 0,
         "max": 10000000, "unit": "Elixier/Gold"},
        {"key": "sternlabor", "type": "toggle", "label": "Sternenlabor nutzen", "default": False,
         "help": "Ist im Sternenlabor nichts in Arbeit, startet der Bot eine Bombenwerfer-Verbesserung mit "
                 "Nachtdorf-Elixier."},
        {"key": "ziel_elixier", "type": "number", "label": "Aufhören bei Nachtdorf-Elixier", "default": 0, "min": 0,
         "max": 50000000, "help": "0 = endlos. Ist das Ziel erreicht, greift der Bot im Nachtdorf nicht mehr an."},
        {"key": "max_angriffe", "type": "number", "label": "Höchstens Angriffe am Stück", "default": 0, "min": 0,
         "max": 500, "help": "0 = unbegrenzt"},
        {"key": "bis_voll", "type": "toggle", "label": "Aufhören, wenn Gold- und Elixierlager voll sind", "default": True},
        {"key": "bis_kronen", "type": "toggle", "label": "Aufhören, wenn der Sternbonus voll ist",
         "default": False, "help": "Weitere Angriffe bringen danach nur noch Pokale."},
        {"key": "nur_wenn_voll", "type": "toggle", "label": "Nur wenn die Hauptdorf-Lager voll sind", "default": True,
         "help": "Erst das Hauptdorf versorgen, dann ins Nachtdorf."},
        {"key": "pro_besuch", "type": "number", "label": "Angriffe pro Besuch", "default": 8, "min": 1, "max": 50,
         "help": "Danach zurück ins Hauptdorf, um Bauarbeiter und Lager zu prüfen."},
    ]
    kennzahlen = [
        {"key": "nd_angriffe_heute", "label": "Nachtdorf-Angriffe heute"},
        {"key": "nd_schaden", "label": "Letzter Schaden"},
        {"key": "nd_schnitt", "label": "Schnitt Schaden"},
        {"key": "nd_pokale", "label": "Nachtdorf-Pokale"},
        {"key": "nd_elixier", "label": "Nachtdorf-Elixier"},
        {"key": "nd_gold", "label": "Nachtdorf-Gold"},
        {"key": "nd_mauern_heute", "label": "Nachtdorf-Mauern heute"},
    ]
    knoten = [
        {"id": "nd_reise", "label": "Ins Nachtdorf", "kind": "action", "description": "Mit dem Boot hinüber"},
        {"id": "nd_angriff", "label": "Nachtdorf-Angriff", "kind": "mode",
         "description": "Suchen, auf zwei Seiten absetzen, Heldenfähigkeit, Phase 2"},
        {"id": "nd_karre", "label": "Elixierkarre", "kind": "action", "description": "Alle N Angriffe einsammeln"},
        {"id": "nd_mauern", "label": "Nachtdorf-Mauern", "kind": "mode",
         "description": "Freie Bauarbeiter: Mauern verbessern"},
    ]
    zaehler = ["nd_angriffe", "nd_mauern", "nd_karre"]

    def __init__(self):
        super().__init__()
        self.seit_karre = 99                    # empty the cart on the first visit
        self.am_stueck = 0
        self.schaeden: list[int] = []
        self.mauern_spaeter = 0.0
        self.gold_spaeter = 0.0
        self.nd_max = 0                         # elixir storage capacity (read from the bar tooltip)
        self.nd_gold_max = 0
        self.labor_spaeter = 0.0
        self.kronen_vorher = 0
        self.ziel_gemeldet = False
        self._p0_bild = 0.0
        self._punkte: list = []
        self._nach = 0
        self._gescrollt = False

    def _elixier_voll(self, res: dict) -> bool:
        """The bar looks full before the storage is; compare the number against the capacity."""
        el = res.get("elixier") or 0
        if not self.nd_max:
            m = lager_max(67)
            if m:
                self.nd_max = m
                rt.log(f"Nachtdorf: Elixierlager fasst {m:,}".replace(",", "."), action="nachtdorf")
        if self.nd_max:
            return el >= self.nd_max - 2000
        from tools.lager import fuellstand_nd                  # fallback: the bar
        return fuellstand_nd(bild())["elixier_voll"]

    def _gold_voll(self, res: dict) -> bool:
        """Builder gold comes straight from the attacks, so "full" needs it as well as the elixir."""
        if not self.nd_gold_max:
            m = lager_max(30)
            if m and self.nd_max and m > 2 * self.nd_max:
                m = self.nd_max                                # gaps between the digits read as 1
            if m:
                self.nd_gold_max = m
                rt.log(f"Nachtdorf: Goldlager fasst {m:,}".replace(",", "."), action="nachtdorf")
        if self.nd_gold_max:
            return (res.get("gold") or 0) >= self.nd_gold_max - 2000
        from tools.lager import fuellstand_nd
        return fuellstand_nd(bild())["gold_voll"]

    # ------------------------------------------------------------------ star laboratory
    def sternlabor(self) -> None:
        """If nothing is in progress in the star laboratory, upgrade the bomber by one level with builder base
        elixir. Never gems ("Direkt verbessern" at the top right of the lab)."""
        rt.melde("nd_labor", "Prüft das Sternenlabor")
        self.labor_spaeter = time.monotonic() + 3 * 3600
        v = cv2.imread(str(VORLAGEN / "nd_sternlabor.png"))
        pos = None
        for weg in (None,) + tuple(WEG_KARRE[1:]):
            if weg:
                tippe(175, 10, streu=1, warte=0)
                time.sleep(0.3)
                wische(*weg, ms=1200, warte=0)
                time.sleep(1.2)
            pos = self._karre_finden(bild(), [v]) if v is not None else None
            if pos:
                break
        if not pos:
            rt.log("Sternenlabor nicht gefunden", level="warn", action="nachtdorf")
            self.labor_spaeter = time.monotonic() + 3600
            return
        f = None
        for _ in range(2):                                     # the first tap sometimes only deselects
            tippe(*pos, warte=0)
            time.sleep(1.2)
            _, t = texte()
            f = ocr.finde(t, "forschen")
            if f:
                break
        if not f:
            rt.log(f"Sternenlabor: Knopf „Forschen“ fehlt – {[x[0] for x in t][:8]}", level="debug",
                   action="nachtdorf")
            tippe(175, 10, streu=1, warte=0.5)
            return
        tippe(*ocr.mitte(f), warte=0)
        time.sleep(1.8)
        b, t = texte()
        try:
            if ocr.hat(t, "verbesserung:", "gesamtdauer"):
                sek = 0
                if not any(215 < x[1][1] < 270 and x[1][0] < 600 for x in t):
                    time.sleep(1.5)                            # time field may still be empty on the first read
                    b, t = texte()
                for x in t:                                    # time field below "Gesamtdauer:", e.g. "1d 20H 42M"
                    z = _n(x[0]).replace("id", "1d").replace("ld", "1d")
                    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", z)
                    if m and z and 215 < x[1][1] < 270 and x[1][0] < 600:
                        sek = sum(int(g or 0) * f for g, f in zip(m.groups(), (86400, 3600, 60, 1)))
                        break
                was = next((x[0] for x in t if 160 < x[1][1] < 200 and x[1][0] < 600), "?")
                rt.log(f"Sternenlabor belegt ({was}, noch {sek // 3600} h)", action="nachtdorf")
                if sek > 0:
                    self.labor_spaeter = time.monotonic() + sek + 120
                return
            tippe(*BOMBER_KARTE, warte=0)
            time.sleep(1.5)
            b, t = texte()
            # cost button: only a large elixir number (gem prices are small) and no purchase word
            k = [x for x in t if (ocr.zahl(x[0].replace(" ", "")) or 0) >= 100_000 and x[1][1] > 380]
            # the dialog may show only the ability name instead of the unit name
            if not ocr.hat(t, "bombenwerfer", "bomber", "springende bombe", "springendebombe") or not k \
                    or ocr.gesperrt(t, nur_kauf=True):
                rt.log(f"Sternenlabor: Dialog nicht eindeutig – nichts getippt {[x[0] for x in t][:10]}",
                       level="warn", action="nachtdorf")
                rt.beweisbild(b, "labor_bomber")
                return
            ziel = max(k, key=lambda x: x[1][1])
            tippe(*ocr.mitte(ziel), warte=0)
            time.sleep(1.5)
            _, t = texte()
            if ocr.hat(t, "verbesserung:", "gesamtdauer") and ocr.hat(t, "bombenwerfer", "bomber"):
                rt.log(f"Sternenlabor: Bombenwerfer wird verbessert ({ocr.zahl(ziel[0].replace(' ', '')):,} Elixier)"
                       .replace(",", "."), action="nachtdorf")
            else:
                rt.log(f"Sternenlabor: Start nicht bestätigt – {[x[0] for x in t][:10]}", level="warn",
                       action="nachtdorf")
                rt.beweisbild(bild(), "labor_bomber_start")
        finally:
            x = rotes_x(bild(), (560, 30, 860, 220))           # close button of the lab window at about (805,87)
            if x:
                tippe(*x, warte=1.0)
            else:
                zurueck(1.0)

    # ------------------------------------------------------------------ flow
    def faellig(self, dorf: dict) -> bool:
        if not super().faellig(dorf):
            return False
        if self.wert("nur_wenn_voll"):                       # set by the attack module (rt.hauptdorf_voll)
            v = getattr(rt, "hauptdorf_voll", 0.0)
            return bool(v) and time.monotonic() - v < 3600
        return True

    def laufen(self, dorf: dict) -> bool:
        from core.dorf import ins_dorf
        from modules.reise import ins_hauptdorf, ins_nachtdorf
        rt.melde("nd_reise", "Fährt ins Nachtdorf")
        if not ins_nachtdorf():
            rt.log("Nachtdorf: Boot nicht gefunden – später nochmal", level="warn", action="nachtdorf")
            self.spaeter(10)
            return False
        getan, fehl = False, 0
        try:
            for _ in range(int(self.wert("pro_besuch") or 8)):
                rt.sicherer_punkt()
                naechster = self.naechster
                if self._runde():
                    getan, fehl = True, 0
                else:
                    fehl += 1
                if self.naechster > naechster or fehl >= 2:   # goal reached / nothing to do / failed twice
                    break
                ins_dorf(4)                                    # dialogs after the battle (in the builder base)
        finally:
            rt.melde("nd_reise", "Fährt zurück ins Hauptdorf")
            if not ins_hauptdorf():
                rt.log("Nachtdorf: Rückweg ins Hauptdorf ging nicht", level="warn", action="nachtdorf")
        self.spaeter(1 if getan else 10)
        return getan

    def _runde(self) -> bool:
        """One pass in the builder base: cart and walls if due, then one attack."""
        b, t = texte()
        res = nd_ressourcen(t)
        if self.wert("sternlabor") and time.monotonic() >= self.labor_spaeter:
            self.sternlabor()
            b, t = texte()
            res = nd_ressourcen(t)
        if self.wert("bis_kronen"):
            s = nd_sterne(t)
            if s is None:
                time.sleep(2)
                b, t = texte()
                s = nd_sterne(t)
            rt.log(f"Sternbonus: {s[0]}/{s[1]}" if s else f"Sternbonus: Zähler nicht sichtbar – {[x[0] for x in t][:12]}",
                   action="nachtdorf")
            # the counter wraps (8/10 + 3 stars -> "Sternebonus!" window and 1/10); 10/10 is never shown
            bonus = ocr.hat(t, "sternebonus", "sternbonus") or (s and s[0] < self.kronen_vorher)
            self.kronen_vorher = s[0] if s else 0
            if s is None or s[0] >= s[1] or bonus:
                if s is None:
                    rt.beweisbild(b, "nd_kronen")
                rt.log("Nachtdorf: Sternbonus geholt – keine weiteren Angriffe", action="nachtdorf")
                rt.nd_voll = time.monotonic()
                self.spaeter(600)
                return False
        if self.wert("bis_voll") and self._elixier_voll(res) and self._gold_voll(res):
            rt.log(f"Nachtdorf: Lager voll – Gold {res.get('gold') or 0:,} / {self.nd_gold_max:,} und Elixier {res.get('elixier') or 0:,} / {self.nd_max:,}"
                   .replace(",", "."), action="nachtdorf")
            rt.melde("nd_angriff", "Lager voll", status="waiting")
            rt.nd_voll = time.monotonic()
            self.spaeter(600)
            return False
        rt.kennzahl(nd_elixier=res.get("elixier"), nd_gold=res.get("gold"))
        ziel = int(self.wert("ziel_elixier") or 0)
        getan = False

        karre_faellig = self.seit_karre >= int(self.wert("karre_alle")) or (ziel and (res.get("elixier") or 0) >= ziel)
        if karre_faellig and not (self.nd_max and self._elixier_voll(res)):   # full storage: nothing fits in
            getan = self.karre() or getan
            _, t = texte()
            res = nd_ressourcen(t)
        ab = int(self.wert("mauern_ab_elixier") or 0)
        gesammelt = self.seit_karre == 0
        if self.wert("mauern") and time.monotonic() >= self.mauern_spaeter and (res.get("elixier") or 0) >= ab:
            getan = self.mauern(res) or getan
            _, t = texte()
            res = nd_ressourcen(t)
        elif self.wert("mauern") and ab and gesammelt and (res.get("gold") or 0) >= 200_000 \
                and time.monotonic() >= self.gold_spaeter:
            # gold walls are not tied to the elixir threshold: try them after each cart collection;
            # nothing bought (only elixir walls left) -> pause for 6 h
            ok = self.mauern(res, arten=("gold",))
            getan = ok or getan
            if not ok:
                self.gold_spaeter = time.monotonic() + 6 * 3600
            _, t = texte()
            res = nd_ressourcen(t)

        if ziel and (res.get("elixier") or 0) >= ziel:
            rt.log(f"Nachtdorf: Ziel erreicht – {res.get('elixier'):,} Elixier (Ziel {ziel:,})".replace(",", "."),
                   action="nachtdorf")
            if rt.link is not None and not self.ziel_gemeldet:
                rt.link.log("info", "nachtdorf", f"Nachtdorf-Ziel erreicht: {res.get('elixier'):,} Elixier")
            self.ziel_gemeldet = True
            self.spaeter(30)
            return getan
        maxi = int(self.wert("max_angriffe") or 0)
        if not self.wert("angriffe") or (maxi and self.am_stueck >= maxi):
            self.spaeter(20)
            return getan
        rt.melde("nd_angriff", "Greift im Nachtdorf an")
        if self.angriff():
            self.seit_karre += 1
            self.am_stueck += 1
            getan = True
        else:
            self.spaeter(2)
        return getan

    # ------------------------------------------------------------------ attack
    def angriff(self) -> bool:
        b, t = texte()
        if not ocr.hat(t, "jetzt suchen", "jetztsuchen"):
            tippe(*KAMPF, warte=2.0)
            b, t = texte()
        z = ocr.finde(t, "jetzt suchen", "jetztsuchen")
        for _ in range(2):                                     # the tap on "Kampf" can get lost while the village
            if z or not ocr.hat(t, "shop", "kampf"):           # is still shown
                break
            time.sleep(1.5)
            tippe(*KAMPF, warte=2.5)
            b, t = texte()
            z = ocr.finde(t, "jetzt suchen", "jetztsuchen")
        if not z and ocr.hat(t, "verfugbar in", "verfugbarin"):
            # after a restart mid-battle the old battle keeps running: "Angriff verfuegbar in: 1M 54s"
            j = " ".join(_n(x[0]) for x in t)
            m = re.search(r"verfugbarin\S*\s*(?:(\d+)m)?(\d+)s", j)
            sek = min(300, (int(m.group(1) or 0) * 60 + int(m.group(2))) if m else 120) + 5
            rt.log(f"Nachtdorf-Angriff noch gesperrt – wartet {sek} s", action="nachtdorf")
            rt.warte(sek, "nd_angriff", f"Angriff gesperrt ({sek} s)")
            b, t = texte()
            z = ocr.finde(t, "jetzt suchen", "jetztsuchen")
        if not z:
            rt.log(f"Nachtdorf: „Jetzt suchen!“ fehlt – {[x[0] for x in t][:10]}", level="warn", action="nachtdorf")
            rt.beweisbild(b, "nd_kein_suchen")
            self._schliessen(b)
            return False
        tippe(*ocr.mitte(z), warte=4.0)
        phase, letzt_abs, letzt_held, start = 0, 0.0, 0.0, time.monotonic()
        lief = True                                              # new phase only after "Kampf endet"
        while time.monotonic() - start < 420:
            rt.sicherer_punkt()
            b = bild()
            t = ocr.lese(b)
            j = " ".join(_n(x[0]) for x in t)
            if any(w in j.replace(" ", "") for w in ("anderesgerat", "anotherdevice", "verbindungverloren",
                                                     "connectionlost")):
                # a dialog over the battle; ins_dorf handles the pause for "another device"
                rt.log("Nachtdorf: Verbindung weg oder anderes Gerät – Kampf abgebrochen", level="warn",
                       action="nachtdorf")
                return False
            if "endet" in j:
                lief = True
            if "beginnt" in j and (lief or time.monotonic() - letzt_abs > 25):
                phase += 1 if lief else 0                        # otherwise same phase, deploy again
                lief = False
                time.sleep(3.5)                                  # let the camera settle (phase 2: tunnel)
                b = bild()
                self._absetzen(b, phase)
                letzt_abs = time.monotonic()
                continue
            if "endet" in j and phase == 0:                      # preparation never read -> deploy right away
                rt.log("Nachtdorf: Kampf läuft schon – setzt sofort ab", level="warn", action="nachtdorf")
                phase, lief = 1, True
                self._absetzen(b, phase)
                letzt_abs = time.monotonic()
                continue
            if phase == 0 and time.monotonic() - start > 45 and self._p0_bild != start:
                self._p0_bild = start                            # once per battle: what is shown instead?
                rt.log(f"Nachtdorf: nach 45 s noch kein Kampf erkannt – {[x[0] for x in t][:12]}", level="warn",
                       action="nachtdorf")
                rt.beweisbild(b, "nd_kein_beginn")
            if "endet" in j or "beginnt" in j:
                if phase and "endet" in j and time.monotonic() - letzt_abs > 5:
                    if self._nachsetzen(b, phase):               # cards the game did not accept
                        letzt_abs = time.monotonic() - 2.5
                        continue
                if phase and time.monotonic() - letzt_held > 4:  # hero ability as soon as it is ready
                    tippe(*HELD, streu=2, warte=0.2)
                    letzt_held = time.monotonic()
                rt.schlaf(1.5)
                continue
            if ocr.hat(t, "belohnungen", "gesamtschaden") and (ocr.hat(t, "hause") or ocr.hat(t, "zuruck")):
                time.sleep(3.5)                                  # the percentage counts up first
                b2, t2 = texte()
                if ocr.hat(t2, "belohnungen", "gesamtschaden"):
                    b, t = b2, t2
                self._ergebnis(b, t)
                return True
            w = ocr.finde(t, "weiter", "okay")
            if w and not ocr.gesperrt([w]):
                tippe(*ocr.mitte(w), warte=2.0)
                continue
            rt.schlaf(2)
        rt.log("Nachtdorf: Kampf hing über 7 min", level="warn", action="nachtdorf")
        rt.beweisbild(bild(), "nd_haengt")
        return False

    # planned attack: cards 1/6 open the wings, 2/5 and the hero go down the middle, 3/4 (wall breakers) follow
    KEIL = ((0, 0.0), (5, 1.0), ("held", 0.5), (1, 0.32), (4, 0.68), ("pause", 2.2), (2, 0.42), (3, 0.58))

    def _gezielt(self, b, phase: int) -> bool:
        """Attack on the side closest to the Builder Hall, all cards spread along that side. False = no plan."""
        huette = nd_plan.meisterhuette(b)
        pl = nd_plan.plan(b, huette) if phase == 1 else None     # stage 2 shows the zone only after a forbidden tap
        vorher = b
        for _ in range(4):
            if pl:
                break
            karte = next(iter(offene_karten(b)), None)           # show the red zone: living card + forbidden centre
            tippe(*((karte, 670) if karte else HELD), streu=2, warte=0)
            time.sleep(0.35)
            tippe(*(huette or MITTE), streu=3, warte=0)
            for _ in range(3):                                   # the zone fades in and out within about 2 s
                time.sleep(0.3)
                pl = nd_plan.plan(bild(), huette, vorher=vorher if phase >= 2 else None)
                if pl:
                    break
        if not pl:
            rt.log(f"Nachtdorf Phase {phase}: kein Plan möglich – setzt wie bisher ab", level="warn",
                   action="nachtdorf")
            rt.beweisbild(b, f"nd_kein_plan_p{phase}")
            return False
        breit, zweit = str(self.wert("plan")) in ("faecher", "zwei"), {}
        # wedge: about 270 px around the spot nearest the hall; fan: the whole side (baby dragons rage when alone)
        ver = sorted(q[2] for q in (pl["punkte"] if breit else pl["punkte"][:34]))
        lo, hi = ver[0], ver[-1]

        def ort(f: float) -> tuple[int, int]:
            return nd_plan.stelle(pl["punkte"], lo + f * (hi - lo))

        self._punkte = [ort(f) for f in (0.5, 0.2, 0.8, 0.0, 1.0, 0.35, 0.65)]
        self._nach, self._gescrollt, self._geplant = 0, False, True
        rt.log(f"Nachtdorf Phase {phase}: Plan – {nd_plan.NAMEN[pl['seite']]}, Meisterhütte "
               f"{'bei ' + str(pl['huette']) if pl['huette'] else 'nicht erkannt'}, Abstand {pl['weg']}",
               action="nachtdorf")
        if breit:
            offen = offene_karten(b) or (SLOTS[:6] if phase == 1 else [])
            n = max(1, len(offen) - 1)
            folge = [(x, 0.5 if len(offen) == 1 else i / n) for i, x in enumerate(offen)] + [("held", 0.5)]
            pl2 = nd_plan.plan(b, huette, sperre=(pl["seite"],)) \
                if str(self.wert("plan")) == "zwei" and phase == 1 and len(offen) >= 5 else None
            if pl2:                                              # last two cards open the second side
                v2 = sorted(q[2] for q in pl2["punkte"])
                zweit = {x: nd_plan.stelle(pl2["punkte"], v2[0] + f * (v2[-1] - v2[0]))
                         for x, f in zip(offen[-2:], (0.3, 0.7))}
                eins = offen[:-2]
                folge = [(x, i / (len(eins) - 1)) for i, x in enumerate(eins)] + [(x, 0.5) for x in zweit]
                folge += [("held", 0.5)]
                rt.log(f"Nachtdorf: zweite Seite – {nd_plan.NAMEN[pl2['seite']]}", action="nachtdorf")
        elif phase == 1:
            folge = [(SLOTS[k] if isinstance(k, int) else k, f) for k, f in self.KEIL]
        else:                                                    # survivors and reinforcements, fresh hero behind
            offen = offene_karten(b)
            n = max(1, len(offen) - 1)
            folge = [(x, 0.5 if len(offen) == 1 else 0.25 + 0.5 * i / n) for i, x in enumerate(offen)]
            folge += [("pause", 1.5), ("held", 0.5)]
        for k, f in folge:
            if k == "pause":
                time.sleep(f)
                continue
            tippe(*(HELD if k == "held" else (k, 670)), streu=2, warte=0)
            time.sleep(0.35)
            tippe(*(zweit.get(k) or ort(f)), streu=3, warte=0)
            time.sleep(0.35)
        return True

    def _absetzen(self, b, phase: int) -> None:
        self._geplant = False
        if str(self.wert("plan")) in ("gezielt", "faecher", "zwei") and self._gezielt(b, phase):
            return
        if phase >= 2:
            rt.log(f"Nachtdorf Phase {phase}: setzt am Rand ab", action="nachtdorf")
            self._absetzen_p2()
            return
        rot = self._grenze_zeigen(b)
        kand = []
        for w in (45, 135, 225, 315):
            p = _randpunkt(rot, w)
            if p and p[2] >= (220 if phase == 1 else 110):
                kand.append((w, p))
        if not kand:
            rt.log(f"Nachtdorf Phase {phase}: keine rote Grenze gefunden – Ausweichpunkt", level="warn",
                   action="nachtdorf")
            rt.beweisbild(b, f"nd_keine_grenze_p{phase}")
            kand = [(135, (100, 515, 0))]
        w, p = random.choice(kand)
        seiten = sorted(kand, key=lambda k: (k[0] - w) % 360)[:2]   # two sides did better than three
        if str(self.wert("plan")) != "split":
            seiten = [(w, p)]
        rt.log(f"Nachtdorf Phase {phase}: setzt ab auf Seite(n) {[s[0] for s in seiten]}", action="nachtdorf")
        self._punkte, self._nach = [k[1][:2] for k in kand], 0
        self._gescrollt = False
        # fixed pauses: at full speed the game does not accept every card
        tippe(*HELD, streu=2, warte=0)
        time.sleep(0.35)
        tippe(*p[:2], streu=3, warte=0)
        time.sleep(0.45)
        for i, x in enumerate(SLOTS):
            ww, pp = seiten[i % len(seiten)]
            tippe(x, 670, streu=2, warte=0)
            time.sleep(0.35)
            tippe(*pp[:2], streu=5, warte=0)
            time.sleep(0.35)

    def _nachsetzen(self, b, phase: int) -> bool:
        """Cards that are still blue were not deployed. Deploy them at the other edge points, shifted each time."""
        offen = offene_karten(b)
        held = held_offen(b)
        if not offen and not held:
            return False
        self._nach += 1
        if self._nach > 12:
            return False
        if self._nach == 3:                                      # plan refused twice: back to the fixed edge points
            self._geplant = False
        punkte = list(RAND_P2) if phase >= 2 and not getattr(self, "_geplant", False) else \
            (self._punkte or [(100, 515)])
        if self._nach > len(punkte) and phase < 2:               # all points tried -> look for the edge again
            rot = self._grenze_zeigen(b)
            neu = [q[:2] for q in (_randpunkt(rot, w) for w in (45, 135, 225, 315)) if q]
            punkte = neu or punkte
        if phase < 2 and self._nach >= 3 and len(offen) >= 5 and not self._gescrollt:
            # widely built base: the red zone fills the screen. Drag the map down so the free edge shows at the top.
            self._gescrollt = True
            rt.log("Nachtdorf: nichts absetzbar – zieht die Karte nach unten und setzt oben ab", level="warn",
                   action="nachtdorf")
            wische(430, 170, 430, 470, ms=600, warte=0)
            time.sleep(1.0)
            self._punkte = punkte = [(430, 95), (250, 105), (610, 105), (120, 120), (740, 120)]
        if phase < 2:                                            # extra points at the screen edges
            punkte = punkte + [(25, 330), (835, 330), (740, 110), (120, 110), (700, 610), (835, 520), (25, 480)]
        rt.log(f"Nachtdorf Phase {phase}: {len(offen)} Karte(n){' + Held' if held else ''} nicht abgesetzt – "
               f"setzt nach (Versuch {self._nach})", action="nachtdorf")
        if held:
            tippe(*HELD, streu=2, warte=0)
            time.sleep(0.4)
            tippe(*punkte[self._nach % len(punkte)], streu=5, warte=0)
            time.sleep(0.45)
        for i, x in enumerate(offen):
            tippe(x, 670, streu=2, warte=0)
            time.sleep(0.4)
            tippe(*punkte[(i + self._nach) % len(punkte)], streu=5, warte=0)
            time.sleep(0.45)
        return True

    def _absetzen_p2(self) -> None:
        """Phase 2: the base fills almost the whole screen; deploying works only at the edge outside the outer wall.
        Spread all cards over edge points (dead or empty cards only show a hint). If the game answers "im roten
        Gebiet", the zone is now visible and the next round deploys from there."""
        punkte = list(RAND_P2)
        for runde in range(3):
            for i, x in enumerate([HELD[0]] + SLOTS[:8]):
                tippe(x, 670, streu=2, warte=0)
                time.sleep(0.3)
                tippe(*punkte[i % len(punkte)], streu=4, warte=0)
                time.sleep(0.3)
            b = bild()
            t = ocr.lese(b)
            if not ocr.hat(t, "roten gebiet", "rotengebiet", "keine truppen", "keinetruppen"):
                break
            rot = _rot(b)
            kand = [p for p in (_randpunkt(rot, w) for w in (45, 135, 225, 315)) if p]
            punkte = [p[:2] for p in kand] + [RAND_P2[0]] if kand else RAND_P2[runde + 1:] + RAND_P2[:runde + 1]
            rt.log(f"Nachtdorf Phase 2: rotes Gebiet getroffen – Runde {runde + 2} mit {punkte[:4]}", level="debug",
                   action="nachtdorf")

    @staticmethod
    def _grenze_zeigen(b):
        """Make the red deploy zone visible: select a troop and tap the (forbidden) centre, the game then shows the
        zone briefly. In phase 2 the zone is hidden before that, and red buildings would be mistaken for it, so the
        difference to the previous screenshot is used."""
        vorher = _rot(b)
        nachher = vorher
        for karte in (HELD, (SLOTS[0], 670), (SLOTS[1], 670)):  # a dead (grey) card selects nothing -> next one
            tippe(*karte, streu=2, warte=0)
            time.sleep(0.35)
            tippe(*MITTE, streu=3, warte=0)
            nachher = np.zeros_like(vorher)
            for _ in range(3):
                time.sleep(0.25)
                nachher |= _rot(bild())
            neu = nachher & (1 - vorher)
            if int(neu.sum()) > 3000:
                return neu
            if int(vorher.sum()) > 20000:                       # phase 1: zone was already visible
                break
        return nachher

    def _ergebnis(self, b, t) -> None:
        werte = [ocr.zahl(x[0]) for x in t if "%" in x[0] and ocr.zahl(x[0]) is not None]
        sch = max((w for w in werte if w <= 200), default=None)    # the first % text can still be "0 %"
        n = rt.zaehle("nd_angriffe")
        if sch is not None:
            self.schaeden = (self.schaeden + [sch])[-20:]
        schnitt = sum(self.schaeden) // len(self.schaeden) if self.schaeden else None
        rt.kennzahl(nd_angriffe_heute=n, nd_schaden=f"{sch} %" if sch is not None else "?",
                    nd_schnitt=f"{schnitt} %" if schnitt is not None else "?")
        lohn = [x[0].strip() for x in sorted(t, key=lambda z: z[1][1])      # gold and trophies of this attack
                if 440 < x[1][0] < 620 and 415 < x[1][1] < 500 and re.search(r"\d", x[0])]
        rt.log(f"Nachtdorf-Angriff fertig: {sch} % Schaden (Schnitt {schnitt} %, heute {n})"
               + (f" – Lohn {' / '.join(lohn[:2])}" if lohn else ""), action="nachtdorf")
        if sch is None or sch < 20:                                # real 0 % or misread: keep the screenshot
            rt.beweisbild(b, "nd_schwach")
        h = ocr.finde(t, "nach hause", "nachhause", "hause", "zuruck")
        tippe(*(ocr.mitte(h) if h else (430, 596)), warte=5.0)
        b, t = texte()
        p = next((ocr.zahl(x[0]) for x in t if 120 <= x[1][1] <= 160 and x[1][0] < 160 and ocr.zahl(x[0])), None)
        if p and p > 500:
            rt.kennzahl(nd_pokale=p)

    # ------------------------------------------------------------------ elixir cart
    def karre(self) -> bool:
        rt.melde("nd_karre", "Leert die Elixierkarre")
        alle = [(d.name, cv2.imread(str(d))) for d in VORLAGEN_KARRE]
        vorlage = [v for _, v in alle if v is not None]
        nur_k = [v for n, v in alle if v is not None and "blase" not in n]   # without the bubble template
        nur_karre = False
        for weg in WEG_KARRE + [None]:                              # last pass: the view stays
            if weg:                                                   # the cart is at the top right by the water
                tippe(175, 10, streu=1, warte=0)
                time.sleep(0.3)
                wische(*weg, ms=1200, warte=0)
                time.sleep(1.2)
            b = bild()
            # the bubble template can match a collector bubble; after a tiny yield use only the cart templates
            pos = self._karre_finden(b, nur_k if nur_karre else vorlage)
            if pos is None:
                continue
            vorher = nd_ressourcen(texte()[1]).get("elixier") or 0
            tippe(*pos, warte=1.8)
            b, t = texte()
            if not ocr.hat(t, "elixierkarre", "verteidigungsbelohnung"):
                nachher = nd_ressourcen(t).get("elixier") or 0
                if vorher and nachher > vorher:                      # tapping the bubble collects without a window
                    if nachher - vorher < 50_000 and not nur_karre:
                        rt.log(f"Elixierkarre: Blase brachte nur +{nachher - vorher:,} (Sammler) – sucht die Karre"
                               .replace(",", "."), level="debug", action="nachtdorf")
                        nur_karre = True
                        pos2 = self._karre_finden(bild(), nur_k)    # same view: cart next to it?
                        if pos2 is None:
                            continue
                        tippe(*pos2, warte=1.8)
                        b, t = texte()
                        if not ocr.hat(t, "elixierkarre", "verteidigungsbelohnung"):
                            n2 = nd_ressourcen(t).get("elixier") or 0
                            if n2 > nachher + 50_000:
                                self.seit_karre = 0
                                n = rt.zaehle("nd_karre")
                                rt.log(f"Elixierkarre geleert (+{n2 - nachher:,} Elixier, heute {n}×)"
                                       .replace(",", "."), action="nachtdorf")
                                return True
                            self._schliessen(b)
                            continue
                        return self._karre_fenster(t, vorher)
                    self.seit_karre = 0
                    n = rt.zaehle("nd_karre")
                    rt.log(f"Elixierkarre geleert (+{nachher - vorher:,} Elixier, heute {n}×)"
                           .replace(",", "."), action="nachtdorf")
                    return True
                rt.log(f"Elixierkarre: Fenster nicht erkannt – {[x[0] for x in t][:8]}", level="debug",
                       action="nachtdorf")
                self._schliessen(b)
                continue
            return self._karre_fenster(t, vorher)
        rt.log("Elixierkarre nicht gefunden", level="warn", action="nachtdorf")
        rt.beweisbild(bild(), "nd_karre_fehlt")
        self.seit_karre = max(0, int(self.wert("karre_alle")) - 2)  # try again in two attacks
        return False

    def _karre_fenster(self, t, vorher_lager: int = 0) -> bool:
        """The cart window is open: tap "Sammeln" and close it. The amount comes from the storage before/after."""
        menge = next((ocr.bruch(x[0].replace("-", "/")) for x in t if "/" in x[0] and x[1][1] > 500), None)
        s = ocr.finde(t, "sammeln", "sammein", "samme")
        if s:
            vorher = vorher_lager or nd_ressourcen(t).get("elixier") or 0
            tippe(*ocr.mitte(s), warte=2.0)
            self.seit_karre = 0
            n = rt.zaehle("nd_karre")
            b2, _ = texte()
            self._schliessen(b2)
            time.sleep(0.8)
            nachher = nd_ressourcen(texte()[1]).get("elixier") or 0
            plus = f"+{nachher - vorher:,}".replace(",", ".") if vorher and nachher else "?"
            rt.log(f"Elixierkarre geleert ({plus} Elixier, heute {n}×)", action="nachtdorf")
            return True
        rt.log(f"Elixierkarre: nichts zum Sammeln ({menge})", action="nachtdorf")
        self.seit_karre = 0
        b, _ = texte()
        self._schliessen(b)
        return True

    @staticmethod
    def _karre_finden(b, vorlage: list) -> tuple[int, int] | None:
        for vv in vorlage or []:
            best = (0.0, None)
            for s in (0.8, 0.9, 1.0, 1.1, 1.2):
                v = cv2.resize(vv, None, fx=s, fy=s)
                r = cv2.matchTemplate(b[60:620], v, cv2.TM_CCOEFF_NORMED)
                _, m, _, ort = cv2.minMaxLoc(r)
                if m > best[0]:
                    best = (m, (ort[0] + v.shape[1] // 2, ort[1] + 60 + v.shape[0] // 2))
            if best[0] >= 0.7:
                return best[1]
        return None

    def _schliessen(self, b=None) -> None:
        b = bild() if b is None else b
        x = rotes_x(b, (430, 90, 860, 260))
        if x:
            tippe(*x, warte=1.0)
        else:
            zurueck(1.0)

    # ------------------------------------------------------------------ walls
    def mauern(self, res: dict, arten=("elixier", "gold")) -> bool:
        """Walls as in the home village: build menu -> row "Mauer xN" selects a wall, payment happens in the bar
        (gold | elixir | blue ring - never the ring). Elixier rows first, then rows that only take gold."""
        from modules.upgrade import Upgrade
        rt.melde("nd_mauern", "Verbessert Mauern im Nachtdorf")
        modul = self
        fest = {"intervall_min": 20, "mauern_bis_level": 0, "auslassen": "", "mauern_block": 1}

        class _NDMauer(Upgrade):
            id = "nachtdorf"

            def wert(self, key, default=None):
                if key in fest:
                    return fest[key]
                if key == "mauern_ab":
                    return int(modul.wert("mauern_rest") or 0)
                return modul.wert(key, default)

            def _dorf_neu(self) -> dict:
                b, t = texte()
                r = nd_ressourcen(t)
                for n, (y1, y2) in (("gold", (16, 42)), ("elixier", (53, 80))):   # second read, enlarged
                    if n not in r:
                        aus = cv2.resize(b[y1:y2, 690:822], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                        zs = re.sub("[^0-9]", "", "".join(x[0] for x in ocr.lese(aus, min_conf=0.3)))
                        if 1 <= len(zs) <= 8:
                            r[n] = int(zs)
                return r

        u = _NDMauer()
        gesamt = 0
        zweit = nd_ressourcen(texte()[1])                            # second read guards against OCR outliers
        res = {k: min(v, zweit[k]) for k, v in res.items() if v and zweit.get(k)}
        for art in arten:
            fest["mauern_ressource"] = art
            u._mauer_res = art
            for _ in range(6):
                if (res.get(art) or 0) < 100_000:
                    break
                n = u._mauern_im_dorf(res, 10)
                _, t = texte()
                res = nd_ressourcen(t)
                if n <= 0:
                    break
                gesamt += n
        if gesamt:
            n = rt.zaehle("nd_mauern", gesamt)
            rt.kennzahl(nd_mauern_heute=n)
        else:
            self.mauern_spaeter = time.monotonic() + 3 * 60
        return bool(gesamt)
