"""Attack (farming): battle menu -> check the army -> "Kampf finden" -> pick an opponent by loot -> deploy ->
wait for the end of the battle -> home.

 - Village: "Kampf" bottom left -> multiplayer menu: "Kampf finden" -> army window (camp e.g. 320/320) with
   "Angriff!" -> search (costs gold per skip). The ranked tournament card is used only when the setting is on.
 - Troops are not trained by the bot: the army refills itself after each battle. The bot only checks the camp.
 - Search: loot top left (gold, elixir, dark elixir), "Weiter" bottom right, "Kampf beenden" bottom left,
   "army boost" / "hero potion" (magic items) in between -> deploy points stay above y 540.
 - Deploy: drag the map all the way down (the top edge is then always in the same place) and deploy along the two
   upper edges of the diamond (tip at about (430, 70), edges down to about (40, 330) / (820, 330)).
 - Card bar: groups troops | siege | heroes | spells. Troop/spell = "xN" top right, hero = level number bottom left.
   Spell cards are the xN cards right of the last hero.
"""
from __future__ import annotations

import re
import time
from collections import deque
from pathlib import Path

from core import ocr
from core.bild import bild
from core.dorf import K, ins_dorf, lager_max, ressourcen, rotes_x, texte, zustand
from core.geraet import tippe, tippe_viele, wische, zurueck
from core.laufzeit import rt
from modules import Modul

LEISTE = (0, 625, 860, 732)           # card bar during a battle
KARTE_B = 68                          # width of one card
# Deploy lines along the upper edges of the diamond after the map was dragged all the way down.
# Never below y 540: "Kampf beenden", army boost, hero potion and "Weiter" sit there.
SEITEN = {
    "oben_links": ((380, 112), (70, 318)),
    "oben_rechts": ((480, 112), (790, 318)),
}
SPITZE = (430, 105)
LUFTABWEHR = Path(__file__).resolve().parents[1] / "vorlagen" / "luftabwehr"

STILL_AB_S = 40            # end a battle early at the earliest after 40 s
STILL_S = 20               # loot unchanged for 20 s and damage >= 50 % -> end the battle (star is safe)
STILL_S_OHNE_STERN = 35    # below 50 % wait longer


def _linie(a, b, n: int) -> list[tuple[int, int]]:
    if n <= 1:
        return [((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)]
    return [(int(a[0] + (b[0] - a[0]) * i / (n - 1)), int(a[1] + (b[1] - a[1]) * i / (n - 1))) for i in range(n)]


def _zauber_art(b, x, cy) -> str:
    """Spell card by colour: rage purple, lightning blue, everything else 'andere'."""
    import cv2
    import numpy as np
    h = cv2.cvtColor(b[cy - 10:cy + 30, max(0, x - 20):x + 20], cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hue, sat, _ = np.median(h, 0)
    if 120 <= hue <= 160:
        return "wut"
    if 90 <= hue <= 115 and sat >= 120:
        return "blitz"
    return "andere"


def _truppen_mitte(b) -> tuple[int, int] | None:
    """Densest spot of the own troops: green health bars (buildings have purple bars)."""
    import cv2
    h = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(h, (40, 150, 170), (85, 255, 255))
    m[:90] = 0
    m[600:] = 0
    _, _, st, _ = cv2.connectedComponentsWithStats(m)
    balken = [(x + w // 2, y + 25) for x, y, w, hh, a in st[1:] if 14 <= w <= 70 and 2 <= hh <= 9 and a >= 0.6 * w * hh]
    if not balken:
        return None
    best = max(balken, key=lambda p: sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) < 150 for q in balken))
    nah = [q for q in balken if abs(best[0] - q[0]) + abs(best[1] - q[1]) < 150]
    return int(sum(q[0] for q in nah) // len(nah)), int(min(560, sum(q[1] for q in nah) // len(nah)))


_VORLAGEN = None


def _luftabwehr(b) -> list[tuple[int, int]]:
    """Air defenses found with the images in vorlagen/luftabwehr/*.png, nearest to the deploy tip first.
    Without images the list is empty and lightning spells go in front of the troops."""
    import cv2
    global _VORLAGEN
    if _VORLAGEN is None:
        _VORLAGEN = [cv2.imread(str(p)) for p in sorted(LUFTABWEHR.glob("*.png"))]
        _VORLAGEN = [v for v in _VORLAGEN if v is not None]
    treffer = []
    flaeche = b[90:600]
    for v in _VORLAGEN:
        r = cv2.matchTemplate(flaeche, v, cv2.TM_CCOEFF_NORMED)
        ys, xs = (r >= 0.72).nonzero()
        for x, y in zip(xs, ys):
            p = (int(x + v.shape[1] // 2), int(y + 90 + v.shape[0] // 2))
            if all(abs(p[0] - q[0]) + abs(p[1] - q[1]) > 40 for q in treffer):
                treffer.append(p)
    return sorted(treffer, key=lambda p: abs(p[0] - SPITZE[0]) + abs(p[1] - SPITZE[1]))


def karten(t) -> dict:
    """Cards of the battle bar from the texts: {'truppen': [(x, n)], 'helden': [x], 'zauber': [(x, n)]}."""
    x1, y1, x2, y2 = LEISTE
    mit_zahl, helden = [], []
    for x in t:
        if not (y1 <= x[1][1] and x[1][3] <= y2 + 5):
            continue
        m = re.fullmatch(r"[xX×]\s*(\d{1,3})", x[0].strip())
        if m and x[1][1] < y1 + 45:                                  # "x10" top right on the card
            mit_zahl.append((x[1][2] - KARTE_B // 2 + 4, int(m.group(1))))
        elif re.fullmatch(r"\d{1,3}", x[0].strip()) and x[1][1] > y1 + 60:   # level bottom left (hero)
            helden.append(x[1][0] + KARTE_B // 2 - 7)
    mit_zahl.sort()
    # Every card carries a level number; hero/siege = a card with a level but without "xN"
    helden = sorted(h for h in helden if all(abs(h - k[0]) > KARTE_B // 2 for k in mit_zahl))
    if helden:                                           # order: troops | siege/heroes | spells
        grenze = min(helden)
        truppen = [k for k in mit_zahl if k[0] < grenze]
        zauber = [k for k in mit_zahl if k[0] > grenze]
        if zauber:                                       # right of the first spell there are no heroes:
            z0 = min(k[0] for k in zauber)               # a card without a read "xN" is a spell of unknown count
            zauber = sorted(zauber + [(h, 11) for h in helden if h > z0])
            helden = [h for h in helden if h < z0]
    else:
        truppen, zauber = mit_zahl, []
    return {"truppen": truppen, "helden": helden, "zauber": zauber}


class Angriff(Modul):
    id = "angriff"
    label = "Angreifen"
    icon = "force"
    description = ("Farmt im Mehrspieler-Modus: wählt Gegner nach Beute, setzt Truppen und Helden am Rand ab und "
                   "wartet das Kampfende ab. Nutzt nie Armee-Schub oder Helden-Trank.")
    settings = [
        {"key": "an", "type": "toggle", "label": "Angreifen", "default": True},
        {"key": "min_gold", "type": "number", "label": "Mindestens Gold", "default": 300000, "min": 0,
         "max": 5000000},
        {"key": "min_elixier", "type": "number", "label": "Mindestens Elixier", "default": 300000, "min": 0,
         "max": 5000000},
        {"key": "min_dunkel", "type": "number", "label": "Mindestens Dunkles Elixier", "default": 0, "min": 0,
         "max": 100000},
        {"key": "bedingung", "type": "dropdown", "label": "Beute-Ziel", "default": "eins",
         "options": [{"value": "eins", "label": "Gold oder Elixier reicht"},
                     {"value": "alle", "label": "Gold und Elixier"},
                     {"value": "summe", "label": "Gold und Elixier zusammen"}]},
        {"key": "min_summe", "type": "number", "label": "Mindestens Gold und Elixier zusammen", "default": 800000,
         "min": 0, "max": 10000000, "help": "Nur beim Beute-Ziel „Gold und Elixier zusammen“.",
         "visible_if": {"field": "angriff.bedingung", "equals": "summe"}},
        {"key": "stopp_wenn_voll", "type": "toggle", "label": "Pause, wenn alle Lager voll sind", "default": True,
         "help": "Sind Gold, Elixier und Dunkles Elixier voll, greift der Bot nicht an."},
        {"key": "bedarf", "type": "toggle", "label": "Beute nach Bedarf wählen", "default": True,
         "help": "Fehlt eine Ressource, nimmt der Bot nur Gegner, die davon genug haben."},
        {"key": "brauche_gold_unter", "type": "number", "label": "Gold gilt als knapp unter", "default": 5000000,
         "min": 0, "max": 50000000, "visible_if": {"field": "angriff.bedarf", "truthy": True}},
        {"key": "brauche_elixier_unter", "type": "number", "label": "Elixier gilt als knapp unter",
         "default": 5000000, "min": 0, "max": 50000000, "visible_if": {"field": "angriff.bedarf", "truthy": True}},
        {"key": "brauche_dunkel_unter", "type": "number", "label": "Dunkles Elixier gilt als knapp unter",
         "default": 50000, "min": 0, "max": 500000, "visible_if": {"field": "angriff.bedarf", "truthy": True}},
        {"key": "min_dunkel_bedarf", "type": "number", "label": "Mindestens Dunkles Elixier, wenn knapp",
         "default": 5000, "min": 0, "max": 100000, "visible_if": {"field": "angriff.bedarf", "truthy": True}},
        {"key": "max_suchen", "type": "number", "label": "Höchstens Gegner überspringen", "default": 25, "min": 1,
         "max": 300, "help": "Danach greift der Bot den aktuellen Gegner an. Jedes Überspringen kostet Gold."},
        {"key": "seite", "type": "dropdown", "label": "Truppen absetzen", "default": "beide",
         "options": [{"value": "beide", "label": "an beiden oberen Kanten"},
                     {"value": "oben_links", "label": "nur an der oberen linken Kante"},
                     {"value": "oben_rechts", "label": "nur an der oberen rechten Kante"}],
         "help": "Der Bot setzt die Armee ein, die im Spiel eingestellt ist."},
        {"key": "vorlage", "type": "text", "label": "Armee-Vorlage", "default": "",
         "help": "Name einer im Spiel gespeicherten Vorlage, z. B. „Armee 1“. Leer = die aktuelle Armee nutzen. "
                 "Der Bot wählt die Vorlage nach jedem Start einmal im Armee-Fenster aus."},
        {"key": "helden_faehigkeit_s", "type": "number", "label": "Helden-Fähigkeit nach", "default": 12, "min": 0,
         "max": 120, "unit": "s", "help": "0 = Fähigkeit nicht auslösen"},
        {"key": "zauber_s", "type": "number", "label": "Zauber wirken nach", "default": 10, "min": -1,
         "max": 120, "unit": "s", "help": "-1 = keine Zauber"},
        {"key": "max_kampf_s", "type": "number", "label": "Kampf spätestens beenden nach", "default": 175,
         "min": 30, "max": 180, "unit": "s"},
        {"key": "max_pro_stunde", "type": "number", "label": "Höchstens Angriffe pro Stunde", "default": 0,
         "min": 0, "max": 60, "help": "0 = keine Grenze"},
        {"key": "max_pro_tag", "type": "number", "label": "Höchstens Angriffe pro Tag", "default": 0, "min": 0,
         "max": 500, "help": "0 = keine Grenze"},
        {"key": "warten_min", "type": "number", "label": "Armee nicht voll: wieder prüfen nach", "default": 4,
         "min": 0, "max": 60, "unit": "min"},
        {"key": "turnier", "type": "toggle", "label": "Ranglistenkampf mitmachen", "default": False,
         "help": "Meldet sich zum Turnier an und spielt die freien Turnier-Angriffe vor dem Farmen."},
    ]
    kennzahlen = [
        {"key": "angriffe_heute", "label": "Angriffe heute"},
        {"key": "suchen_heute", "label": "Gegner übersprungen heute"},
        {"key": "letzte_beute", "label": "Letzte Beute"},
    ]
    knoten = [
        {"id": "armee", "label": "Armee prüfen", "kind": "action",
         "description": "Kampf finden, Armee-Fenster: Lager voll? Dann Angriff"},
        {"id": "suche", "label": "Gegner suchen", "kind": "mode",
         "description": "Beute lesen, zu wenig: Weiter"},
        {"id": "kampf", "label": "Angreifen", "kind": "mode",
         "description": "Truppen und Helden am Rand absetzen, Helden-Fähigkeit, Kampfende abwarten"},
        {"id": "ergebnis", "label": "Nach Hause", "kind": "action"},
    ]
    zaehler = ["angriffe", "suchen"]

    def __init__(self):
        super().__init__()
        self._stunde: deque[float] = deque()     # monotonic start times of the attacks of the last hour
        self._vorlage_ok = ""                    # army template already chosen in this run

    def faellig(self, dorf: dict) -> bool:
        grenze = int(self.wert("max_pro_tag"))
        if grenze and rt.heute("angriffe") >= grenze:
            return False
        pro_h = int(self.wert("max_pro_stunde") or 0)
        while self._stunde and time.monotonic() - self._stunde[0] > 3600:
            self._stunde.popleft()
        if pro_h and len(self._stunde) >= pro_h:
            return False
        return super().faellig(dorf)

    def laufen(self, dorf: dict) -> bool:
        self._eigene = {k: v for k, v in dorf.items() if k in ("gold", "elixier", "dunkles_elixier") and v}
        if self.wert("stopp_wenn_voll"):
            from tools.lager import fuellstand
            f = fuellstand(bild())
            self._voll = f
            if f["gold_voll"] and f["elixier_voll"] and f["dunkel_voll"] and self._wirklich_voll(dorf, f):
                rt.melde("warten", "Lager voll")
                rt.log("Lager voll: Gold, Elixier und Dunkles Elixier – keine Angriffe", action="lager")
                rt.hauptdorf_voll = time.monotonic()
                self.spaeter(20)
                return False
        t = self._menue()
        if t is None:
            self.spaeter(2)
            return False
        self._rang = False
        if self.wert("turnier"):
            t = self._turnier(t)
        erg = self._suchen(t)
        if erg == "armee":
            self._menue_zu()
            self.spaeter(float(self.wert("warten_min")))
            return False
        if not erg:
            self.spaeter(2)
            return False
        self._stunde.append(time.monotonic())
        self._kaempfen()
        self._nach_hause()
        n = rt.zaehle("angriffe")
        rt.log(f"ANGRIFF fertig (heute {n})", action="angriff")
        return True

    def _wirklich_voll(self, dorf: dict, f: dict) -> bool:
        """Storages really full: the bars look full too early, so compare the amount with the real capacity
        (0.1 % margin for reading errors). Without a readable capacity the bar counts."""
        kap = self.__dict__.setdefault("_kapazitaet", {})
        fehlt = []
        for name, schluessel, y, mind in (("elixier", "elixier_voll", 67, 1_000_000), ("gold", "gold_voll", 30, 1_000_000),
                                          ("dunkles_elixier", "dunkel_voll", 103, 10_000)):
            if name not in kap:
                m = lager_max(y, mind)
                if m and name == "gold" and m > 2 * kap.get("elixier", m):
                    m = kap["elixier"]                     # gaps in "24 000 000" read as 1 (1241000000)
                if m:
                    kap[name] = m
                    rt.log(f"LAGER: {name} fasst {m:,}".replace(",", "."), action="lager")
            wert = dorf.get(name)
            if name not in kap or wert is None or wert < kap[name] * 0.85:
                continue                                   # contradicts the full bar: leading digit lost
            if wert < kap[name] * 0.999:
                f[schluessel] = False
                fehlt.append(f"{name} {wert:,}/{kap[name]:,}".replace(",", "."))
        if fehlt:
            rt.log(f"LAGER: Balken voll, aber es fehlt noch: {', '.join(fehlt)}", action="lager")
        return not fehlt

    def _turnier(self, t):
        """Ranked tournament: sign up when possible and play the free tournament attacks first. Other states of the
        tournament card are reported once with an image."""
        karte = [x for x in t if 300 <= x[1][0] and x[1][2] <= 560 and 460 <= x[1][1] <= 560]
        if ocr.hat(karte, "turnier beitreten", "turnierbeitreten", "join tournament"):
            tippe(*ocr.mitte(ocr.finde(karte, "turnier beitreten", "turnierbeitreten", "join tournament")), warte=2.5)
            _, t2 = texte()
            knopf = [x for x in t2 if ocr.hat([x], "beitreten", "join") and x[1][0] > 480 and x[1][1] > 480]
            if knopf:
                tippe(*ocr.mitte(knopf[0]), warte=2.5)
                rt.log("TURNIER: angemeldet", action="turnier")
            else:
                rt.log("TURNIER: Anmelde-Dialog nicht erkannt", level="warn", action="turnier")
                ins_dorf(3)
            return self._menue() or t
        knopf = ocr.finde(karte, "kampf finden", "kampffinden", "find a match")
        zahl = next((re.search(r"(\d+)\s*/\s*(\d+)", x[0]) for x in karte if re.search(r"\d+\s*/\s*\d+", x[0])), None)
        heute = time.strftime("%Y-%m-%d")
        if getattr(self, "_rang_tag", None) != heute:
            self._rang_tag, self._rang_n, self._rang_aus = heute, 0, False
        offen = int(zahl.group(1)) < int(zahl.group(2)) if zahl else self._rang_n < 10   # "0/10" often read as "OVO"
        if knopf and offen and not self._rang_aus:
            self._rang = True                                 # tournament attack first (no skip, no loot choice)
            self._rang_n += 1
            rt.log(f"TURNIER: Angriff {self._rang_n} heute (Karte: {[x[0] for x in karte]})", action="turnier")
            return [knopf]
        if knopf and zahl:
            return [x for x in t if x not in karte]           # tournament attacks used up for today
        if karte and not ocr.hat(karte, "angemeldet", "vorbereitet", "beginnt", "registered", "starts"):
            if not getattr(self, "_turnier_gemeldet", False):
                self._turnier_gemeldet = True
                rt.log(f"TURNIER: Karte zeigt {[x[0] for x in karte]} – dieser Zustand ist nicht eingebaut",
                       level="warn", action="turnier")
                rt.beweisbild(bild(), "turnier_bereit")
        return t

    # ------------------------------------------------------------------ menu + army
    def _menue(self):
        """Open the battle menu; tap away info windows (events) with "Weiter". -> texts or None."""
        for _ in range(3):
            tippe(*K["angreifen"], warte=2.2)
            _, t = texte()
            if ocr.hat(t, "kampf finden", "find a match"):
                return t
            weiter = [x for x in t if ocr.hat([x], "weiter", "continue") and 300 < ocr.mitte(x)[0] < 560]
            if weiter:
                tippe(*ocr.mitte(weiter[0]), warte=1.5)
            else:
                ins_dorf(3)                   # not a blind Back: in the village that opens "Leave the game?"
        rt.log("ANGRIFF: Kampf-Menü ging nicht auf", level="warn", action="suche")
        return None

    def _menue_zu(self) -> None:
        for _ in range(3):
            z, t, b = zustand()
            if z == "dorf":
                return
            if z in ("verbindung", "beenden_dialog", "truhe", "erz_weiter", "bewertung", "ergebnis"):
                ins_dorf(4)
                continue
            x = rotes_x(b, (430, 90, 860, 260))
            tippe(*x, warte=1.0) if x else zurueck(1.2)

    @staticmethod
    def _lager(t) -> tuple[int, int] | None:
        """Largest fraction in the army window = troops in the camp (e.g. 320/320)."""
        brueche = [ocr.bruch(x[0]) for x in t]
        brueche = [b for b in brueche if b and b[1] >= 20]
        return max(brueche, key=lambda b: b[1]) if brueche else None

    # ------------------------------------------------------------------ army template
    def _vorlage_waehlen(self, name: str) -> None:
        """Army window: tab "Gespeicherte Vorlagen" -> row with the template name -> its train/use button ->
        back to "Meine Armee". Only buttons with a train/use word; gem, purchase and magic texts are never tapped."""
        self._vorlage_ok = name                       # one attempt per run, even if it fails
        rt.melde("armee", f"Wählt die Armee-Vorlage „{name}“")
        _, t = texte()
        reiter = ocr.finde(t, "gespeicherte", "vorlagen", "saved")
        if not reiter:
            rt.log(f"Armee-Vorlage: Reiter „Gespeicherte Vorlagen“ nicht gefunden – {[x[0] for x in t][:10]}",
                   level="warn", action="armee")
            return
        tippe(*ocr.mitte(reiter), warte=1.5)
        b, t = texte()
        soll = re.sub(r"\s+", "", ocr.norm(name))
        titel = next((x for x in t if soll and soll in re.sub(r"\s+", "", ocr.norm(x[0]))), None)
        if titel is None:
            rt.log(f"Armee-Vorlage „{name}“ nicht in der Liste – {[x[0] for x in t][:14]}", level="warn",
                   action="armee")
            rt.beweisbild(b, "armee_vorlage_fehlt")
        else:
            woerter = ("trainieren", "verwenden", "auswahlen", "auswählen", "laden", "train", "use", "select")
            knoepfe = [x for x in t if ocr.hat([x], *woerter) and abs(ocr.mitte(x)[1] - ocr.mitte(titel)[1]) < 70
                       and not ocr.gesperrt([x]) and not ocr.magisch(x[0])]
            if not knoepfe or ocr.gesperrt(t, nur_kauf=True):
                rt.log(f"Armee-Vorlage: kein Knopf zum Übernehmen neben „{titel[0]}“ – nichts getippt", level="warn",
                       action="armee")
                rt.beweisbild(b, "armee_vorlage_knopf")
            else:
                k = min(knoepfe, key=lambda x: abs(ocr.mitte(x)[1] - ocr.mitte(titel)[1]))
                tippe(*ocr.mitte(k), warte=1.5)
                _, t2 = texte()
                ok = ocr.finde(t2, "okay", "bestätigen", "bestatigen", "confirm")
                if ok and not ocr.gesperrt(t2, nur_kauf=True):
                    tippe(*ocr.mitte(ok), warte=1.5)
                rt.log(f"Armee-Vorlage „{name}“ übernommen", action="armee")
        _, t = texte()
        zurueck_reiter = ocr.finde(t, "meine armee", "meinearmee", "my army")
        if zurueck_reiter:
            tippe(*ocr.mitte(zurueck_reiter), warte=1.2)

    # ------------------------------------------------------------------ search
    def _suchen(self, t):
        """Kampf finden -> check the army window -> Angriff! -> pick an opponent.
        -> True (opponent chosen), False (error) or 'armee' (camp not full)."""
        rt.melde("armee", "Armee prüfen")
        ziel = ocr.finde([x for x in t if self._rang or x[1][0] < 300], "kampf finden", "kampffinden", "find a match")
        if not ziel:                                      # normally only the left card, the right one is the tournament
            rt.log(f"SUCHE: „Kampf finden“ nicht gefunden – {[x[0] for x in t][:10]}", level="warn", action="suche")
            self._menue_zu()
            return False
        tippe(*ocr.mitte(ziel), warte=2.5)
        b, t = texte()
        los = ocr.finde(t, "angriff!", "angriff", "attack!")
        if not los or ocr.gesperrt([los]):
            rt.log(f"SUCHE: kein „Angriff!“-Knopf – {[x[0] for x in t][:12]}", level="warn", action="suche")
            rt.beweisbild(b, "suche_kein_angriff")
            if self._rang:
                self._rang_aus = True                         # tournament not possible right now: farm normally today
            self._menue_zu()
            return False
        vorlage = str(self.wert("vorlage") or "").strip()
        if vorlage and self._vorlage_ok != vorlage:
            self._vorlage_waehlen(vorlage)
            b, t = texte()
            los = ocr.finde(t, "angriff!", "angriff", "attack!") or los
        voll = self._lager(t)
        if voll and voll[0] < voll[1]:
            rt.melde("armee", f"Wartet auf die Armee ({voll[0]}/{voll[1]})", status="waiting")
            rt.log(f"ARMEE: noch nicht voll ({voll[0]}/{voll[1]}) – später", action="armee")
            if self._rang:
                self._rang_n -= 1
            return "armee"
        rt.log(f"ARMEE: {voll[0]}/{voll[1]} – Angriff!" if voll else "ARMEE: Lager nicht lesbar – Angriff!",
               action="armee")
        tippe(*ocr.mitte(los), warte=3.0)
        rt.melde("suche", "Sucht Gegner")
        _, t = texte()
        if ocr.hat(t, "schild", "shield") and ocr.hat(t, "okay"):
            tippe(*ocr.mitte(ocr.finde(t, "okay")), warte=3.0)       # the shield expires, normal when farming

        if self._rang:                                        # tournament: the opponent is fixed
            ende = time.monotonic() + 40
            while time.monotonic() < ende:
                z, t2, b2 = zustand()
                if z in ("suche", "kampf"):
                    rt.log("SUCHE: Turnier-Gegner angreifen", action="suche")
                    return True
                if ocr.hat(t2, "angriff bestätigen", "angriffbestatigen", "confirm attack"):
                    ok = [x for x in t2 if ocr.hat([x], "angriff", "attack") and 400 < x[1][1] < 520 and x[1][0] > 430]
                    if ok:                                    # "uses one of your remaining attacks"
                        tippe(*ocr.mitte(ok[0]), warte=3)
                        continue
                ok = ocr.finde(t2, "okay")
                if ok and z == "unbekannt" and not ocr.gesperrt(t2, nur_kauf=True):
                    tippe(*ocr.mitte(ok), warte=2)
                rt.schlaf(1.5)
            rt.log(f"TURNIER: kein Gegner nach 40 s – {[x[0] for x in t2][:10]}", level="warn", action="turnier")
            rt.beweisbild(b2, "turnier_kein_gegner")
            self._rang_aus = True                             # do not try again today
            self._menue_zu()
            return False
        for nr in range(int(self.wert("max_suchen")) + 1):
            beute, t = self._beute_lesen()
            if beute is None:
                self._menue_zu()
                return False
            rt.melde("suche", f"Sucht Gegner – Nr. {nr + 1}: Gold {beute['gold']:,} · Elixier {beute['elixier']:,} · "
                              f"Dunkel {beute['dunkel']:,}".replace(",", "."))
            if nr == 0:                                       # own resources top right -> what is needed
                self._eigene = {**getattr(self, "_eigene", {}), **ressourcen(t)}
            if self._lohnt(beute) or nr == int(self.wert("max_suchen")):
                if getattr(self, "_eigene", None):
                    rt.log(f"SUCHE: Bedarf {sorted(self._bedarf()) or 'nichts knapp'}", level="debug", action="suche")
                rt.log(f"SUCHE: Gegner {nr + 1} angreifen – Gold {beute['gold']:,}, Elixier {beute['elixier']:,}, "
                       f"Dunkel {beute['dunkel']:,}".replace(",", "."), action="suche")
                rt.kennzahl(letzte_beute=f"{beute['gold'] // 1000}k / {beute['elixier'] // 1000}k")
                return True
            rt.zaehle("suchen")
            w = [x for x in t if ocr.hat([x], "weiter", "next") and x[1][0] > 650 and x[1][1] > 480]
            tippe(*(ocr.mitte(w[0]) if w else K["weiter"]), warte=1.5)
        return True

    def _beute_lesen(self):
        ende = time.monotonic() + 30                     # clouds while searching
        while time.monotonic() < ende:
            z, t, b = zustand()
            if z == "suche":
                x1, y1, x2, y2 = K["beute"]
                zahlen = sorted(((x[1][1], ocr.zahl(x[0])) for x in t
                                 if x[1][0] < x2 and y1 <= x[1][1] <= y2 and re.fullmatch(r"[\d\s.,]+", x[0].strip())
                                 and ocr.zahl(x[0]) is not None), key=lambda z: z[0])
                w = [z[1] for z in zahlen] + [0, 0, 0]
                return {"gold": w[0], "elixier": w[1], "dunkel": w[2]}, t
            if z == "verbindung":
                rt.log("SUCHE: Verbindung verloren – Abbruch, neuer Versuch", level="warn", action="suche")
                return None, None
            rt.schlaf(1.5)
        rt.log("SUCHE: kein Gegner nach 30 s", level="warn", action="suche")
        rt.beweisbild(b, "suche_kein_gegner")
        return None, None

    def _lohnt(self, b: dict) -> bool:
        voll = getattr(self, "_voll", None) or {}
        if voll.get("gold_voll") and voll.get("elixier_voll") and not voll.get("dunkel_voll"):
            # only dark elixir is missing -> pick opponents by dark elixir
            return b["dunkel"] >= int(self.wert("min_dunkel_bedarf"))
        if self.wert("bedingung") == "summe":
            return b["gold"] + b["elixier"] >= int(self.wert("min_summe"))
        g = b["gold"] >= int(self.wert("min_gold"))
        e = b["elixier"] >= int(self.wert("min_elixier"))
        d = b["dunkel"] >= int(self.wert("min_dunkel"))
        if self.wert("bedarf") and getattr(self, "_eigene", None):
            bed = self._bedarf()
            if "dunkel" in bed and b["dunkel"] < int(self.wert("min_dunkel_bedarf")):
                return False
            ge = [{"gold": g, "elixier": e}[r] for r in ("gold", "elixier") if r in bed]
            if ge:
                return d and any(ge)                          # what is missing, the opponent must have
            if "dunkel" in bed:
                return d
        return d and ((g and e) if self.wert("bedingung") == "alle" else (g or e))

    def _bedarf(self) -> set:
        """What is scarce (own resources below the threshold)."""
        eig = self._eigene
        bed = set()
        for r, k, sw in (("gold", "gold", "brauche_gold_unter"), ("elixier", "elixier", "brauche_elixier_unter"),
                         ("dunkel", "dunkles_elixier", "brauche_dunkel_unter")):
            if k in eig and eig[k] < int(self.wert(sw)):
                bed.add(r)
        return bed

    # ------------------------------------------------------------------ battle
    def _punkte(self, n: int) -> list[tuple[int, int]]:
        seite = str(self.wert("seite"))
        if seite in SEITEN:
            return _linie(*SEITEN[seite], n)
        links = _linie(*SEITEN["oben_links"], (n + 1) // 2)          # both: alternate left/right
        rechts = _linie(*SEITEN["oben_rechts"], n // 2) if n >= 2 else []
        out = []
        for i in range(max(len(links), len(rechts))):
            out += links[i:i + 1] + rechts[i:i + 1]
        return out

    def _helden_punkt(self) -> tuple[int, int]:
        seite = str(self.wert("seite"))
        return _linie(*SEITEN[seite], 1)[0] if seite in SEITEN else SPITZE

    def _kaempfen(self) -> None:
        rt.melde("kampf", "Greift an – Truppen absetzen")
        for _ in range(3):                                # all the way down: the top tip is then always in place
            wische(430, 150, 430, 620, ms=300, warte=0.35)
        rt.schlaf(0.6)
        b, t = texte(box=(0, LEISTE[1] - 10, 860, 732))
        k = karten(t)
        if not k["truppen"] and not k["helden"]:
            rt.log(f"KAMPF: keine Karten erkannt – {[x[0] for x in t]}", level="warn", action="kampf")
            rt.beweisbild(b, "kampf_keine_karten")
        cy = (LEISTE[1] + LEISTE[3]) // 2
        for x, n in k["truppen"]:
            tippe(x, cy, streu=2, warte=0.3)
            tippe_viele(self._punkte(min(n, 60)), abstand_ms=60)
        mitte = self._helden_punkt()
        for x in k["helden"]:                             # heroes (and siege) in the middle of the line
            tippe(x, cy, streu=2, warte=0.3)
            tippe(*mitte, streu=6, warte=0.4)
        rt.log(f"KAMPF: {sum(n for _, n in k['truppen'])} Truppen in {len(k['truppen'])} Karten, "
               f"{len(k['helden'])} Helden abgesetzt, {len(k['zauber'])} Zauber-Karten", action="kampf")

        start = time.monotonic()
        faehig = float(self.wert("helden_faehigkeit_s"))
        ausgeloest = faehig <= 0 or not k["helden"]
        zauber_s = float(self.wert("zauber_s"))
        gezaubert = zauber_s < 0 or not k["zauber"]
        schnell = False
        rest_beute, seit = None, time.monotonic()                # end the battle early when no more loot comes
        while time.monotonic() - start < float(self.wert("max_kampf_s")):
            rt.schlaf(3)
            if not gezaubert and time.monotonic() - start >= zauber_s:
                self._zaubern(k["zauber"], cy)
                gezaubert = True
            if not ausgeloest and time.monotonic() - start >= faehig:
                tippe_viele([(x, cy) for x in k["helden"]], abstand_ms=200)
                ausgeloest = True
                rt.log("KAMPF: Helden-Fähigkeiten ausgelöst", level="debug", action="kampf")
            z, t, _ = zustand()
            if z == "ergebnis":
                return
            if not schnell:                               # the speed button (x2–x4) bottom right shows up sometimes
                tempo = next((x for x in t if x[1][0] >= 600 and 400 <= x[1][1] < LEISTE[1] - 10 and
                              re.fullmatch(r"[x×]\s?[2-4]|[2-4]\s?[x×]", x[0].strip().lower())), None)
                if tempo:
                    tippe(*ocr.mitte(tempo), warte=0.5)
                    schnell = True
                    rt.log(f"KAMPF: Tempo {tempo[0]} gedrückt", level="debug", action="kampf")
            jetzt = time.monotonic()
            rb, schaden = _beute_im_kampf(t)
            if rb is not None:
                if rest_beute is None or abs(rb - rest_beute) > 20000:   # loot is flowing (or the last read was wrong)
                    rest_beute, seit = rb, jetzt
                else:
                    still = STILL_S if (schaden or 0) >= 50 else STILL_S_OHNE_STERN
                    if jetzt - start >= STILL_AB_S and jetzt - seit >= still:
                        rt.log(f"KAMPF: seit {jetzt - seit:.0f} s keine Beute mehr (Rest {rb:,}, {schaden}%) – "
                               f"beende nach {jetzt - start:.0f} s".replace(",", "."), action="kampf")
                        break
            rt.melde("kampf", f"Greift an ({time.monotonic() - start:.0f} s)")
        # time is up: end the battle
        for _ in range(3):
            z, t, _ = zustand()
            if z in ("ergebnis", "dorf"):
                return
            ende = ocr.finde(t, "kampf beenden", "end battle", "aufgeben", "surrender")
            if not ende:                                  # OCR sometimes splits "Kampf | beenden" into two words
                ende = next((x for x in t if ocr.mitte(x)[0] < 110 and 560 <= ocr.mitte(x)[1] <= 615 and
                             any(w in ocr.norm(x[0]) for w in ("kampf", "beenden", "aufgeben"))), None)
            if ende:
                tippe(*ocr.mitte(ende), warte=1.5)
                _, t, _ = zustand()
            # "Okay" of the confirm dialog; a short "OK" at the top left is part of a clan name and is ignored
            ok = ocr.finde(t, "okay") or next((x for x in t if ocr.norm(x[0]).strip() == "ok"
                                               and ocr.mitte(x)[1] > 200), None)
            if ok and not ocr.gesperrt(t, nur_kauf=True):
                tippe(*ocr.mitte(ok), warte=3)
            elif not ende:
                rt.schlaf(1.5)

    def _zaubern(self, zauber, cy) -> None:
        """Lightning on air defenses (templates), rage on the own troops (green health bars),
        everything else in front of the troops into the village."""
        sx, sy = SPITZE
        vorne = [(sx + dx, sy + dy) for dy in (150, 220, 290) for dx in (-60, 0, 60)]
        b = bild()
        arten = [(x, n, _zauber_art(b, x, cy)) for x, n in zauber]
        gewirkt = []
        for x, n, art in arten:
            n = min(n, 11)
            if art == "blitz":
                ziele = _luftabwehr(b)
                if ziele:                                      # about 5 lightning spells per air defense, nearest first
                    ziele = [ziele[i // 5 % len(ziele)] for i in range(n)]
                else:
                    ziele = [vorne[i % len(vorne)] for i in range(n)]
            elif art == "wut":
                ziele = [_truppen_mitte(bild()) or vorne[4] for _ in range(n)]
            else:
                ziele = [vorne[i % len(vorne)] for i in range(n)]
            tippe(x, cy, streu=2, warte=0.3)
            for z in ziele:
                tippe(*z, streu=6, warte=0.3)
            gewirkt.append(f"{n} {art}")
        rt.log(f"KAMPF: Zauber gewirkt – {', '.join(gewirkt)}", level="debug", action="kampf")

    def _nach_hause(self) -> None:
        rt.melde("ergebnis", "Kampf vorbei – nach Hause")
        for _ in range(12):
            z, t, b = zustand()
            if z == "ergebnis":
                ziel = ocr.finde(t, "einfordern", "nach hause", "return home", "claim")
                tippe(*(ocr.mitte(ziel) if ziel else K["nach_hause"]), warte=5)
                return
            if z == "dorf":
                return
            rt.schlaf(2)
        rt.log("ERGEBNIS: kein „Nach Hause“ gefunden", level="warn", action="ergebnis")
        rt.beweisbild(b, "ergebnis_unbekannt")


def _beute_im_kampf(t):
    """Remaining loot (gold + elixir, top left y 60–105) and total damage in % (bottom right)."""
    werte = []
    for x in t:
        cx, cy = ocr.mitte(x)
        z = x[0].replace(" ", "").replace(".", "").replace("O", "0").replace("o", "0")
        if cx < 130 and 58 <= cy <= 106 and re.fullmatch(r"\d{1,8}", z):
            werte.append(int(z))
    schaden = None
    for x in t:
        cx, cy = ocr.mitte(x)
        m = re.fullmatch(r"(\d{1,3})\s?%", x[0].strip())
        if m and cx > 740 and 565 <= cy <= 610:
            schaden = int(m.group(1))
    return (sum(werte) if len(werte) == 2 else None), schaden
