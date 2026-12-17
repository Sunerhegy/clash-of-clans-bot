"""Plan a builder base attack from one screenshot: where is the Builder Hall, which side is closest, where to deploy.

The base is a diamond on the screen (slope 3:4). The game draws a red line around the no-deploy zone. For every side
rays run from outside to the base; where they meet the red line, the deploy point sits just outside it.
Pure image functions, no taps, so every step can be tested with saved screenshots."""
from __future__ import annotations

import cv2
import numpy as np

# side -> (outward normal, direction along the side), screen coordinates with y pointing down
SEITEN = {45: ((0.6, 0.8), (0.8, -0.6)), 135: ((-0.6, 0.8), (0.8, 0.6)),
          225: ((-0.6, -0.8), (0.8, -0.6)), 315: ((0.6, -0.8), (0.8, 0.6))}
NAMEN = {45: "unten rechts", 135: "unten links", 225: "oben links", 315: "oben rechts"}
# never tap here: end battle / magic items, damage panel, speed button, player names, timer
TABU = [(0, 535, 140, 625), (110, 530, 470, 605), (685, 555, 860, 625), (780, 460, 860, 540),
        (0, 0, 190, 70), (630, 0, 860, 70), (370, 0, 490, 60)]


def meisterhuette(b) -> tuple[int, int] | None:
    """Centre of the Builder Hall: the densest spot of orange roof tiles."""
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (11, 190, 170), (23, 255, 255))
    m[:70], m[625:] = 0, 0
    m = (cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0).astype(np.float32)
    # roof, sign and walls split the tiles into patches: take the 120x120 window with the most orange
    summe = cv2.boxFilter(m, -1, (121, 121), normalize=False, borderType=cv2.BORDER_CONSTANT)
    _, meist, _, (x, y) = cv2.minMaxLoc(summe)
    if meist < 1000:
        return None
    ys, xs = np.nonzero(m[max(0, y - 60):y + 61, max(0, x - 60):x + 61])
    return int(xs.mean()) + max(0, x - 60), int(ys.mean()) + max(0, y - 60)


def frei(x: float, y: float) -> bool:
    return 8 <= x < 852 and 65 <= y < 622 and not any(x1 < x < x2 and y1 < y < y2 for x1, y1, x2, y2 in TABU)


def rote_linie(b):
    """Mask of the thin red border line: redder than its surroundings and running along one of the two diagonals."""
    f = b.astype(np.float32)
    d = cv2.GaussianBlur(f[..., 2] - np.maximum(f[..., 1], f[..., 0]), (3, 3), 0)
    grund = cv2.medianBlur(np.clip(d + 128, 0, 255).astype(np.uint8), 15).astype(np.float32) - 128
    m = ((d - grund) > 12).astype(np.uint8)
    m[632:] = 0
    m = cv2.dilate(m, np.ones((2, 2), np.uint8))
    aus = np.zeros_like(m)
    for vz in (1, -1):                                  # keep only strokes of at least 28 px in diagonal direction
        k = np.zeros((19, 25), np.uint8)
        cv2.line(k, (0, 0 if vz > 0 else 18), (24, 18 if vz > 0 else 0), 1, 1)
        aus |= cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    return aus


def strahlen(linie, w: int, ziel: tuple[int, int], abstand: int = 13) -> list[tuple[int, int, int, float]]:
    """Walk from outside towards the base on parallel rays; the first red line hit is the border there.
    Returns (x, y, offset along the side, distance from the line to the target)."""
    (nx, ny), (dx, dy) = SEITEN[w]
    h, br = linie.shape
    aus = []
    for s in range(-320, 321, 8):
        ox, oy = ziel[0] + s * dx, ziel[1] + s * dy
        for r in range(620, 30, -1):
            x, y = int(ox + r * nx), int(oy + r * ny)
            if not (0 <= x < br and 0 <= y < h):
                continue
            if linie[y, x]:
                px, py = ox + (r + abstand) * nx, oy + (r + abstand) * ny
                if frei(px, py):
                    aus.append((int(px), int(py), s, float(r)))
                break
    if len(aus) < 8:
        return aus
    weit = float(np.median([a[3] for a in aus]))        # gaps in the line let a ray run into the base: drop those
    return [a for a in aus if a[3] > weit - 50]


def plan(b, huette: tuple[int, int] | None = None, vorher=None, sperre: tuple = ()) -> dict | None:
    """Best side and its deploy points, ordered from the Builder Hall outwards. `sperre`: sides refused before.
    `vorher`: screenshot without the zone (stage 2 hides it); only a line that is new counts, reddish walls do not."""
    linie = rote_linie(b)
    if vorher is not None:
        linie &= 1 - cv2.dilate(rote_linie(vorher), np.ones((5, 5), np.uint8))
    mh = huette or meisterhuette(b)                     # the hall turns dark for a moment after a tap on it
    ziel = mh or (430, 330)
    wahl = []
    for w in SEITEN:
        pkt = strahlen(linie, w, ziel)
        nah = [q for q in pkt if abs(q[2]) <= 130]
        if w in sperre or len(pkt) < 12 or len(nah) < 8:     # off the screen or covered by buttons
            continue
        weg = float(np.mean([q[3] for q in nah]))
        luecke = min(abs(q[2]) for q in pkt)
        wahl.append((weg + luecke, w, sorted(pkt, key=lambda q: abs(q[2])), weg))
    if not wahl:
        return None
    wahl.sort(key=lambda z: z[0])
    _, w, pkt, weg = wahl[0]
    return {"seite": w, "huette": mh, "weg": int(weg), "punkte": pkt,
            "reihenfolge": [(z[1], int(z[0])) for z in wahl]}


def stelle(pkt: list, versatz: int) -> tuple[int, int]:
    """Point of the line closest to the wanted offset from the spot in front of the Builder Hall."""
    q = min(pkt, key=lambda z: abs(z[2] - versatz))
    return q[0], q[1]
