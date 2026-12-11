"""Modules: each game task describes itself (settings, metrics, flow nodes) and runs through `laufen(dorf)`.
A new module is a new file plus an entry in alle()."""
from __future__ import annotations

import time

from core.laufzeit import rt


class Modul:
    id = ""
    label = ""
    icon = ""
    description = ""
    settings: list[dict] = []            # fields for the settings schema (key without the module prefix)
    kennzahlen: list[dict] = []          # status metrics
    knoten: list[dict] = []              # flow nodes (mode_loop)
    zaehler: list[str] = []              # daily counters (progress_keys)

    def __init__(self):
        self.naechster = 0.0             # monotonic: earliest time for the next attempt

    def wert(self, key: str, default=None):
        if default is None:
            default = next((s.get("default") for s in self.settings if s["key"] == key), None)
        return rt.wert(f"{self.id}.{key}", default)

    @property
    def an(self) -> bool:
        return bool(self.wert("an"))

    def spaeter(self, minuten: float) -> None:
        self.naechster = time.monotonic() + minuten * 60

    def faellig(self, dorf: dict) -> bool:
        return self.an and time.monotonic() >= self.naechster

    def laufen(self, dorf: dict) -> bool:
        """True = something was done (the village is read again afterwards)."""
        raise NotImplementedError


def alle() -> list[Modul]:
    from modules.upgrade import Upgrade
    from modules.angriff import Angriff
    from modules.nachtdorf import Nachtdorf
    from modules.sammeln import Sammeln
    return [Sammeln(), Upgrade(), Angriff(), Nachtdorf()]                # builder base after the home village tasks
