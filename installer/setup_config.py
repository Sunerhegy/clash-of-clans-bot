"""Interactive first-time setup: writes config.local.json with the MuMu folder, the game app and the villages.

  python -B installer/setup_config.py --bot-dir <bot> --mumu <MuMu folder>

For each village: pick the MuMu instance from a list (instances with the game are marked) or "n" for a new one,
which the bot creates on its first start together with the game install. The game app is detected among the
installed apps; if that is not possible, the official package name is used. An existing config.local.json is
never overwritten.
The account files in the vault are written afterwards by main.py --publish.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STANDARD_PAKET = "com.supercell.clashofclans"


def frage(de: str, en: str, standard: str = "") -> str:
    print(f"  {de}\n  {en}")
    try:
        antwort = input(f"  [{standard}] " if standard else "  > ").strip()
    except EOFError:
        antwort = ""
    return antwort or standard


def exe(mumu: str, name: str) -> str | None:
    for teil in ("nx_main", "shell"):
        p = Path(mumu) / teil / name
        if p.is_file():
            return str(p)
    return None


def instanzen(mumu: str) -> list[dict]:
    """All MuMu instances (index, name, running), [] if the manager is missing."""
    manager = exe(mumu, "MuMuManager.exe") if mumu else None
    if not manager:
        return []
    try:
        out = subprocess.run([manager, "info", "-v", "all"], capture_output=True, timeout=30,
                             creationflags=NOWIN).stdout.decode("utf-8", errors="ignore")
        daten = json.loads(out or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    liste = [daten] if "index" in daten else [v for v in daten.values() if isinstance(v, dict)]
    return sorted(({"index": int(v["index"]), "name": str(v.get("name") or ""),
                    "laeuft": bool(v.get("is_android_started"))} for v in liste if "index" in v),
                  key=lambda v: v["index"])


def instanz_waehlen(liste: list[dict], standard: str) -> int | None:
    """Instance number, or None = the bot creates a new instance on its first start."""
    if liste:
        print("\n  MuMu-Instanzen / MuMu instances:")
        for v in liste:
            zustand = "läuft / running" if v["laeuft"] else "aus / off"
            spiel = ", Spiel installiert / game installed" if v.get("spiel") else ""
            print(f"   {v['index']:2}. {v['name'] or '-'}  ({zustand}{spiel})")
    print("    n. neue Instanz - der Bot legt sie beim ersten Start an und installiert das Spiel")
    print("       new instance - the bot creates it on the first start and installs the game")
    while True:
        wahl = frage("Nummer der Instanz oder n", "Instance number or n", standard).lower()
        if wahl in ("n", "neu", "new"):
            return None
        if wahl.isdigit() and (not liste or int(wahl) in {v["index"] for v in liste}):
            return int(wahl)
        print("  Bitte eine Nummer aus der Liste oder n. / Please pick a number from the list or n.")


def pakete_lesen(adb: str | None, ziel: str, nutzer: int) -> list[str]:
    """Third-party packages installed for this Android user ([] if the instance is off)."""
    if not adb:
        return []
    try:
        subprocess.run([adb, "connect", ziel], capture_output=True, timeout=15, creationflags=NOWIN)
        out = subprocess.run([adb, "-s", ziel, "shell", "pm", "list", "packages", "-3", "--user", str(nutzer)],
                             capture_output=True, text=True, timeout=20, creationflags=NOWIN).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return sorted(z.split(":", 1)[1].strip() for z in out.splitlines() if z.startswith("package:"))


def paket_waehlen(pakete: list[str]) -> str:
    if STANDARD_PAKET in pakete:
        print(f"  OK  Spiel gefunden / game found: {STANDARD_PAKET}")
        return STANDARD_PAKET
    treffer = [p for p in pakete if re.search(r"clash\W?of\W?clans", p, re.I)]
    if len(treffer) == 1:
        print(f"  OK  Spiel gefunden / game found: {treffer[0]}")
        return treffer[0]
    if pakete:
        print("\n  Installierte Apps / installed apps:")
        for i, p in enumerate(pakete, 1):
            print(f"   {i:2}. {p}")
        wahl = frage("Nummer der Spiel-App (oder Paketname eintippen)",
                     "Number of the game app (or type the package name)")
        if wahl.isdigit() and 1 <= int(wahl) <= len(pakete):
            return pakete[int(wahl) - 1]
        if wahl:
            return wahl
    print(f"  Instanz aus oder Spiel nicht gefunden - nehme {STANDARD_PAKET} (änderbar: app_package).")
    print(f"  Instance off or game not found - using {STANDARD_PAKET} (change: app_package).")
    return STANDARD_PAKET


def doerfer_abfragen(liste: list[dict]) -> list[dict]:
    konten: list[dict] = []
    belegt: set[tuple[int, int]] = set()
    mit_spiel = [v["index"] for v in liste if v.get("spiel")]
    while True:
        n = len(konten) + 1
        print()
        name = frage(f"Dorf {n}: Anzeigename (leer = fertig)" if konten else "Dorf 1: Anzeigename",
                     f"Village {n}: display name (empty = done)" if konten else "Village 1: display name",
                     "" if konten else "Dorf 1")
        if not name:
            return konten
        frei = [i for i in mit_spiel if (i, 0) not in belegt]
        inst = instanz_waehlen(liste, str(frei[0]) if frei else "n")
        if inst is None:
            konten.append({"id": f"village-{n}", "name": name,
                           "emulator": {"instance": None, "android_user": 0, "adb": ""}})
            continue
        u = 0
        if len(konten) and any(k["emulator"]["instance"] == inst for k in konten):
            nutzer = frage("Android-Nutzer in der Instanz (0 = Hauptprofil)",
                           "Android user in the instance (0 = main)", "0")
            u = int(nutzer) if nutzer.isdigit() else 0
        if (inst, u) in belegt:
            print("  Diese Instanz mit diesem Nutzer ist schon vergeben. / This instance and user are already taken.")
            continue
        belegt.add((inst, u))
        konten.append({"id": f"village-{n}", "name": name,
                       "emulator": {"instance": inst, "android_user": u, "adb": f"127.0.0.1:{16384 + 32 * inst}"}})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bot-dir", required=True)
    ap.add_argument("--mumu", default="")
    a = ap.parse_args()
    bot = Path(a.bot_dir)
    lokal = bot / "config.local.json"
    if lokal.exists():
        print("  config.local.json existiert schon - bleibt unverändert. / already exists - left unchanged.")
        return 0
    cfg = json.loads((bot / "config.example.json").read_text(encoding="utf-8-sig"))
    cfg.pop("_comment", None)
    cfg.setdefault("emulator", {})["mumu_path"] = a.mumu
    liste = instanzen(a.mumu)
    adb = exe(a.mumu, "adb.exe") if a.mumu else None
    for v in liste:                                      # mark instances that already have the game
        if v["laeuft"]:
            p = pakete_lesen(adb, f"127.0.0.1:{16384 + 32 * v['index']}", 0)
            v["spiel"] = STANDARD_PAKET in p or any(re.search(r"clash\W?of\W?clans", x, re.I) for x in p)
    if a.mumu and not liste:
        print("  MuMu antwortet nicht - Instanznummer bitte selbst eintragen. / MuMu does not answer - enter the "
              "instance number yourself.")
    cfg["accounts"] = doerfer_abfragen(liste)
    erst = next((k["emulator"] for k in cfg["accounts"]
                 if any(v["index"] == k["emulator"]["instance"] and v["laeuft"] for v in liste)), None)
    cfg["app_package"] = paket_waehlen(pakete_lesen(adb, erst["adb"], erst["android_user"]) if erst else [])
    lokal.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"  OK  {lokal}")
    if not cfg["accounts"]:
        print("  Kein Dorf angelegt - später in config.local.json eintragen. / No village set up - add it to "
              "config.local.json later.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
