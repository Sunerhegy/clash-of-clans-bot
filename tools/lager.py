"""Storage fill level (gold/elixir/dark elixir) from the bars at the top right: python -B tools/lager.py [image.png]
The bars fill from the right (icon) to the left; full = the left edge is coloured too."""
import sys

import cv2


def fuellstand(b) -> dict:
    h = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    erg = {}
    for name, y, (lo, hi) in (("gold", 30, (18, 35)), ("elixier", 67, (140, 170))):
        streifen = h[y - 3:y + 4, 652:822]
        treffer = ((streifen[..., 0] >= lo) & (streifen[..., 0] <= hi) & (streifen[..., 1] > 90)).mean(0) > 0.5
        erg[name] = round(float(treffer.mean()), 2)
        erg[name + "_voll"] = bool(treffer[5:60].mean() > 0.8)      # left part has no digits: coloured only when full
    # dark elixir: shorter bar from x~697, very dark violet fill (H~140, S~190, V~30)
    streifen = h[100:107, 702:736]
    treffer = ((streifen[..., 0] >= 120) & (streifen[..., 0] <= 165) & (streifen[..., 1] > 120)).mean(0) > 0.5
    erg["dunkel_voll"] = bool(treffer.mean() > 0.8)
    return erg


def fuellstand_nd(b) -> dict:
    """Builder base: the elixir bar is blue-violet (H~130-137), gold as in the home village."""
    h = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    erg = {}
    for name, y, (lo, hi) in (("gold", 30, (18, 35)), ("elixier", 67, (122, 142))):
        streifen = h[y - 3:y + 4, 652:822]
        treffer = ((streifen[..., 0] >= lo) & (streifen[..., 0] <= hi) & (streifen[..., 1] > 90)).mean(0) > 0.5
        erg[name] = round(float(treffer.mean()), 2)
        erg[name + "_voll"] = bool(treffer[5:60].mean() > 0.8)
    return erg


if __name__ == "__main__":
    if len(sys.argv) > 1:
        b = cv2.imread(sys.argv[1])
    else:
        sys.path.insert(0, ".")
        from core.bild import bild
        from core.geraet import adb_verbinden, geraet
        from core import konfig
        geraet.einrichten(account=(konfig.konten() or [{}])[0].get("id"))
        adb_verbinden()
        b = bild()
    print(fuellstand(b))
