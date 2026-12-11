"""Local configuration: config.local.json next to main.py (git-ignored, config.example.json shows the format).

Holds everything that belongs to one machine or one person: the MuMu folder, the game package and the
accounts (one village per MuMu instance). Nothing about a specific player is hard-coded in the bot.
The file is read again whenever it changes, so edits take effect without a restart.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BOT_DIR = Path(__file__).resolve().parents[1]
DATEI = Path(os.environ.get("COC_BOT_CONFIG") or BOT_DIR / "config.local.json")

_cache: dict = {"mtime": None, "daten": {}}


def laden() -> dict:
    """Contents of config.local.json, {} when the file is missing."""
    try:
        mt = DATEI.stat().st_mtime
    except OSError:
        _cache.update(mtime=None, daten={})
        return {}
    if mt != _cache["mtime"]:
        try:
            daten = json.loads(DATEI.read_text(encoding="utf-8-sig"))
        except ValueError as ex:
            raise SystemExit(f"{DATEI.name} ist kein gültiges JSON ({ex}) – bitte die Datei prüfen "
                             f"oder den Installer erneut starten.")
        _cache.update(mtime=mt, daten=daten if isinstance(daten, dict) else {})
    return _cache["daten"]


def wert(pfad: str, default=None):
    """Value by dotted path, e.g. wert('emulator.mumu_path')."""
    d = laden()
    for teil in pfad.split("."):
        if not isinstance(d, dict) or teil not in d:
            return default
        d = d[teil]
    return default if d in (None, "") else d


def konten() -> list[dict]:
    return [k for k in (laden().get("accounts") or []) if isinstance(k, dict) and k.get("id")]


def konto(account: str | None) -> dict:
    """Account entry by id, {} if unknown."""
    return next((k for k in konten() if k["id"] == account), {})


def speichern(daten: dict) -> None:
    """Write config.local.json atomically (used by the first-time setup, e.g. for a newly created instance)."""
    tmp = DATEI.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(DATEI)
    _cache.update(mtime=None, daten={})


def konto_setzen(account: str, emulator: dict) -> None:
    """Store the emulator fields of one account (adds the account if it is missing)."""
    daten = json.loads(json.dumps(laden()))
    konten_ = daten.setdefault("accounts", [])
    k = next((x for x in konten_ if isinstance(x, dict) and x.get("id") == account), None)
    if k is None:
        k = {"id": account, "name": account}
        konten_.append(k)
    k["emulator"] = {**(k.get("emulator") or {}), **emulator}
    speichern(daten)
