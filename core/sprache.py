"""Game language. The bot reads German texts, so the game has to run in German.

erkennen() looks at the village screen: German words ("Kampf", "Bauen") against English ones ("Attack", "Builder").
umstellen() first sets the Android language of an instance the bot created and restarts the game (a game that
follows the device language is then German); otherwise it asks the user to switch the language in the game.
"""
from __future__ import annotations

from core import konfig, ocr
from core.laufzeit import rt

DEUTSCH = ("kampf", "bauen", "angreifen", "einstellungen", "verbessern", "weiter")
ENGLISCH = ("attack", "build", "builder", "settings", "upgrade", "next", "shop")


def erkennen(t) -> str | None:
    """'de', 'en' or None (not enough text)."""
    worte = " ".join(ocr.norm(x[0]) for x in t).split()
    de = sum(w in DEUTSCH for w in worte)
    en = sum(w in ENGLISCH and w != "shop" for w in worte)
    if de == 0 and en >= 2:
        return "en"
    if de >= 1:
        return "de"
    return None


def umstellen(account: str) -> bool:
    """True if the bot changed something and the game should be checked again."""
    from core import einrichtung
    from core.geraet import spiel_beenden, spiel_starten
    eigen = bool((konfig.konto(account).get("emulator") or {}).get("angelegt"))
    if eigen and not einrichtung.android_sprache().lower().startswith("de"):
        einrichtung.sprache(account)
        spiel_beenden()
        spiel_starten()
        rt.schlaf(30)
        return True
    rt.log("Das Spiel ist nicht auf Deutsch", level="warn", action="sprache")
    einrichtung._fragen("Das Spiel läuft nicht auf Deutsch. Bitte im Spiel die Einstellungen öffnen (Zahnrad) und "
                        "unter Language „Deutsch“ wählen. Danach auf Weiter tippen.", ["Weiter"])
    return True
