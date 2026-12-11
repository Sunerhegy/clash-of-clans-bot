"""Village: recognise the screen, find the way back to the home village (self-healing), read resources and builders.

Coordinates are for 860x732. Screens are recognised mainly by their text (OCR), so small UI shifts do not break
anything: "Kampf" bottom left, "Bauen" bottom right with the builder counter above it, the build menu as a panel
on the right.
"""
from __future__ import annotations

import time

from core import ocr
from core.bild import bild
from core.geraet import sicherstellen, spiel_beenden, tippe, zurueck
from core.laufzeit import rt

K = {
    "bauarbeiter": (790, 680),          # hammer "Bauen" bottom right -> panel "Gebäude und Helden"
    "bauarbeiter_ziffern": (735, 590, 800, 625),    # "6/6" above the build button (free/total)
    "menue_ziffern": (505, 680, 590, 720),          # the same inside the open build menu
    "angreifen": (60, 680),             # big "Kampf" button bottom left
    "weiter": (795, 575),               # "Weiter" (next opponent) during the search
    "nach_hause": (430, 596),           # result screen
    "ressourcen": (560, 0, 860, 200),   # top right: gold, elixir, dark elixir, gems
    "beute": (0, 50, 260, 200),         # search: available loot top left
    "weg": (175, 10),                   # neutral tap (closes menus)
    "menue_x": (838, 24),               # red X of the build panel
}


def texte(b=None, box=None):
    b = bild() if b is None else b
    return b, ocr.lese(b, box)


def zustand(b=None) -> tuple[str, list, object]:
    """('dorf'|'fenster'|'suche'|'kampf'|'ergebnis'|'beenden_dialog'|'laden'|'nutzer_noetig'|'unbekannt'|…,
    texts, image)."""
    b, t = texte(b)
    if ocr.hat(t, "wie alt bist du", "how old are you", "geburtsdatum", "supercell id"):
        return "nutzer_noetig", t, b                     # personal data or sign-in: only the user does that
    if _werbung(t):
        return "mumu_werbung", t, b                    # MuMu ad bar over the game: only the small X
    if ocr.hat(t, "wartungsarbeiten", "maintenance break", "wartungspause"):
        return "wartung", t, b                         # server maintenance: wait
    if ocr.hat(t, "anderes gerät", "anderesgerät", "another device", "anotherdevice"):
        return "handy", t, b                           # the village is open on another device: never tap "Reload"
    if ocr.hat(t, "verbindung verloren", "connection lost", "erneutversuchen", "erneut versuchen"):
        return "verbindung", t, b                      # connection lost: "Try again"
    if ocr.hat(t, "nicht angegriffen", "nichtangegriffen", "cannot be attacked", "cantbeattacked"):
        return "kein_angriff", t, b                    # server notice "village cannot be attacked" + "Nach Hause"
    if ocr.hat(t, "nach hause", "zurück nach hause", "return home", "einfordern") or \
            (ocr.hat(t, "sieg", "niederlage", "victory", "defeat") and ocr.hat(t, "du erhältst", "eingesetzte truppen")):
        return "ergebnis", t, b
    if ocr.hat(t, "kampf beginnt", "kampfbeginnt", "kampf endet", "kampfendet") and ocr.hat(t, "verteidiger", "angreifer"):
        return "kampf", t, b                           # builder base battle (preparation or running): let it run out
    if ocr.hat(t, "spiel verlassen", "spiel beenden", "beenden?", "verlassen bestatigen", "verlassenbestatigen",
               "wirklich verlassen", "wirklichverlassen"):
        return "beenden_dialog", t, b
    if ocr.hat(t, "verfügbare beute", "verfügbare", "verfugbare", "available loot") or (ocr.hat(t, "weiter", "next") and ocr.hat(t, "beute")):
        return "suche", t, b
    if ocr.hat(t, "kampf beenden", "end battle", "aufgeben", "surrender"):
        return "kampf", t, b
    if ocr.hat(t, "spielneuladen", "spiel neu laden", "jemandda", "jemand da"):
        return "neu_laden", t, b                       # idle notice "Anyone there?"
    if len(t) <= 6 and ocr.hat(t, "weiter", "continue") and ocr.hat(t, "erz", "ore"):
        return "erz_weiter", t, b                      # chest shows ore rewards + "Weiter"
    if len(t) <= 8 and ocr.hat(t, "weiter", "continue") and \
            ocr.hat(t, "temporaren lager", "temporären lager", "temporarenlager", "gegenstand wurde", "temporary storage"):
        return "erz_weiter", t, b                      # item moved to the temporary storage + "Weiter"
    if len(t) <= 2 and not ocr.hat(t, "laden", "loading", "supercell"):
        return "truhe", t, b                           # chest room without text (several chests in a row)
    if len(t) <= 4 and not ocr.hat(t, "weiter", "continue") and ocr.hat(t, "gewöhnlich", "selten", "episch", "legendär", "tippe!", "common", "rare", "epic"):
        return "truhe", t, b                           # chest after a battle: tap until it opens
    if ocr.hat(t, "bewerten", "rate clash", "bewerte") and ocr.hat(t, "später", "not now", "nie", "never"):
        return "bewertung", t, b                       # store rating prompt: "Never" (rate nothing)
    if ocr.hat(t, "okay") and ocr.hat(t, "dankeschön", "dankeschon", "geliefert", "delivered", "thank you"):
        return "info_ok", t, b                         # "items delivered – a thank you" + OKAY
    if ocr.hat(t, "kampf finden", "mehrspieler", "find a match", "multiplayer"):
        return "kampf_menue", t, b                     # the Back key closes it
    if ocr.hat(t, "kampf", "angreifen", "attack") and ocr.hat(t, "bauen", "build") and _ressourcen_sichtbar(t):
        if rotes_x(b, (430, 90, 860, 260)):
            return "fenster", t, b                      # ad/army/info window over the village (red X)
        return "dorf", t, b
    if ocr.hat(t, "laden", "loading", "supercell") and len(t) < 6:
        return "laden", t, b
    return "unbekannt", t, b


def _werbung(t) -> tuple[int, int] | None:
    """MuMu bar "Werbung entfernen [x]" top right (OCR reads it as 'Werbung ertfemen', 'Werburge' + 'entfe'):
    (right edge of the text, centre y). The X sits 17 px to the right of it."""
    teile = [x for x in t if 560 <= x[1][0] <= 780 and 140 <= x[1][1] <= 240
             and any(w in ocr.norm(x[0]).replace(" ", "") for w in ("werbu", "entfe", "ertfe", "entfernen"))]
    if not teile:
        return None
    r = max(teile, key=lambda x: x[1][2])
    return r[1][2], (r[1][1] + r[1][3]) // 2


def _ressourcen_sichtbar(t) -> bool:
    x1, y1, x2, y2 = K["ressourcen"]
    zahlen = [x for x in t if x[1][0] >= x1 and x[1][1] <= y2 and ocr.zahl(x[0]) is not None]
    return len(zahlen) >= 2


def ins_dorf(versuche: int = 6) -> bool:
    """Self-healing back to the home village: result -> home, dialogs -> Back, else reopen the game."""
    for i in range(versuche):
        rt.sicherer_punkt()
        z, t, b = zustand()
        if z == "dorf":
            return True
        rt.log(f"Zurück ins Dorf {i + 1}/{versuche}: Bildschirm '{z}' – {[x[0] for x in t[:6]]}", level="debug",
               action="heilung")
        if z == "ergebnis":
            ziel = ocr.finde(t, "einfordern", "nach hause", "return home", "claim")
            tippe(*(ocr.mitte(ziel) if ziel else K["nach_hause"]), warte=4)
        elif z == "kein_angriff":
            ziel = ocr.finde(t, "hause", "home") or ocr.finde(t, "nach")
            if ziel:
                tippe(*ocr.mitte(ziel), warte=4)
            else:
                zurueck(2.0)
            continue
        elif z == "beenden_dialog":
            ziel = ocr.finde(t, "abbrechen", "nein", "cancel")
            tippe(*ocr.mitte(ziel), warte=1) if ziel else tippe(*K["weg"], warte=1)
        elif z == "mumu_werbung":
            # Small X right of "Werbung entfernen" (never the ad itself: that opens an app store)
            w = _werbung(t)
            tippe(w[0] + 17, w[1], streu=1, warte=1.5)
            continue
        elif z == "laden":
            rt.schlaf(5)
        elif z == "wartung":
            rt.melde("heilung", "Wartungspause des Spiels – wartet 2 min", status="waiting")
            rt.log("Wartungspause des Spiels – wartet 2 min", action="heilung")
            rt.schlaf(120)
            spiel_beenden()                  # the maintenance screen does not refresh: reopen the game
            rt.schlaf(3)
            sicherstellen()
            rt.schlaf(15)
            continue
        elif z == "handy":
            # The village is open on another device. Wait first; tapping "Reload" at once would kick that device out.
            minuten = float(rt.wert("allgemein.handy_pause_min", 30))
            rt.log(f"Anderes Gerät angemeldet – Pause {minuten:.0f} min", action="handy")
            rt.warte(minuten * 60, "handy_pause", f"Anderes Gerät angemeldet – Pause {minuten:.0f} min")
            ziel = ocr.finde(zustand()[1], "neu laden", "neuladen", "erneut", "reload")
            if ziel:
                tippe(*ocr.mitte(ziel), warte=8)
            continue
        elif z == "verbindung":
            ziel = ocr.finde(t, "erneutversuchen", "erneut versuchen", "try again", "retry")
            tippe(*(ocr.mitte(ziel) if ziel else (250, 418)), warte=6)
            continue
        elif z == "neu_laden":
            ziel = ocr.finde(t, "spielneuladen", "spiel neu laden")
            tippe(*(ocr.mitte(ziel) if ziel else (290, 418)), warte=10)
            continue
        elif z == "truhe":
            for _ in range(20):
                tippe(428, 390, warte=1.2)
                if zustand()[0] != "truhe":
                    break
            continue                         # does not count as a failed attempt (no restart because of a chest)
        elif z == "erz_weiter":
            for _ in range(10):              # several rewards in a row: each "Weiter" shows the next one
                w = ocr.finde(t, "weiter", "continue")
                tippe(*(ocr.mitte(w) if w else (428, 390)), warte=1.5)
                z, t, b = zustand()
                if z == "truhe":
                    tippe(428, 390, warte=1.2)
                    z, t, b = zustand()
                if z != "erz_weiter":
                    break
            continue
        elif z == "bewertung":
            ziel = next((x for x in t if x[0].strip().lower() in ("nie", "never")), None) or \
                next((x for x in t if x[0].strip().lower() in ("später", "spater", "not now")), None)
            tippe(*ocr.mitte(ziel), warte=1.0) if ziel else zurueck(1.0)
        elif z == "info_ok":
            for _ in range(20):                      # several gifts in a row, each OKAY shows the next one
                ok = ocr.finde(t, "okay")
                if not ok or ocr.gesperrt(t, nur_kauf=True):
                    zurueck(1.0)
                    break
                tippe(*ocr.mitte(ok), warte=2.0)
                z, t, b = zustand()
                if z != "info_ok":
                    break
            continue
        elif z in ("suche", "kampf"):
            # Normally this belongs to the attack module. After a restart in the middle of a search the bot would
            # hang here: then "Kampf beenden" (+ "Okay"). Nothing is deployed during the search, so it costs nothing.
            ende = ocr.finde(t, "kampf beenden", "kampfbeenden", "end battle")
            if not ende and ocr.hat(t, "aufgeben", "surrender", "kampf endet", "kampfendet", "battle ends", "battleends",
                                    "kampf beginnt", "kampfbeginnt"):
                # Restart in the middle of a battle: troops are already out, let the battle run out
                for _ in range(20):
                    rt.schlaf(10)
                    if zustand()[0] not in ("suche", "kampf"):
                        break
                continue
            if not ende:
                return False
            tippe(*ocr.mitte(ende), warte=1.5)
            _, t2, _ = zustand()
            ok = ocr.finde(t2, "okay")
            if ok and not ocr.gesperrt(t2, nur_kauf=True):
                tippe(*ocr.mitte(ok), warte=3)
            continue
        elif ocr.hat(t, "gebäude und helden", "buildings and heroes"):
            x = rotes_x(b, (700, 90, 860, 180))          # an open confirm dialog first
            tippe(*(x or K["menue_x"]), warte=1.0)
        else:
            x = rotes_x(b, (430, 0, 860, 260))
            weiter = ocr.finde(t, "weiter", "tippe", "einfordern", "continue", "tap")
            if x:
                tippe(*x, warte=1.0)
            elif weiter and not ocr.gesperrt([weiter]):
                tippe(*ocr.mitte(weiter), warte=1.5)
            elif i < 3 and len(t) <= 6:      # reward or chest: a tap opens or closes it
                tippe(430, 330, warte=1.5)
            else:
                zurueck(1.2)
        if i == versuche - 2:                # second to last attempt: reopen the game
            spiel_beenden()
            rt.schlaf(3)
            sicherstellen()
            rt.schlaf(10)
    return zustand()[0] == "dorf"


def rotes_x(b, box) -> tuple[int, int] | None:
    """Centre of a red close button (X) inside box, or None."""
    import cv2
    import numpy as np
    x1, y1, x2, y2 = box
    hsv = cv2.cvtColor(b[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 140) & (hsv[..., 2] > 140)
    n, _, st, mi = cv2.connectedComponentsWithStats(m.astype(np.uint8))

    def weisses_kreuz(i) -> bool:                       # centre of the red square holds a white "X"
        l, o, w, h = st[i, 0], st[i, 1], st[i, 2], st[i, 3]
        innen = hsv[o + h // 4:o + 3 * h // 4, l + w // 4:l + 3 * w // 4]
        if innen.size == 0:
            return False
        weiss = (innen[..., 1] < 60) & (innen[..., 2] > 200)
        return 0.12 <= float(weiss.mean()) <= 0.7

    beste = [i for i in range(1, n) if 250 <= st[i, cv2.CC_STAT_AREA] <= 2500
             and 22 <= st[i, cv2.CC_STAT_WIDTH] <= 60
             and 0.75 <= st[i, cv2.CC_STAT_WIDTH] / max(1, st[i, cv2.CC_STAT_HEIGHT]) <= 1.33 and weisses_kreuz(i)]
    if not beste:
        return None
    i = max(beste, key=lambda i: st[i, cv2.CC_STAT_AREA])
    return int(mi[i][0]) + x1, int(mi[i][1]) + y1


def lager_max(y: int, mind: int = 1_000_000) -> int | None:
    """Capacity of a storage: a tap on the counter in row y shows "Max.: 6 500 000" (number in the same or the next
    text). The bar looks full at about 96 %, so only the number counts as "full"."""
    tippe(760, y, warte=0)
    time.sleep(1.2)
    _, t = texte()
    m = None
    for i, x in enumerate(t):
        if "max" in ocr.norm(x[0]) and x[1][1] < 200:
            for s in (x[0].split(":")[-1], *(z[0] for z in t[i + 1:i + 3])):
                z = ocr.zahl(s.replace(" ", "").replace(".", ""))
                if z and z >= mind:
                    m = z
                    break
            break
    tippe(175, 10, streu=1, warte=0)                  # close the hint again
    time.sleep(0.5)
    return m


def ressourcen(t) -> dict:
    """Gold / elixir / dark elixir from the village screen (numbers top right, top to bottom)."""
    x1, y1, x2, y2 = K["ressourcen"]
    zahlen = sorted(((x[1][1], ocr.zahl(x[0])) for x in t
                     if x[1][0] >= x1 and x[1][3] <= y2 and ocr.zahl(x[0]) is not None and "/" not in x[0]),
                    key=lambda z: z[0])
    # Assign by fixed row, not by order: if one number is missing, the rest would otherwise move up a row.
    zeilen = {"gold": (10, 48), "elixier": (48, 86), "dunkles_elixier": (86, 122)}
    out = {}
    for y, wert in zahlen:
        for n, (a, e) in zeilen.items():
            if a <= y < e and n not in out:
                out[n] = wert
    return out


def bauarbeiter(t, box: str = "bauarbeiter_ziffern") -> tuple[int, int] | None:
    """(free, total) from '6/6' above the build button (box='menue_ziffern': inside the open menu)."""
    x1, y1, x2, y2 = K[box]
    for x in t:
        if x1 - 15 <= x[1][0] <= x2 and y1 - 10 <= x[1][1] and x[1][3] <= y2 + 10:
            br = ocr.bruch(x[0])
            if br and br[1] <= 10:
                return br
    return None


def dorf_melden(t) -> dict:
    r = ressourcen(t)
    ba = bauarbeiter(t)
    kz = {k: v for k, v in r.items()}
    if ba:
        kz["bauarbeiter"] = f"{ba[0]}/{ba[1]}"
    rt.kennzahl(**kz)
    return {**r, "bauarbeiter_frei": ba[0] if ba else None}
