"""Text recognition (RapidOCR, CPU only, 2 threads) and the hard-coded spending lock words.

Texts are tuples (text, (x1, y1, x2, y2), confidence) in image coordinates.
"""
from __future__ import annotations

import re
import threading
import unicodedata

_ocr = None
_lock = threading.Lock()


def _engine():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR(intra_op_num_threads=2)       # little CPU, leaves room for other bots and the emulator
    return _ocr


def lese(b, box: tuple[int, int, int, int] | None = None, min_conf: float = 0.5) -> list[tuple]:
    """All texts in the image (or in the crop box=(x1, y1, x2, y2))."""
    ox = oy = 0
    if box is not None:
        x1, y1, x2, y2 = box
        b = b[max(0, y1):y2, max(0, x1):x2]
        ox, oy = max(0, x1), max(0, y1)
    if b is None or b.size == 0:
        return []
    with _lock:
        # No rotation classifier: it turned numbers upside down ("191 936" -> "956161").
        erg, _ = _engine()(b, use_cls=False)
    out = []
    for pts, text, conf in erg or []:
        if float(conf) < min_conf:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        out.append((str(text), (int(min(xs)) + ox, int(min(ys)) + oy, int(max(xs)) + ox, int(max(ys)) + oy),
                    float(conf)))
    return out


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def finde(texte, *woerter) -> tuple | None:
    """First text that contains one of the words (case and umlaut dots ignored)."""
    ws = [norm(w) for w in woerter]
    for t in texte:
        n = norm(t[0])
        if any(w in n for w in ws):
            return t
    return None


def hat(texte, *woerter) -> bool:
    return finde(texte, *woerter) is not None


def mitte(t) -> tuple[int, int]:
    x1, y1, x2, y2 = t[1]
    return (x1 + x2) // 2, (y1 + y2) // 2


def zahl(text: str) -> int | None:
    """'1 234 567' / '1.234.567' / '1,2M' -> int. None when there is no number."""
    s = text.replace("O", "0").replace("o", "0").replace(" ", "").replace(" ", "").replace(" ", "")
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([kKmM])\b", s)
    if m:
        f = float(m.group(1).replace(",", "."))
        return int(f * (1000 if m.group(2) in "kK" else 1_000_000))
    ziffern = re.sub(r"[^\d]", "", s)
    return int(ziffern) if ziffern else None


def bruch(text: str) -> tuple[int, int] | None:
    """'2/5' -> (2, 5)."""
    m = re.search(r"(\d+)\s*/\s*(\d+)", text.replace("O", "0"))
    return (int(m.group(1)), int(m.group(2))) if m else None


# ---------------------------------------------------------------------- safety (hard-coded, no setting)
# KAUF: screens with these words could spend gems or real money. The bot never taps a confirm button there,
# it only closes the window (X / Back).
KAUF = [re.compile(p) for p in (
    r"edelstein", r"juwel", r"\bgems?\b", r"kaufen", r"€", r"\beur\b", r"angebot",
    r"fehlende", r"auff(u|ue)ll", r"beschleunig", r"sofort fertig", r"jetzt fertig", r"fertigstellen",
)]
# MAGIE: magic items and the Gold Pass. They also appear in normal dialogs (for example a blue
# "Confirm – Hammer of Building" button next to the cost button), so a button near them is never tapped.
MAGIE = [re.compile(p) for p in (
    r"gold ?pass", r"magische", r"\bbuch\b", r"hammer", r"trank", r"\bshop\b",
)]
SPERRWOERTER = KAUF + MAGIE


def gesperrt(texte, nur_kauf: bool = False) -> str | None:
    """Text that contains a lock word, or None. nur_kauf: check only the gem/money words."""
    muster = KAUF if nur_kauf else SPERRWOERTER
    for t in texte:
        n = norm(t[0])
        if any(p.search(n) for p in muster):
            return t[0]
    return None


def magisch(text: str) -> bool:
    n = norm(text)
    return any(p.search(n) for p in MAGIE + KAUF)
