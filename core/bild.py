"""Screenshots: straight from the MuMu renderer (external_renderer_ipc.dll, about 60 ms, hardly any CPU),
with `adb screencap` as fallback (about 1 s). Frames go to the dashboard as a throttled live image (every 2 s, 540 px).
The image is always landscape (860x732): the game runs in landscape.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time

import cv2
import numpy as np

from core.geraet import adb, geraet
from core.laufzeit import rt

_lock = threading.Lock()
_nemu = None
_letztes_live = 0.0
LETZTES_BILD = [time.monotonic()]


class _Nemu:
    def __init__(self):
        dll = os.path.join(geraet.mumu, "nx_main", "sdk", "external_renderer_ipc.dll")
        if not os.path.exists(dll):
            dll = os.path.join(geraet.mumu, "shell", "sdk", "external_renderer_ipc.dll")
        self.lib = ctypes.CDLL(dll)
        self.lib.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
        self.h = self.lib.nemu_connect(geraet.mumu, geraet.instanz)
        if not self.h:
            raise RuntimeError("nemu_connect failed")
        self.bw, self.bh = ctypes.c_int(0), ctypes.c_int(0)
        self.lib.nemu_capture_display(self.h, 0, 0, ctypes.byref(self.bw), ctypes.byref(self.bh), None)
        self.n = self.bw.value * self.bh.value * 4
        if self.n <= 0:
            raise RuntimeError("nemu: image size 0")
        self.buf = (ctypes.c_ubyte * self.n)()

    def foto(self):
        r = self.lib.nemu_capture_display(self.h, 0, self.n, ctypes.byref(self.bw), ctypes.byref(self.bh), self.buf)
        if r != 0:
            raise RuntimeError(f"nemu_capture_display={r}")
        a = np.frombuffer(self.buf, np.uint8).reshape(self.bh.value, self.bw.value, 4)
        return cv2.cvtColor(a[::-1], cv2.COLOR_RGBA2BGR)              # MuMu delivers the frame upside down


def _quer(b):
    return cv2.rotate(b, cv2.ROTATE_90_COUNTERCLOCKWISE) if b.shape[0] > b.shape[1] else b


def bild_adb():
    roh = adb("exec-out", "screencap", "-p", binaer=True)
    b = cv2.imdecode(np.frombuffer(roh, np.uint8), cv2.IMREAD_COLOR)
    if b is None:
        raise RuntimeError("Screenshot leer – läuft die MuMu-Instanz?")
    return b


def _foto():
    global _nemu
    with _lock:
        try:
            if _nemu is None:
                _nemu = _Nemu()
            return _quer(_nemu.foto())
        except Exception as e:
            if _nemu is not None:
                rt.log(f"Schnellbild nicht verfügbar ({e}) – nutze adb", level="debug")
            _nemu = None
    return _quer(bild_adb())


def _live(b) -> None:
    global _letztes_live
    if rt.link is None or time.monotonic() - _letztes_live < 2.0:
        return
    _letztes_live = time.monotonic()
    try:
        rt.link.screenshot(rt.jpeg(b, 540, 60), force=True)
    except Exception:
        pass


def bild():
    """Full frame 860x732 (BGR). Checks for Stop first and sends the live image."""
    rt.pruefe()
    LETZTES_BILD[0] = time.monotonic()
    b = _foto()
    _live(b)
    return b


def _live_schleife() -> None:
    while True:
        time.sleep(1.0)
        if rt.link is None or rt.link.stop_requested or time.monotonic() - _letztes_live < 2.5:
            continue
        try:
            _live(_foto())
        except Exception:
            time.sleep(5)


def live_starten() -> None:
    threading.Thread(target=_live_schleife, daemon=True, name="livebild").start()


# ---------------------------------------------------------------------- colour
def farbe_nah(b, x: int, y: int, bgr_hex: int, toleranz: int = 20) -> bool:
    """Pixel (x, y) is close to colour 0xRRGGBB."""
    h, w = b.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        return False
    r, g, bl = (bgr_hex >> 16) & 255, (bgr_hex >> 8) & 255, bgr_hex & 255
    p = b[y, x].astype(int)
    return abs(p[2] - r) <= toleranz and abs(p[1] - g) <= toleranz and abs(p[0] - bl) <= toleranz


def rot_anteil(b, x1, y1, x2, y2) -> float:
    """Share of strong red pixels (red costs = not affordable)."""
    t = b[max(0, y1):y2, max(0, x1):x2]
    if t.size == 0:
        return 0.0
    hsv = cv2.cvtColor(t, cv2.COLOR_BGR2HSV)
    m = (((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 120) & (hsv[..., 2] > 120))
    return float(m.mean())


def gruen_anteil(b, x1, y1, x2, y2) -> float:
    t = b[max(0, y1):y2, max(0, x1):x2]
    if t.size == 0:
        return 0.0
    hsv = cv2.cvtColor(t, cv2.COLOR_BGR2HSV)
    m = (hsv[..., 0] > 35) & (hsv[..., 0] < 85) & (hsv[..., 1] > 110) & (hsv[..., 2] > 110)
    return float(m.mean())
