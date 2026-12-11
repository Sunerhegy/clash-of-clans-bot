"""Upgrade: put free builders on affordable building upgrades, start research, spend surplus on walls.

Flow:
 1. "Bauen" (hammer bottom right) -> panel "Gebäude und Helden" on the right: name on top, cost below on the right
 2. Read the rows; red costs = not affordable, rows without a cost ("Neu" / free = new building) are skipped
 3. Tap a row -> dialog "… auf Level N verbessern?" with TWO confirm buttons:
    blue "Hammer des Bauens" (magic item – never) and green with the cost (gold/elixir/dark elixir)
 4. Only the green cost button: cost not red, symbol not a gem, no purchase lock word on the screen.
Hard-coded: never gems, never "finish now", never magic items (hammer, book), never the shop.
Town hall: never, unless the dashboard switch "Rathaus erlauben" is on; then only when nothing else is left.
"""
from __future__ import annotations

import re
import time

import cv2
import numpy as np

from core import ocr
from core.bild import bild, gruen_anteil, rot_anteil
from core.dorf import K, bauarbeiter, ressourcen, texte, zustand
from core.geraet import tippe, wische, zurueck
from core.laufzeit import rt
from modules import Modul

MENUE = (505, 80, 860, 655)        # panel "Gebäude und Helden" on the right (rows)
MENUE_X = (838, 24)                # red X of the panel
LABOR_REITER = (635, 700)          # 2nd tab at the bottom of the panel: "Armeeverbesserungen" (laboratory)
LABOR_ZIFFERN = (600, 680, 675, 720)   # "1/1" = laboratory free, "0/1" = researching
WISCH = (680, 560, 680, 220)       # scroll down in the panel
DIALOG_X = (700, 90, 860, 180)     # area of the red X in the confirm dialog
_NUR_ZAHL = re.compile(r"^[\d\s.,']+$")
UEBERSPRINGEN = ("neu", "new", "ausrustung", "equipment")      # normalised (no umlaut dots)
RESSOURCE_KEY = {"gold": "gold", "elixier": "elixier", "dunkel": "dunkles_elixier"}

# Building groups for the upgrade priority (German names, normalised). Checked in this order;
# anything not matched counts as defense (cannons, towers, traps …).
GRUPPEN = (
    ("helden", ("konig", "wachter", "champion", "prinz", "heldenhalle")),
    ("lager", ("goldlager", "elixierlager", "elixiertank")),
    ("ressourcen", ("goldmine", "sammler", "bohrer")),
    ("armee", ("kaserne", "armeelager", "labor", "zauberfabrik", "werkstatt", "clanburg", "haustier", "schmiede")),
)

# Walls: they are NOT listed in the build menu once few are left. Tap a wall in the village -> bar at the bottom
# "Mauer (Level N)": Info | Reihe wählen | Mehr verbessern | Gold | Elixier | blue ring (magic – never).
# "Mehr verbessern" -> "Mauer (Level N) xK": -1 | +10 | +1 | Gold | Elixier (price x K).
# Gold/Elixir -> dialog "…selected walls for X elixir?" (Okay) or for one wall "Upgrade wall to level N+1?"
# (Confirm). Walls need no builder.
LEISTE = (150, 525, 720, 650)
KNOPF_Y = 605                      # buttons of the bar; x depends on the wall (single wall without "Reihe wählen"
                                   # -> everything one slot to the left) -> found by their labels
_SPERR_FLAECHEN = ((0, 0, 240, 115), (0, 100, 100, 430), (640, 0, 860, 205), (760, 320, 860, 420))


def _ohne_shop(t) -> list:
    """Texts without the shop button on the right (alternates "Shop"/"Angebot" – false alarm in the wall dialog)."""
    return [x for x in t if not (760 <= ocr.mitte(x)[0] <= 860 and 320 <= ocr.mitte(x)[1] <= 420)]


# The village is larger than the screen, so the camera is moved: (swipe there, swipe back), None = start view.
ANSICHTEN = [None,
             ((430, 200, 430, 500), (430, 500, 430, 200)),       # look up
             ((430, 500, 430, 200), (430, 200, 430, 500)),       # look down
             ((230, 360, 630, 360), (630, 360, 230, 360)),       # look left
             ((630, 360, 230, 360), (230, 360, 630, 360))]       # look right


# OCR confusions in the wall title ("Level g) xS" = 9 x5)
_ZIFFER = str.maketrans({"i": "1", "l": "1", "|": "1", "!": "1", ")": "1", "]": "1", "o": "0", "s": "5", "g": "9", "q": "9"})


def _titel_lesen(n: str) -> tuple[int, int | None] | None:
    """"mauer(level16)x1" in all OCR variants (levei6, leve!i6, leveli16, llevel, 16)ix1, x), xl …).
    Level = last two digits after "eve" (home village walls are two-digit), count = digits right after "x"."""
    i = n.find("mauer")
    if i < 0 or "mauerbrecher" in n:
        return None
    j = n.find("eve", i)
    if j < 0 or j - i > 9:
        return None
    m = re.match(r"([^)x]{1,6})\)?(.*)", n[j + 3:])
    if not m:
        return None
    ziffern = re.sub(r"\D", "", m.group(1).translate(_ZIFFER))
    if not ziffern:
        return None
    roh = m.group(1)                                         # only the "l" of "level" (title split in two)
    if roh[:1] in "li|!" and not re.sub(r"\D", "", roh[1:].translate(_ZIFFER)):
        return None                                          # would read as level 11
    if len(ziffern) == 1:                                    # builder base walls are one-digit: stored as 1x
        ziffern = "1" + ziffern                              # (15 = level 5)
    k = re.match(r"\W*\w?\W*x\W*([0-9il|!)\]sgq]{1,3})", m.group(2))
    roh_anz = k.group(1) if k else ""
    if len(roh_anz) > 1 and re.search(r"\d", roh_anz):       # "x4)" would read as 41
        roh_anz = roh_anz.rstrip(")]")
    anz = re.sub(r"\D", "", roh_anz.translate(_ZIFFER))
    return int(ziffern[-2:]), int(anz) if anz else None


def _raster() -> list[tuple[int, int]]:
    """Tap points over the village (not on buttons or bars; bottom kept free for "unplaced buildings")."""
    pkt = [(722, 262), (560, 520), (300, 170), (640, 440)]
    for y in range(150, 516, 36):
        for x in range(110 + (y // 36 % 2) * 20, 760, 44):
            if not any(a <= x <= c and b <= y <= d for a, b, c, d in _SPERR_FLAECHEN):
                pkt.append((x, y))
    return pkt


def _ist_rathaus(name: str) -> bool:
    """Town hall (home village) or builder hall (builder base)."""
    n = ocr.norm(name)
    return any(w in n for w in ("rathaus", "town hall", "bauarbeiterhalle", "builder hall"))


def gruppe(name: str) -> str:
    """Building group of a menu row: helden | lager | ressourcen | armee | verteidigung."""
    n = ocr.norm(name).replace(" ", "").replace("-", "")
    for g, woerter in GRUPPEN:
        if any(w in n for w in woerter):
            return g
    return "verteidigung"


def _zeilen(t) -> list[dict]:
    """Rows of the build panel: name (top left) + cost (right aligned below).
    -> {name, kosten, kosten_box, y, name_box}. Rows without a numeric cost (free/new) are dropped."""
    x1, y1, x2, y2 = MENUE
    im = [x for x in t if x1 <= x[1][0] <= x2 and y1 <= x[1][1] <= y2]
    kosten = [x for x in im if _NUR_ZAHL.match(x[0].strip()) and (ocr.zahl(x[0]) or 0) >= 10 and x[1][2] >= 790]
    namen = [x for x in im if 545 <= x[1][0] <= 740 and not _NUR_ZAHL.match(x[0].strip())
             and len(re.sub(r"[^a-zA-Z]", "", x[0])) >= 3 and "verbesserung" not in ocr.norm(x[0])]
    out = []
    for n in namen:
        passend = [k for k in kosten if 8 <= k[1][1] - n[1][1] <= 40]
        if not passend:
            continue
        k = min(passend, key=lambda k: k[1][1])
        out.append({"name": n[0], "kosten": ocr.zahl(k[0]), "kosten_box": k[1], "y": (n[1][1] + k[1][3]) // 2,
                    "name_box": n[1]})
    return out


def _ressource(b, box) -> str:
    """Symbol right of the cost (in the menu row, beige background): gold / elixier / dunkel / edelstein / ?.
    Gold = yellow, elixir = pink, dark elixir = black drop, gem = green.
    On the green confirm button they cannot be told apart – there only the cost number is compared."""
    x1, y1, x2, y2 = box
    t = b[max(0, y1 - 3):y2 + 3, x2 + 1:x2 + 30]
    if t.size == 0:
        return "?"
    h, s, v = [c.astype(int) for c in cv2.split(cv2.cvtColor(t, cv2.COLOR_BGR2HSV))]
    gruen = int(((h >= 35) & (h <= 85) & (s > 120) & (v > 120)).sum())
    gold = int(((h >= 15) & (h <= 32) & (s > 120) & (v > 150)).sum())
    eli = int(((h >= 135) & (h <= 172) & (s > 80) & (v > 80)).sum())
    dunkel = int((v < 55).sum())
    if gruen >= 30:
        return "edelstein"                                  # never
    if gold >= 60:
        return "gold"
    if eli >= 60:
        return "elixier"
    if dunkel >= 45:
        return "dunkel"
    return "?"


def _rotes_x(b, box) -> tuple[int, int] | None:
    """Centre of the red close button inside box, or None."""
    x1, y1, x2, y2 = box
    t = b[y1:y2, x1:x2]
    hsv = cv2.cvtColor(t, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 140) & (hsv[..., 2] > 140)
    if m.sum() < 150:
        return None
    ys, xs = np.nonzero(m)
    return int(xs.mean()) + x1, int(ys.mean()) + y1


class Upgrade(Modul):
    id = "upgrade"
    label = "Upgraden"
    icon = "custom"
    description = ("Beschäftigt freie Bauarbeiter mit bezahlbaren Upgrades aus dem Bauen-Menü, startet Forschung im "
                   "Labor und steckt Überschuss auf Wunsch in Mauern. Edelsteine, magische Gegenstände und der Shop "
                   "sind fest im Code gesperrt.")
    settings = [
        {"key": "an", "type": "toggle", "label": "Upgraden", "default": True},
        {"key": "gebaeude", "type": "toggle", "label": "Gebäude und Helden upgraden", "default": True,
         "help": "Freie Bauarbeiter starten das nächste bezahlbare Upgrade."},
        {"key": "vorrang", "type": "dropdown", "label": "Vorrang", "default": "liste",
         "options": [{"value": "liste", "label": "Reihenfolge im Bauen-Menü"},
                     {"value": "lager", "label": "Lager zuerst"},
                     {"value": "verteidigung", "label": "Verteidigung zuerst"},
                     {"value": "ressourcen", "label": "Minen und Sammler zuerst"},
                     {"value": "armee", "label": "Kaserne, Armeelager und Labor zuerst"},
                     {"value": "helden", "label": "Helden zuerst"}],
         "help": "Ist in dieser Gruppe nichts bezahlbar, nimmt der Bot das nächste andere Upgrade."},
        {"key": "reserve_gold", "type": "number", "label": "Reserve Gold", "default": 0, "min": 0,
         "max": 50000000, "help": "So viel Gold lässt der Bot bei Gebäude-Upgrades und Forschung liegen."},
        {"key": "reserve_elixier", "type": "number", "label": "Reserve Elixier", "default": 0, "min": 0,
         "max": 50000000},
        {"key": "reserve_dunkel", "type": "number", "label": "Reserve Dunkles Elixier", "default": 0, "min": 0,
         "max": 500000},
        {"key": "bauarbeiter_reserve", "type": "number", "label": "Bauarbeiter frei lassen", "default": 0,
         "min": 0, "max": 5},
        {"key": "auslassen", "type": "text", "label": "Nie upgraden", "default": "",
         "help": "Namen mit Komma getrennt, ein Teil des Namens genügt, z. B. „Adlerartillerie, Sprungfalle“."},
        {"key": "rathaus_erlauben", "type": "toggle", "label": "Rathaus erlauben", "default": False,
         "help": "Warnung: Ein höheres Rathaus macht Gegner und Kosten teurer und lässt sich nicht zurücknehmen. "
                 "An: das Rathaus nur, wenn sonst nichts mehr bezahlbar ist. Aus: nie."},
        {"key": "labor", "type": "toggle", "label": "Labor: Forschung starten", "default": True,
         "help": "Reiter „Armeeverbesserungen“ im Bauen-Menü: erste bezahlbare Forschung."},
        {"key": "mauern", "type": "toggle", "label": "Mauern upgraden", "default": False},
        {"key": "mauern_ressource", "type": "dropdown", "label": "Mauern bezahlen mit", "default": "beides",
         "options": [{"value": "beides", "label": "was gerade mehr da ist"}, {"value": "gold", "label": "nur Gold"},
                     {"value": "elixier", "label": "nur Elixier"}],
         "visible_if": {"field": "upgrade.mauern", "truthy": True}},
        {"key": "mauern_ab", "type": "number", "label": "Mindestvorrat für Mauern", "default": 2000000, "min": 0,
         "max": 50000000, "unit": "Gold/Elixier", "visible_if": {"field": "upgrade.mauern", "truthy": True},
         "help": "Mauern nur, wenn danach noch so viel Gold bzw. Elixier übrig ist."},
        {"key": "mauern_block", "type": "number", "label": "Mauern erst ab", "default": 1, "min": 1, "max": 10,
         "unit": "Stück", "visible_if": {"field": "upgrade.mauern", "truthy": True},
         "help": "Erst wenn es für so viele Mauern reicht, spart Wege ins Menü."},
        {"key": "mauern_max", "type": "number", "label": "Höchstens Mauern pro Runde", "default": 5, "min": 1,
         "max": 50, "visible_if": {"field": "upgrade.mauern", "truthy": True}},
        {"key": "mauern_bis_level", "type": "number", "label": "Mauern bis Level", "default": 0, "min": 0,
         "max": 30, "visible_if": {"field": "upgrade.mauern", "truthy": True},
         "help": "Nur Mauern unter diesem Level (0 = jede gefundene Mauer)."},
        {"key": "intervall_min", "type": "number", "label": "Wieder prüfen nach", "default": 15, "min": 1,
         "max": 240, "unit": "min", "help": "Wenn nichts bezahlbar oder kein Bauarbeiter frei ist."},
    ]
    kennzahlen = [
        {"key": "upgrades_heute", "label": "Upgrades heute"},
        {"key": "mauern_heute", "label": "Mauern heute"},
        {"key": "labor_heute", "label": "Forschungen heute"},
        {"key": "bauarbeiter", "label": "Bauarbeiter frei"},
    ]
    knoten = [
        {"id": "upgrade_gebaeude", "label": "Gebäude upgraden", "kind": "mode",
         "description": "Bauen-Menü: bezahlbares Upgrade nach Vorrang starten"},
        {"id": "upgrade_labor", "label": "Labor", "kind": "mode",
         "description": "Reiter Armeeverbesserungen: erste bezahlbare Forschung starten"},
        {"id": "upgrade_mauern", "label": "Mauern upgraden", "kind": "mode",
         "description": "Überschuss über dem Mindestvorrat in Mauern stecken"},
    ]
    zaehler = ["upgrades", "mauern", "labor"]

    def faellig(self, dorf: dict) -> bool:
        if not super().faellig(dorf):
            return False
        frei = dorf.get("bauarbeiter_frei")
        if self.wert("mauern") and not self.wert("gebaeude") and not self.wert("labor"):
            # walls only: run only when a wall is affordable, otherwise go on attacking
            return self._mauer_lohnt(dorf)
        return frei is None or frei > 0 or bool(self.wert("labor")) or bool(self.wert("mauern"))

    # ------------------------------------------------------------------ main part
    def laufen(self, dorf: dict) -> bool:
        from modules.nachtdorf import im_nachtdorf
        if im_nachtdorf(bild()):                                # never home village upgrades in the builder base menu
            rt.log("UPGRADE: Bildschirm ist das Nachtdorf – kein Upgrade", level="warn", action="upgrade")
            self.spaeter(1)
            return False
        getan = False
        self._gescheitert = set()                               # names whose dialog failed this time (a busy
        if self.wert("gebaeude"):                               # building must not block all others)
            rt.melde("upgrade_gebaeude", "Upgrades: Bauen-Menü prüfen")
            for _ in range(8):                                  # builders + a few failed attempts
                frei = dorf.get("bauarbeiter_frei")
                if frei is not None and frei <= int(self.wert("bauarbeiter_reserve")):
                    rt.melde("upgrade_gebaeude", "Wartet auf Bauarbeiter", status="waiting")
                    break
                anzahl = len(self._gescheitert)
                if not self._ein_upgrade(mauer=False, dorf=dorf):
                    if len(self._gescheitert) > anzahl:         # try the next building
                        dorf = self._dorf_neu()
                        continue
                    break
                getan = True
                dorf = self._dorf_neu()
        if self.wert("labor"):
            rt.melde("upgrade_labor", "Labor: Forschung prüfen")
            if self._ein_upgrade(mauer=False, dorf=dorf, labor=True):
                getan = True
                dorf = self._dorf_neu()
        if self.wert("mauern"):
            rt.melde("upgrade_mauern", "Mauern: Überschuss prüfen")
            rest = int(self.wert("mauern_max"))
            for i in range(4):                                  # gold and elixir one after the other
                if rest <= 0 or not self._mauer_lohnt(dorf, erste=(i == 0)):
                    break
                n = self._mauern_im_dorf(dorf, rest)
                if not n:
                    break
                rest -= n
                getan = True
                dorf = self._dorf_neu()
        nur_mauern = self.wert("mauern") and not self.wert("gebaeude") and not self.wert("labor")
        self.spaeter(1 if getan else (0.5 if nur_mauern else float(self.wert("intervall_min"))))
        return getan

    def _dorf_neu(self) -> dict:
        from core.dorf import dorf_melden
        _, t = texte()
        return dorf_melden(t)

    def _mauer_lohnt(self, dorf: dict, erste: bool = True) -> bool:
        """Enough gold/elixir above the minimum for the wall block? Before the first price read only the minimum
        counts; the wall routine then reads the price and checks again."""
        grenze = int(self.wert("mauern_ab"))
        res = str(self.wert("mauern_ressource"))
        g, e = dorf.get("gold") or 0, dorf.get("elixier") or 0
        preis = getattr(self, "_mauer_preis", 0)                # last read wall price
        if preis:
            block = max(1, int(self.wert("mauern_block") or 1))
            if getattr(self, "_mauer_res", None):               # builder base: one wall is enough
                block = 1
            grenze += preis * (block if erste else max(1, block // 2))
        if res == "gold":
            return g >= grenze
        if res == "elixier":
            return e >= grenze
        return max(g, e) >= grenze

    def _auslassen(self, name: str) -> bool:
        n = ocr.norm(name)
        if any(re.search(rf"\b{w}\b", n) for w in UEBERSPRINGEN):
            return True
        eigene = [ocr.norm(x.strip()) for x in str(self.wert("auslassen") or "").split(",") if x.strip()]
        return any(w in n for w in eigene)

    def _reserve_ok(self, z: dict, dorf: dict) -> bool:
        """Cost of the row leaves the reserve of its resource untouched (unknown amount = ok)."""
        key = RESSOURCE_KEY.get(z.get("ressource") or "")
        if not key:
            return True
        reserve = int(self.wert({"gold": "reserve_gold", "elixier": "reserve_elixier",
                                 "dunkles_elixier": "reserve_dunkel"}[key]) or 0)
        da = (dorf or {}).get(key)
        return not reserve or da is None or da - (z.get("kosten") or 0) >= reserve

    # ------------------------------------------------------------------ walls in the village
    def _leiste(self):
        """(image, texts of the bottom bar, (level, count|None) or None when no wall is selected)."""
        b, t = texte(box=LEISTE)
        kopf = sorted((x for x in t if 528 <= ocr.mitte(x)[1] <= 568), key=lambda x: x[1][0])
        zeilen = [x[0] for x in t] + ["".join(x[0] for x in kopf)]   # the title sometimes comes in pieces
        for z in zeilen:
            n = ocr.norm(z).replace(" ", "")
            if "mauerbrecher" in n:
                continue
            titel = _titel_lesen(n)
            if titel:
                return b, t, titel
        if getattr(self, "_mauer_res", None) and self._knopf_x(t, "reihe"):
            # Builder base wall surely selected ("Reihe wählen" exists only for walls), but the title is covered by the
            # name of a neighbouring building. The level then follows from the unit price (fixed in the builder base).
            lv = {120_000: 14, 192_000: 15, 320_000: 16, 480_000: 17, 640_000: 18, 800_000: 19}.get(self._preis(t) or 0)
            if lv:
                rt.log(f"MAUER: Titel verdeckt – Level {lv} aus dem Preis", level="debug", action="upgrade")
                return b, t, (lv, None)
        return b, t, None

    @staticmethod
    def _knopf_x(t, *woerter) -> list[int]:
        """x centres of the button labels in the bar (below the buttons), left to right."""
        return sorted(ocr.mitte(x)[0] for x in t if 608 <= ocr.mitte(x)[1] <= 650
                      and any(w in ocr.norm(x[0]).replace(" ", "") for w in woerter))

    @staticmethod
    def _preis(t, kx: int | None = None) -> int | None:
        """Cost above the button at x=kx (None: highest cost in the bar). OCR often reads the gold symbol as S/L."""
        out = []
        for x in t:
            cx, cy = ocr.mitte(x)
            if (kx is None or abs(cx - kx) <= 45) and 560 <= cy <= 595:
                z = re.sub(r"\D", "", re.sub(r"(?<=\d)\s*[SsLl]$", "", x[0].strip()).replace("O", "0").replace("o", "0").replace("S", "5").replace("s", "5"))
                if len(z) > 1 and z[-1] != "0" and set(z[:-1]) == {"0"}:   # OCR: "0000005" = 5000000
                    z = z[-1] + z[:-1]
                roh = x[0].replace("O", "0").replace("o", "0").replace(" ", "")
                if re.fullmatch(r"0{3,}\d{0,3}[E3]?", roh) and roh[-1] != "0":   # "00002E" = 320000 (reversed)
                    z = re.sub(r"\D", "", roh.replace("E", "3")[::-1])
                if 6 <= len(z) <= 9 and z[0] != "0":
                    out.append(int(z))
        return max(out) if out else None

    def _mauer_suchen(self, bis: int) -> tuple[int, int] | None:
        """Find a wall below level <bis> and leave it selected (the camera stays there until paid).
        First through the build menu, in the home village then by tapping through all camera views.
        Returns (level, price) or None."""
        self._zurueck_wisch = None
        erg = self._mauer_ueber_menue()                          # build menu -> row "Mauer xN"
        if erg:
            if bis and erg[0] > bis + 3:                          # implausible level = reading error
                rt.log(f"MAUER: Level {erg[0]} unplausibel – Lesefehler, nochmal", level="warn", action="upgrade")
                self._kamera_zurueck()
                return None
            if bis and erg[0] >= bis:
                rt.log(f"MAUER: niedrigste Mauer laut Bauen-Menü ist Level {erg[0]} – Ziel erreicht "
                       f"(prüft in 30 min nochmal)", action="upgrade")
                self._mauern_fertig = (bis, time.monotonic())
                return None
            return erg
        if getattr(self, "_mauer_res", None):                   # builder base: never tap through the village
            return None
        gesehen = []
        start = getattr(self, "_ansicht", 0) % len(ANSICHTEN)
        for i in range(len(ANSICHTEN)):
            a = (start + i) % len(ANSICHTEN)
            if ANSICHTEN[a]:
                tippe(*K["weg"], warte=0.4)
                wische(*ANSICHTEN[a][0], ms=600, warte=1.0)
            erg = self._raster_suchen(bis, gesehen)
            if erg:
                self._ansicht = a
                self._zurueck_wisch = ANSICHTEN[a][1] if ANSICHTEN[a] else None
                return erg
            if ANSICHTEN[a]:
                tippe(*K["weg"], warte=0.4)
                wische(*ANSICHTEN[a][1], ms=600, warte=1.0)
        self._ansicht = 0
        if gesehen:
            rt.log(f"MAUER: in allen {len(ANSICHTEN)} Ansichten keine Mauer unter Level {bis} ({len(gesehen)} Treffer, "
                   f"Level {min(gesehen)}–{max(gesehen)}) – Ziel erreicht, prüft in 30 min nochmal",
                   action="upgrade")
            self._mauern_fertig = (bis, time.monotonic())
        else:
            rt.log("MAUER: beim Abtippen keine Mauer getroffen", level="warn", action="upgrade")
        return None

    def _mauer_ueber_menue(self) -> tuple[int, int] | None:
        """First only rows with the wanted resource; in the builder base with elixir and no hit a second pass that
        also takes gold rows (low levels show only the gold price in the menu, the bar still offers elixir)."""
        self._elix_ueber_gold = False
        r = self._mauer_ueber_menue_lauf()
        if r is None and getattr(self, "_mauer_res", None) == "elixier":
            self._elix_ueber_gold = True
            try:
                r = self._mauer_ueber_menue_lauf()
            finally:
                self._elix_ueber_gold = False
        return r

    def _mauer_ueber_menue_lauf(self) -> tuple[int, int] | None:
        """Build menu -> tap the row "Mauer xN" (far down, scroll slowly): the camera jumps to a wall of the lowest
        level and selects it. Close the menu -> normal wall bar. (level, price) or None."""
        b, t = self._menue_oeffnen()
        if b is None:
            return None
        versuch = 0
        for _ in range(20):
            zeile = self._mauer_zeile(b, t)
            if zeile:
                time.sleep(0.8)                                  # fixed pauses: the list may still be moving
                b, t = texte()                                   # -> read the row again
                zeile = self._mauer_zeile(b, t) or (None if getattr(self, "_mauer_res", None) else zeile)
                if zeile is None:
                    continue
                tippe(*ocr.mitte(zeile), warte=1.8)
                time.sleep(1.0)
                for _ in range(4):                               # close the menu, the wall stays selected
                    # A tap on X during the camera move can get lost -> check up to 4 times
                    if not self._menue_offen(*texte()):
                        break
                    tippe(*MENUE_X, warte=1.2)
                    time.sleep(0.6)
                b_l, t, titel = self._leiste()
                for _ in range(2):                               # bar is there ("Reihe wählen") but the title is
                    if titel or not self._knopf_x(t, "reihe"):   # still covered by a building name -> read again
                        break
                    time.sleep(1.0)
                    b_l, t, titel = self._leiste()
                preis = self._preis(t)
                if titel and preis and preis >= 100_000:
                    self._mauer_preis = preis
                    return titel[0], preis
                rt.log(f"MAUER: nach Bauen-Menü keine Mauer-Leiste (Preis {preis}, res {getattr(self, '_mauer_res', None)}) – "
                       f"{[(x[0], *map(int, ocr.mitte(x))) for x in t][:10]}", level="warn", action="upgrade")
                rt.beweisbild(b_l, "mauer_keine_leiste")
                versuch += 1                                     # the list was still moving: neighbour row hit
                self._menue_zu()
                if versuch > 1:
                    return None
                tippe(*K["weg"], warte=0.6)
                b, t = self._menue_oeffnen()
                if b is None:
                    return None
                continue
            vorige = [x[0] for x in t]
            wische(680, 500, 680, 380, ms=700, warte=1.0)        # small steps: large swipes jumped past the row
            time.sleep(0.5)
            b, t = texte()
            if [x[0] for x in t] == vorige:                      # end of the list
                break
        if getattr(self, "_mauer_res", None):
            rt.log(f"MAUER: keine bezahlbare {self._mauer_res}-Mauer im Bauen-Menü", level="debug", action="upgrade")
        else:
            rt.log("MAUER: keine „Mauer“-Zeile im Bauen-Menü – sucht im Dorf", level="warn", action="upgrade")
        self._menue_zu()
        return None

    def _mauer_zeile(self, b, t):
        """Row "Mauer xN" of the build panel. With self._mauer_res (builder base) only rows whose cost shows this
        resource and is not red – there is one row per level, and low levels cost only gold."""
        res = getattr(self, "_mauer_res", None)
        if not res:
            return next((x for x in t if x[1][0] > 540 and re.search(r"\bmauer", ocr.norm(x[0]))
                         and "brecher" not in ocr.norm(x[0])), None)
        kand, andere = [], []
        for z in _zeilen(t):
            n = ocr.norm(z["name"])
            if not re.search(r"\bmauer", n) or "brecher" in n or z["y"] > 600:
                continue
            x1, y1, x2, y2 = z["kosten_box"]
            if rot_anteil(b, x1, y1, x2, y2) > 0.12:
                continue
            (kand if _ressource(b, z["kosten_box"]) == res else andere).append(z)
        if not kand and res == "elixier" and andere and getattr(self, "_elix_ueber_gold", False):
            # Some levels show only the gold price in the menu but offer gold AND elixir in the bar.
            # Take the gold row; the bar checks the buttons and pays with elixir (or aborts).
            kand = andere
            rt.log("MAUER: keine Elixier-Zeile – nimmt die Gold-Zeile, bezahlt in der Leiste mit Elixier",
                   level="debug", action="upgrade")
        if not kand:
            return None
        if res == "gold":                                        # cheapest gold row (low levels = gold only)
            kand.sort(key=lambda z: z.get("kosten") or 10 ** 9)
        return (kand[0]["name"], kand[0]["name_box"])

    def _kamera_zurueck(self) -> None:
        tippe(*K["weg"], warte=0.4)
        if getattr(self, "_zurueck_wisch", None):
            wische(*self._zurueck_wisch, ms=600, warte=1.0)
            self._zurueck_wisch = None

    def _raster_suchen(self, bis: int, gesehen: list) -> tuple[int, int] | None:
        punkte = _raster()
        start = getattr(self, "_raster_i", 0) % len(punkte)
        for i in range(len(punkte)):
            j = (start + i) % len(punkte)
            tippe(*punkte[j], streu=2, warte=0.9)
            b, t, titel = self._leiste()
            if not titel:
                if i % 15 == 14 and zustand()[0] != "dorf":      # a window opened (chest, cart …)
                    from core.dorf import ins_dorf
                    ins_dorf(3)
                continue
            gesehen.append(titel[0])
            if bis and titel[0] >= bis:
                continue
            preis = self._preis(t)
            if not preis or preis < 100_000:
                rt.log(f"MAUER: Preis nicht lesbar – {[x[0] for x in t][:10]}", level="warn", action="upgrade")
                continue
            self._raster_i = j
            self._mauer_preis = preis
            return titel[0], preis
        self._raster_i = 0
        return None

    @staticmethod
    def _nd_einzel_dialog(b, t, gesamt: int, res: str) -> bool:
        """Builder base, a single wall: dialog "Auf Level N verbessern?" with exactly one green button showing the
        price and the resource symbol (no "Bestätigen" text). True only if title, wall, green button, price AND
        resource match."""
        j = " ".join(ocr.norm(x[0]) for x in t).replace(" ", "")
        if "auflevel" not in j or "verbessern?" not in j.replace("verbessern", "verbessern?") or "mauer" not in j:
            return False
        if gruen_anteil(b, 350, 535, 470, 605) < 0.35:
            return False
        im_knopf = [x for x in t if 345 <= ocr.mitte(x)[0] <= 480 and 545 <= ocr.mitte(x)[1] <= 592]
        zs = re.sub("[^0-9]", "", "".join(x[0] for x in im_knopf).replace("O", "0").replace("o", "0"))
        if zs != str(gesamt):
            return False
        h, s, v = [c.astype(int) for c in cv2.split(cv2.cvtColor(b[552:586, 482:514], cv2.COLOR_BGR2HSV))]
        gold = float(((h >= 15) & (h <= 32) & (s > 120) & (v > 150)).mean())
        eli = float(((h >= 135) & (h <= 172) & (s > 80) & (v > 80)).mean())
        return (gold > 0.45) if res == "gold" else (eli > 0.3 and gold < 0.1)

    def _mauern_im_dorf(self, dorf: dict, hoechstens: int) -> int:
        """Select walls below the target level in the village and upgrade them with gold/elixir. Returns the count."""
        bis = int(self.wert("mauern_bis_level") or 0)
        fertig = getattr(self, "_mauern_fertig", None)
        if bis and fertig and fertig[0] == bis and time.monotonic() - fertig[1] < 1800:
            return 0
        g, e = dorf.get("gold") or 0, dorf.get("elixier") or 0
        res = str(self.wert("mauern_ressource"))
        if res == "beides":
            res = "gold" if g >= e else "elixier"
        vorher = g if res == "gold" else e
        menge = vorher - int(self.wert("mauern_ab"))
        gefunden = self._mauer_suchen(bis)
        if not gefunden:
            self._kamera_zurueck()
            return 0
        level, preis = gefunden
        anzahl = min(hoechstens, max(0, menge) // preis)
        if anzahl < 1:
            rt.log(f"MAUER: Level {level} kostet {preis:,} – {res} reicht nicht ({vorher:,})".replace(",", "."),
                   action="upgrade")
            self._kamera_zurueck()
            return 0
        rt.schlaf(0.6)                                           # the bar may still show the previous selection
        _, t, titel = self._leiste()
        mehr = self._knopf_x(t, "mehr")                          # "Mehr verbessern" exists only for walls
        if not titel or titel[0] != level or not mehr:
            rt.log(f"MAUER: Auswahl ist nicht mehr die Mauer – {[x[0] for x in t][:8]}", level="debug", action="upgrade")
            self._kamera_zurueck()
            return 0
        tippe(mehr[0], KNOPF_Y, warte=1.0)                       # multi-select, counts the first wall
        _, t, titel = self._leiste()
        plus = self._knopf_x(t, "hinzu")                         # "Mauer hinzufügen" +10 | +1
        nd = bool(getattr(self, "_mauer_res", None))             # builder base: sometimes only one "add" button
        mehr2 = self._knopf_x(t, "mehr")
        if nd and not plus and mehr2 and titel and titel[0] == level:   # the tap got lost -> once more
            tippe(mehr2[0], KNOPF_Y, warte=1.2)
            _, t, titel = self._leiste()
            plus = self._knopf_x(t, "hinzu")
            mehr2 = self._knopf_x(t, "mehr")
            if not plus and mehr2 and titel and titel[0] == level:
                # Last wall of this level: there is no multi-select. Buy the one wall through the single bar
                # (buttons right of "Mehr verbessern"); all checks below still apply.
                rt.log(f"MAUER: keine Mehrfachauswahl bei Level {level} – kauft die eine über die Einzel-Leiste",
                       action="upgrade")
                plus, anzahl = [mehr2[0]], 1
        if not titel or (titel[1] is None and anzahl > 1) or len(plus) < 1:
            # with few walls left there is only ONE "add" button (no +10) – that is enough
            rt.log(f"MAUER: Mehrfachauswahl ging nicht auf – {[(x[0], *map(int, ocr.mitte(x))) for x in t]}", level="warn",
                   action="upgrade")
            self._kamera_zurueck()
            return 0
        b = None
        plus1 = plus[-1]
        for _ in range(anzahl - 1):                              # "+1" = the right "add" button
            tippe(plus1, KNOPF_Y, streu=2, warte=0.5)
            b, t, titel = self._leiste()
            if not titel or titel[1] is None:                    # bar gone -> stop tapping blindly
                break
        if b is None:
            b, t, titel = self._leiste()
        for _ in range(3):                                       # during the animation the title can read (11, None)
            if titel and titel[0] == level and (titel[1] is not None or anzahl == 1):
                break
            rt.schlaf(1.0)
            b, t, titel = self._leiste()
        k = (titel[1] if titel else None) or 1
        if anzahl == 1:                                          # without "+1" it is exactly one ("x1" can read as 17);
            k = 1                                                # the total price is checked below
        if k > anzahl or not titel or titel[0] != level:
            rt.log(f"MAUER: Auswahl unklar ({titel}, soll {anzahl}x Level {level}) – abgebrochen", level="warn",
                   action="upgrade")
            rt.log(f"MAUER: Leiste gelesen – {[(x[0], *map(int, ocr.mitte(x))) for x in t]}", level="debug",
                   action="upgrade")
            rt.beweisbild(b, "mauer_auswahl")
            self._kamera_zurueck()
            return 0
        rechts = [x for x in self._knopf_x(t, "verbessern") if x > plus1 + 30]
        nur_gold = len(rechts) == 2 and res == "gold" and bool(getattr(self, "_mauer_res", None))
        if nur_gold and b is not None and self._lila_knopf(b, rechts[1]):
            nur_gold = False                                     # 2 buttons = gold | elixir (last walls, no ring)
                                                                 # -> elixir works, keep the gold
        if nd and res == "gold" and not nur_gold:                # builder base: gold only for walls without elixir
            rt.log(f"MAUER: Level {level} geht auch mit Elixier – Gold bleibt für die Gold-Mauern", action="upgrade")
            self._kamera_zurueck()
            return 0
        hd1 = not nd and len(rechts) == 1 and b is not None      # only one label was read
        lila = (lambda kx: self._lila_knopf(b, kx)) if nd else (lambda kx: self._lila_hd(b, kx))
        if hd1 and not lila(rechts[0]) and lila(rechts[0] + 93):
            rechts = [rechts[0], rechts[0] + 93]
        zwei = len(rechts) == 2 and b is not None and (not nd or res == "elixier")   # home village without ring
        if zwei and lila(rechts[1]) and not lila(rechts[0]):
            # last walls of a level -> only gold | elixir, no ring. Elixir button found by its purple symbol.
            rechts = rechts + [10 ** 6]                          # placeholder for the missing ring (never tapped)
        if len(rechts) != 3 and not nur_gold:                    # gold | elixir | blue ring (magic – never)
            lw = [(int(x), lila(x)) for x in rechts if x < 10 ** 5] if b is not None else []
            rt.log(f"MAUER: Knöpfe nicht eindeutig ({rechts}, lila {lw}, {res}) – abgebrochen", level="warn", action="upgrade")
            rt.beweisbild(b, "mauer_knoepfe")
            self._kamera_zurueck()
            return 0
        knopf = (rechts[0] if res == "gold" else rechts[1], KNOPF_Y)
        gesamt = self._preis(t)
        if nd and preis and b is not None:                       # numbers can come upside down ("360 000" -> "000095")
            kx = int(knopf[0])
            for fx in (2, 3):
                aus = cv2.resize(b[564:590, max(0, kx - 42):kx + 26], None, fx=fx, fy=fx, interpolation=cv2.INTER_CUBIC)
                zs = "".join(x[0] for x in ocr.lese(aus, min_conf=0.3)).replace("G", "6").replace("O", "0")
                zs = re.sub(r"\D", "", zs)
                v = int(zs) if 5 <= len(zs) <= 8 else 0
                # the symbol after the number is sometimes read as "0" (480 000 -> 4800000)
                pass_ = [w for w in (v, v // 10 if v % 10 == 0 else 0)
                         if w and abs(w - round(w / preis) * preis) <= 0.02 * w and 1 <= round(w / preis) <= anzahl]
                if pass_:
                    gesamt = pass_[0]
                    break
        if nd and gesamt and preis:                              # "x5" read as 1 -> count from the price
            k = max(1, round(gesamt / preis))
        if not gesamt or gesamt > vorher or gesamt < k * preis * 0.98:
            rt.log(f"MAUER: {k} Mauern – Gesamtpreis {gesamt} passt nicht (Preis {preis:,}, da {vorher:,}) – "
                   f"abgebrochen".replace(",", "."), level="warn", action="upgrade")
            rt.beweisbild(b, "mauer_preis")
            self._kamera_zurueck()
            return 0
        # Right before paying: read the amount live twice and require a cost number that is not red.
        # Otherwise the game could offer "buy the missing gold?" – the lock words catch that too, but this never
        # lets it get that far.
        b, t_voll = texte()
        live = ressourcen(t_voll).get(res)
        b2, t2 = texte()
        live2 = ressourcen(t2).get(res)
        if live and live2:
            # one read may lose the leading digit; a read equal to the known amount is trusted
            live = max(live, live2) if max(live, live2) == vorher else min(live, live2)
        else:
            live = None
        kx = knopf[0]
        rot = max(rot_anteil(b, kx - 42, 562, kx + 42, 592), rot_anteil(b2, kx - 42, 562, kx + 42, 592))
        rt.log(f"MAUER: vor Bezahlen {k}x {res}: gesamt {gesamt}, vorher {vorher}, live {live}, rot {rot:.3f}",
               level="debug", action="upgrade")
        if not live or gesamt > live or gesamt > vorher or rot > 0.05:
            rt.log(f"MAUER: {k} Mauern für {gesamt:,} {res} – live da {live}, vorher {vorher:,} oder Preis rot – "
                   f"nicht bezahlt".replace(",", "."), level="warn", action="sicherheit")
            rt.beweisbild(b, "mauer_live")
            self._kamera_zurueck()
            return 0
        vorher = min(vorher, live)
        tippe(*knopf, warte=1.8)
        b, t = texte()
        sperre = ocr.gesperrt(_ohne_shop(t), nur_kauf=True)
        if sperre:
            rt.log(f"MAUER: Sperrwort „{sperre}“ im Dialog – nichts bestätigt", level="warn", action="sicherheit")
            rt.beweisbild(b, "mauer_sperre")
            self._schliessen()
            self._kamera_zurueck()
            return 0
        ok = ocr.finde(t, "okay")
        best = ocr.finde(t, "bestätigen", "bestatigen", "confirm")
        betrag = [int(z) for x in t if "fur" in ocr.norm(x[0]).replace(" ", "")
                  for z in re.findall(r"\d{6,9}", x[0].replace("O", "0").replace("o", "0").replace(" ", ""))]
        andere = "gold" if res == "elixier" else "elixier"
        frage = " ".join(ocr.norm(x[0]) for x in t if "fur" in ocr.norm(x[0]).replace(" ", ""))
        if ok and (andere in frage or (betrag and max(betrag) > vorher)):
            rt.log(f"MAUER: Dialog will {max(betrag) if betrag else '?'}, da sind nur {vorher:,} – abgebrochen"
                   .replace(",", "."), level="warn", action="sicherheit")
            rt.beweisbild(b, "mauer_zu_teuer")
            self._schliessen()
            self._kamera_zurueck()
            return 0
        if ok and ocr.hat(t, "verbessern"):                      # several: "…really upgrade for X?"
            tippe(*ocr.mitte(ok), warte=2.0)
        elif best and ocr.hat(t, "verbessern") and ocr.mitte(best)[0] > 450:
            x1, y1, x2, y2 = best[1]                             # one: green button on the right, cost below
            tippe((x1 + x2) // 2, y2 + 15, warte=2.0)
        elif nd and self._nd_einzel_dialog(b, t, gesamt, res):   # "Auf Level 5 verbessern?" + green price button
            tippe(432, 568, warte=2.0)
        else:
            ohne = self._dorf_neu().get(res) if nd else None     # the single bar may buy without a dialog
            if not (ohne is not None and ohne <= vorher - gesamt * 0.9):
                rt.log(f"MAUER: kein Bestätigen-Dialog – {[x[0] for x in t][:12]}", level="warn", action="upgrade")
                rt.beweisbild(b, "mauer_kein_dialog")
                if not nd:                                       # in the builder base never look for a "red X" blindly
                    self._schliessen()
                self._kamera_zurueck()
                return 0
        b, t = texte()
        sperre = ocr.gesperrt(_ohne_shop(t), nur_kauf=True)
        if sperre or ocr.hat(t, "brauchst mehr"):
            rt.log(f"MAUER: Kauf-Dialog nach Bestätigen („{sperre}“) – geschlossen, nichts gekauft", level="warn",
                   action="sicherheit")
            rt.beweisbild(b, "mauer_kaufdialog")
            self._schliessen()
            self._kamera_zurueck()
            self.spaeter(float(self.wert("intervall_min")))
            return 0
        jetzt = self._dorf_neu().get(res)
        for _ in range(3):                                       # paid, but the amount is not readable yet
            if jetzt is not None:
                break
            time.sleep(1.5)
            jetzt = self._dorf_neu().get(res)
        if jetzt is None or jetzt >= vorher:
            rt.log(f"MAUER: {res} unverändert ({vorher:,} → {jetzt}) – nicht gezählt".replace(",", "."),
                   level="warn", action="upgrade")
            rt.beweisbild(texte()[0], "mauer_unveraendert")
            self._kamera_zurueck()
            return 0
        if preis:                                                # real count from the deduction
            m = round((vorher - jetzt) / preis)
            if m != k and 1 <= m <= k + 2 and abs((vorher - jetzt) - m * preis) <= 0.02 * preis:
                rt.log(f"MAUER: Abzug {vorher - jetzt:,} = {m} Mauern (gezählt waren {k})".replace(",", "."),
                       level="debug", action="upgrade")
                k = m
        n = rt.zaehle("mauern", k)
        rt.log(f"UPGRADE: {k} Mauer(n) Level {level} → {level + 1} für {vorher - jetzt:,} {res} "
               f"(heute {n})".replace(",", "."), action="upgrade")
        self._kamera_zurueck()
        return k

    # ------------------------------------------------------------------ menu
    def _menue_oeffnen(self):
        from core.dorf import ins_dorf
        b = None
        for _ in range(3):
            tippe(*K["bauarbeiter"], warte=1.5)
            b, t = texte()
            if ocr.hat(t, "gebäude und helden", "buildings and heroes") or _zeilen(t):
                return b, t
            ins_dorf(3)                       # not a blind Back: in the village that opens "Leave the game?"
        rt.log("UPGRADE: Bauen-Menü ging nicht auf", level="warn", action="upgrade")
        if b is not None:
            rt.beweisbild(b, "upgrade_menue_zu")
        return None, None

    @staticmethod
    def _lila_hd(b, kx: int) -> bool:
        """Home village bar without ring: the purple elixir symbol sits at kx+15..kx+40 above the button. Narrow
        window, because bright grass would otherwise count as gold yellow. Measured: elixir 0.14–0.17, gold 0.0."""
        x1, x2 = max(0, int(kx) + 15), min(b.shape[1], int(kx) + 40)
        h, s, v = [c.astype(int) for c in cv2.split(cv2.cvtColor(b[564:590, x1:x2], cv2.COLOR_BGR2HSV))]
        return float(((h >= 125) & (h <= 165) & (s > 90) & (v > 90)).mean()) > 0.07

    @staticmethod
    def _lila_knopf(b, kx: int) -> bool:
        """Cost line of the button at x=kx (y 564–590) shows the purple elixir symbol (right of the number)."""
        x1, x2 = max(0, int(kx) - 45), min(b.shape[1], int(kx) + 45)
        h, s, v = [c.astype(int) for c in cv2.split(cv2.cvtColor(b[564:590, x1:x2], cv2.COLOR_BGR2HSV))]
        lila = ((h >= 125) & (h <= 165) & (s > 90) & (v > 90)).mean()
        gelb = ((h >= 18) & (h <= 35) & (s > 120) & (v > 150)).mean()
        return float(lila) > 0.03 and float(lila) > float(gelb)

    @staticmethod
    def _menue_offen(b, t) -> bool:
        """Build menu open? Title also without spaces ("GebaudeundHelden") or the red X top right."""
        if any(w in ocr.norm(x[0]).replace(" ", "") for x in t for w in ("gebaudeundhelden", "buildingsandheroes")):
            return True
        if b is None:
            return False
        h, s, v = [c.astype(int) for c in cv2.split(cv2.cvtColor(b[8:40, 822:854], cv2.COLOR_BGR2HSV))]
        rot = float((((h <= 8) | (h >= 172)) & (s > 150) & (v > 150)).mean())
        return rot > 0.35

    def _menue_zu(self) -> None:
        b, t = texte()
        if self._menue_offen(b, t):
            tippe(*MENUE_X, warte=0.8)
            b, t = texte()
        if zustand(b)[0] != "dorf":
            zurueck(1.0)

    def _schliessen(self) -> None:
        """Close a dialog without confirming: red X top right in the dialog, else the Back key."""
        b, _ = texte()
        x = _rotes_x(b, DIALOG_X)
        if x:
            tippe(*x, warte=1.0)
        else:
            zurueck(1.0)
        self._menue_zu()

    # ------------------------------------------------------------------ one upgrade
    def _kandidat(self, z: dict, b, mauer: bool, dorf: dict) -> str:
        """'ok' | 'rathaus' | '' (skip) for one menu row."""
        ist_mauer = bool(re.search(r"\bmauern?(?:\s*x\s*\w{1,3})?\b|\bwalls?\b", ocr.norm(z["name"])))  # not "Mauerbrecher"
        if ist_mauer != mauer or (not mauer and self._auslassen(z["name"])):
            return ""
        if ocr.norm(z["name"]) in getattr(self, "_gescheitert", ()):
            return ""
        x1, y1, x2, y2 = z["kosten_box"]
        if rot_anteil(b, x1, y1, x2, y2) > 0.12:                 # red cost = not affordable
            return ""
        z["ressource"] = _ressource(b, z["kosten_box"])
        if z["ressource"] not in ("gold", "elixier", "dunkel"):
            rt.log(f"UPGRADE: „{z['name']}“ kostet {z['ressource']} – übersprungen", level="debug", action="upgrade")
            return ""
        if not self._reserve_ok(z, dorf):
            rt.log(f"UPGRADE: „{z['name']}“ würde die Reserve angreifen – übersprungen", level="debug",
                   action="upgrade")
            return ""
        return "rathaus" if _ist_rathaus(z["name"]) else "ok"

    def _ein_upgrade(self, mauer: bool, dorf: dict | None = None, labor: bool = False) -> bool:
        dorf = dorf or {}
        b, t = self._menue_oeffnen()
        if b is None:
            return False
        if labor:
            br = None
            for x in t:
                lx1, ly1, lx2, ly2 = LABOR_ZIFFERN
                if lx1 <= x[1][0] <= lx2 and ly1 <= x[1][1] <= ly2:
                    br = ocr.bruch(x[0]) or br
            if br and br[0] == 0:
                rt.log("LABOR: forscht gerade – nichts zu tun", action="upgrade")
                self._menue_zu()
                return False
            tippe(*LABOR_REITER, warte=1.5)
            b, t = texte()
            if not ocr.hat(t, "armeeverbesserung", "army upgrade", "labor", "laboratory"):
                rt.log(f"LABOR: Reiter nicht erkannt – {[x[0] for x in t][:8]}", level="warn", action="upgrade")
                self._menue_zu()
                return False
        vorrang = "liste" if (labor or mauer) else str(self.wert("vorrang") or "liste")
        rathaus_ok = bool(self.wert("rathaus_erlauben"))
        kandidaten: list[tuple[int, dict]] = []                  # (page, row) of affordable upgrades
        rathaus_seite = None
        andere = False                                           # any other building row seen at all
        vorher = None if labor else bauarbeiter(t, "menue_ziffern")
        for runde in range(4):                                   # scroll the list if needed
            for z in _zeilen(t):
                if not _ist_rathaus(z["name"]) and not mauer:
                    andere = andere or bool(re.search(r"[a-z]{3}", ocr.norm(z["name"])))
                art = self._kandidat(z, b, mauer, dorf)
                if art == "rathaus":
                    rathaus_seite = runde if rathaus_seite is None else rathaus_seite
                elif art == "ok":
                    kandidaten.append((runde, z))
            if kandidaten and (vorrang == "liste" or any(gruppe(z["name"]) == vorrang for _, z in kandidaten)):
                break
            if runde == 3:
                break
            vorige = [x[0] for x in t]
            wische(*WISCH, ms=500, warte=1.0)
            b, t = texte()
            if [x[0] for x in t] == vorige:                      # end of the list
                break
        wahl = None
        if kandidaten:
            passend = [k for k in kandidaten if vorrang != "liste" and gruppe(k[1]["name"]) == vorrang]
            seite, wahl = (passend or kandidaten)[0]
            if seite != runde:                                   # chosen row is on an earlier page: go back there
                wahl = self._zeile_holen(seite, wahl["name"], mauer, dorf)
        elif rathaus_seite is not None:
            if not rathaus_ok:
                rt.log("UPGRADE: Rathaus wäre bezahlbar – bleibt, „Rathaus erlauben“ ist aus", level="debug",
                       action="upgrade")
            elif andere:
                rt.log("UPGRADE: Rathaus wäre bezahlbar, es gibt aber noch andere Upgrades – Rathaus bleibt",
                       action="upgrade")
            else:
                wahl = self._zeile_holen(rathaus_seite, None, mauer, dorf, rathaus=True)
        if not wahl:
            was = 'keine bezahlbare Mauer' if mauer else 'Labor: keine bezahlbare Forschung' if labor else 'nichts bezahlbar'
            rt.log(f"UPGRADE: {was} in der Liste", action="upgrade")
            self._menue_zu()
            return False

        rt.log(f"UPGRADE: wählt „{wahl['name']}“ für {wahl['kosten']:,} {wahl.get('ressource', '?')}"
               .replace(",", "."), action="upgrade")
        nx1, ny1, nx2, ny2 = wahl["name_box"]
        tippe((nx1 + nx2) // 2, (ny1 + ny2) // 2, warte=1.8)    # opens the confirm dialog directly
        ok = self._bestaetigen(wahl, mauer, vorher, dorf, labor)
        if not ok and not mauer and not labor:
            self._gescheitert = getattr(self, "_gescheitert", set()) | {ocr.norm(wahl["name"])}
        return ok

    def _zeile_holen(self, seite: int, name: str | None, mauer: bool, dorf: dict,
                     rathaus: bool = False) -> dict | None:
        """Reopen the menu (it then starts at the top), scroll to the page and read the row again."""
        self._menue_zu()
        b, t = self._menue_oeffnen()
        if b is None:
            return None
        for _ in range(seite):
            wische(*WISCH, ms=500, warte=1.0)
            b, t = texte()
        for z in _zeilen(t):
            if rathaus and _ist_rathaus(z["name"]) and self._kandidat(z, b, mauer, dorf) == "rathaus":
                rt.log("UPGRADE: nur noch das Rathaus übrig – „Rathaus erlauben“ ist an, wird upgegradet",
                       action="upgrade")
                return z
            if not rathaus and ocr.norm(z["name"]) == ocr.norm(name or "") and self._kandidat(z, b, mauer, dorf) == "ok":
                return z
        return None

    # ------------------------------------------------------------------ confirm
    def _knoepfe(self, b, t) -> list[dict]:
        """Confirm buttons in the dialog with their cost. Magic buttons (hammer, book …) never get in here."""
        out = []
        for x in t:
            if x[1][1] < 380 or not ocr.hat([x], "bestätigen", "bestatigen", "confirm"):
                continue                                         # the title "… verbessern?" sits at the top
            bx1, by1, bx2, by2 = x[1][0] - 45, x[1][1] - 8, x[1][2] + 45, x[1][3] + 50
            drin = [y for y in t if bx1 <= ocr.mitte(y)[0] <= bx2 and by1 <= ocr.mitte(y)[1] <= by2]
            if any(ocr.magisch(y[0]) for y in drin):
                continue
            zahlen = [y for y in drin if _NUR_ZAHL.match(y[0].strip()) and (ocr.zahl(y[0]) or 0) >= 10]
            if zahlen:
                kosten, kbox = ocr.zahl(zahlen[0][0]), zahlen[0][1]
            else:                                                # number not read: area below the label
                kosten, kbox = None, (bx1 + 20, x[1][3] + 2, bx2 - 20, x[1][3] + 40)
            out.append({"knopf": x, "kosten": kosten, "kosten_box": kbox, "box": (bx1, by1, bx2, by2),
                        "gruen": gruen_anteil(b, bx1, by1, bx2, by2)})
        return out

    @staticmethod
    def _kosten_ziffern(b, k: dict) -> str:
        """Read the button's cost isolated: white digits -> black on white (shine and outline disturb otherwise).
        Returns only the digits (their order can slip with narrow ones)."""
        x1, y1, x2, y2 = k["kosten_box"]
        bx1, _, bx2, _ = k["box"]
        teil = b[max(0, y1 - 6):y2 + 6, max(0, bx1):bx2]
        if teil.size == 0:
            return ""
        hsv = cv2.cvtColor(teil, cv2.COLOR_BGR2HSV)
        m = ((hsv[..., 1] < 70) & (hsv[..., 2] > 170)).astype(np.uint8) * 255
        m = cv2.resize(255 - m, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        m = cv2.copyMakeBorder(m, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        texte_ = [y[0] for y in ocr.lese(cv2.cvtColor(m, cv2.COLOR_GRAY2BGR), min_conf=0.3)
                  if _NUR_ZAHL.match(y[0].strip())]
        return re.sub(r"\D", "", "".join(texte_))

    def _bestaetigen(self, wahl: dict, mauer: bool, vorher, dorf: dict, labor: bool = False) -> bool:
        b, t = texte()
        sperre = ocr.gesperrt(t, nur_kauf=True)
        if sperre:
            rt.log(f"UPGRADE: Kauf-Sperrwort „{sperre}“ im Dialog – nichts bestätigt, schließt", level="warn",
                   action="sicherheit")
            rt.beweisbild(b, "upgrade_sperre")
            self._schliessen()
            return False
        alle = self._knoepfe(b, t)
        if not alle:                                             # cost not readable in the shine of the animation
            rt.schlaf(1.2)
            b, t = texte()
            alle = self._knoepfe(b, t)
        soll = wahl.get("kosten") or 0                            # the green button must show the cost of the row
        for k in alle:                                           # shine: read the number isolated
            if soll and abs((k["kosten"] or 0) - soll) > soll * 0.02:
                z = self._kosten_ziffern(b, k)
                if z and sorted(z) == sorted(str(soll)):          # same digits = same cost
                    k["kosten"] = soll
        knoepfe = [k for k in alle if k["gruen"] >= 0.2 and soll and abs((k["kosten"] or 0) - soll) <= soll * 0.02]
        if mauer and len(knoepfe) > 1:                           # wall: gold button left, elixir button right
            res = str(self.wert("mauern_ressource"))
            if res == "beides":
                res = "gold" if (dorf.get("gold") or 0) >= (dorf.get("elixier") or 0) else "elixier"
            knoepfe.sort(key=lambda k: k["knopf"][1][0], reverse=(res == "elixier"))
        if not knoepfe:
            rt.log(f"UPGRADE: kein grüner Kosten-Knopf erkannt – "
                   f"(soll {soll}) {[(k['kosten'], round(k['gruen'], 2)) for k in alle]} "
                   f"{[x[0] for x in t if x[1][1] > 380][:12]}", level="warn", action="upgrade")
            rt.beweisbild(b, "upgrade_kein_bestaetigen")
            self._schliessen()
            return False
        k = knoepfe[0]
        x1, y1, x2, y2 = k["kosten_box"]
        if rot_anteil(b, x1, y1, x2, y2) > 0.12:
            rt.log("UPGRADE: Kosten rot (zu wenig) – nicht bestätigt", action="upgrade")
            self._schliessen()
            return False
        bx1, _, bx2, _ = k["box"]
        tippe((bx1 + bx2) // 2, (k["knopf"][1][1] + y2) // 2, warte=2.0)

        # Check afterwards: a gem or purchase dialog now -> close it at once
        b, t = texte()
        sperre = ocr.gesperrt(t, nur_kauf=True)
        if sperre:
            rt.log(f"UPGRADE: nach Bestätigen Sperrdialog „{sperre}“ – geschlossen, nichts gekauft",
                   level="warn", action="sicherheit")
            rt.beweisbild(b, "upgrade_sperre_danach")
            self._schliessen()
            self.spaeter(float(self.wert("intervall_min")))
            return False
        nachher = bauarbeiter(t, "menue_ziffern") or bauarbeiter(t)
        if vorher and nachher and nachher[0] >= vorher[0] and not mauer:
            rt.log(f"UPGRADE: Bauarbeiter unverändert ({vorher} → {nachher}) – nicht gezählt", level="warn",
                   action="upgrade")
            rt.beweisbild(b, "upgrade_unveraendert")
            self._schliessen()
            return False
        n = rt.zaehle("mauern" if mauer else "labor" if labor else "upgrades")
        rt.log(f"UPGRADE: {'Mauer' if mauer else 'Forschung' if labor else 'Gebäude'} „{wahl['name']}“ gestartet für "
               f"{k['kosten']:,} {wahl.get('ressource', '?')} (heute {n})".replace(",", "."), action="upgrade")
        self._menue_zu()
        return True
