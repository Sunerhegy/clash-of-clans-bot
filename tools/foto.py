"""Calibration tool: save the screen of the game instance and print every recognised text with coordinates.

  .venv/Scripts/python.exe -B tools/foto.py [name] [--account ID]   -> runtime/fotos/<name>.png + .txt
Read-only: it never taps and never starts the dashboard.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

HIER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HIER))

import cv2  # noqa: E402

from core import konfig, ocr  # noqa: E402
from core.bild import _foto, _quer, bild_adb  # noqa: E402
from core.geraet import adb_verbinden, geraet  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", default=time.strftime("%H-%M-%S"))
    ap.add_argument("--account", default=(konfig.konten() or [{}])[0].get("id"))
    a = ap.parse_args()
    geraet.einrichten(account=a.account)
    hinweis = geraet.pruefen()
    if hinweis:
        raise SystemExit(hinweis)
    adb_verbinden()
    ziel = HIER / "runtime" / "fotos"
    ziel.mkdir(parents=True, exist_ok=True)
    b = _foto()
    cv2.imwrite(str(ziel / f"{a.name}.png"), b)
    cv2.imwrite(str(ziel / f"{a.name}_adb.png"), _quer(bild_adb()))     # compare: check the rotation
    zeilen = [f"{t[0]!r:40} {t[1]} {t[2]:.2f}" for t in ocr.lese(b)]
    (ziel / f"{a.name}.txt").write_text("\n".join(zeilen), encoding="utf-8")
    print(f"{b.shape[1]}x{b.shape[0]} -> {ziel / a.name}.png")
    print("\n".join(zeilen))


if __name__ == "__main__":
    main()
