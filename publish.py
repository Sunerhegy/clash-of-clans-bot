"""Publish: build the files the dashboard reads from the module code (only on change, atomically).

Always:          manifest.yaml, settings-schema.yaml, presets/clash-of-clans_just_play.yaml, data/modes.md
Once:            accounts/<id>.md and settings/<id>.yaml for every account in config.local.json
Never touched:   settings/<id>.yaml afterwards (belongs to the user), name/icon/color/description in the manifest
Afterwards the same as a template into obsidian/ (for new installs, without settings/state/logs).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import yaml

from core import konfig
from core.geraet import STANDARD_PAKET
from modules import Modul, alle, reise

SPIEL = "clash-of-clans"
VERSION = "1.1.0"
HIER = Path(__file__).resolve().parent
VORLAGE = HIER / "obsidian"
KOPF = "# generiert von main.py --publish – Struktur im Modul-Code ändern\n"

ERSTMALS = {  # only on the first publish; afterwards the fields belong to the user
    "name": "Clash of Clans",
    "icon": "icon.svg",
    "color": "#f59e0b",
    "description": "Sammelt Ressourcen, hält die Bauarbeiter beschäftigt und greift zum Farmen an. "
                   "Gibt nie Edelsteine aus.",
}

KERN_KNOTEN = [
    {"id": "start", "label": "Start", "kind": "start"},
    {"id": "einrichtung", "label": "Einrichtung", "kind": "action",
     "description": "Erster Start: MuMu-Instanz anlegen, Android auf Deutsch, Spiel aus dem Play Store installieren. "
                    "Google-Anmeldung und Abfragen im Spiel macht der Nutzer"},
    {"id": "geraet", "label": "Emulator und Spiel offen?", "kind": "check",
     "description": "MuMu-Instanz und Spiel öffnen, falls sie zu sind"},
    {"id": "dorf", "label": "Im Dorf – was ist fällig?", "kind": "check",
     "description": "Ressourcen und Bauarbeiter lesen, erstes fälliges Modul ausführen"},
    {"id": "heilung", "label": "Zurück ins Dorf", "kind": "action",
     "description": "Dialoge schließen, nach Hause, notfalls das Spiel neu öffnen"},
    {"id": "handy_pause", "label": "Handy-Pause", "kind": "wait",
     "description": "Anderes Gerät angemeldet: einige Minuten warten, dann wieder rein"},
    {"id": "warten", "label": "Warten", "kind": "wait",
     "description": "Nichts fällig: bis zum nächsten Modul warten"},
]

SICHERHEIT = [
    "Nie Edelsteine ausgeben, auch nicht für fehlende Ressourcen oder Sofort fertig",
    "Nie Shop, Angebote, Gold Pass oder Echtgeld",
    "Nie Magische Gegenstände benutzen",
    "Fenster mit Edelstein- oder Kauftexten werden nur geschlossen, nie bestätigt",
    "Das Rathaus wird nur verbessert, wenn „Rathaus erlauben“ eingeschaltet ist",
    "Stopp beendet nur den Bot, Spiel und Emulator bleiben offen",
    "Google-Anmeldung, Passwörter, Zahlungsdaten und Abfragen im Spiel gibt nur der Nutzer ein",
]


# ====================================================================== helpers
def vault() -> Path:
    cfg_file = Path(os.environ.get("DASHBOARD_CONFIG") or Path.home() / ".bot-control-center" / "config.json")
    cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
    return Path(cfg["obsidian_vault"]) / cfg.get("vault_root_folder", "Bots")


class _OhneAnker(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def _yaml(d) -> str:
    """PyYAML quotes texts that YAML 1.1 would read differently ("23:30", "yes") by itself."""
    return yaml.dump(d, Dumper=_OhneAnker, allow_unicode=True, sort_keys=False, width=120, default_flow_style=False)


def schreiben(pfad: Path, text: str) -> bool:
    try:
        if pfad.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_suffix(pfad.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(pfad)
    return True


def _lesen(pfad: Path) -> dict | None:
    try:
        return yaml.safe_load(pfad.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None


# ====================================================================== contents
def schema(module: list[Modul]) -> dict:
    abschnitte = [{
        "id": "allgemein", "label": "Allgemein",
        "description": "Grundverhalten. Reihenfolge: Sammeln, Upgrades (damit die Bauarbeiter nie untätig sind), dann Angriffe.",
        "fields": [
            {"key": "allgemein.tempo", "type": "dropdown", "label": "Spieltempo", "default": "normal",
             "options": [{"value": "turbo", "label": "Turbo (kürzeste Pausen)"},
                         {"value": "schnell", "label": "Schnell"}, {"value": "normal", "label": "Normal"},
                         {"value": "vorsichtig", "label": "Vorsichtig (längere Pausen)"}]},
            {"key": "allgemein.handy_pause_min", "type": "number", "label": "Handy-Pause", "default": 30,
             "min": 5, "max": 240, "unit": "min",
             "help": "Meldest du dich auf einem anderen Gerät an, wartet der Bot so lange und geht dann wieder rein."},
            {"key": "allgemein.deutsch", "type": "toggle", "label": "Spiel auf Deutsch halten", "default": True,
             "help": "Der Bot liest deutsche Texte. Läuft das Spiel auf Englisch, stellt er es um oder fragt dich."},
            {"key": "allgemein.spielzeit_aktiv", "type": "toggle", "label": "Nur in einem Zeitfenster spielen",
             "default": False},
            {"key": "allgemein.spielzeit", "type": "time-range", "label": "Spielzeit",
             "default": {"from": "08:00", "to": "23:30"},
             "visible_if": {"field": "allgemein.spielzeit_aktiv", "truthy": True}},
            {"key": "allgemein.mauern_farmen", "type": "dropdown", "label": "Mauern farmen", "default": "aus",
             "options": [{"value": "aus", "label": "Aus (Einstellungen unten gelten)"},
                         {"value": "hauptdorf", "label": "Hauptdorf: angreifen und Mauern"},
                         {"value": "nachtdorf", "label": "Nachtdorf: angreifen und Mauern"}],
             "help": "Hauptdorf: durchgehend angreifen und die Beute mit Gold und Elixier in Mauern stecken, "
                     "keine Gebäude, kein Labor, kein Nachtdorf. Nachtdorf: nur dort angreifen und Mauern "
                     "verbessern, das Hauptdorf ruht. Deine Einzel-Einstellungen bleiben gespeichert und gelten "
                     "wieder bei „Aus“."},
            {"key": "allgemein.mauern_farmen_bis", "type": "number", "label": "Hauptdorf-Mauern bis Level",
             "default": 0, "min": 0, "max": 20,
             "help": "0 = immer die niedrigste Mauer weiter verbessern.",
             "visible_if": {"field": "allgemein.mauern_farmen", "equals": "hauptdorf"}},
        ],
    }]
    for m in module:
        abschnitte.append({"id": m.id, "label": m.label, "description": m.description,
                           "fields": [{**s, "key": f"{m.id}.{s['key']}"} for s in m.settings]})
    abschnitte.append({"id": reise.ID, "label": reise.LABEL, "description": reise.DESCRIPTION,
                       "collapsed": True,
                       "fields": [{**s, "key": f"{reise.ID}.{s['key']}"} for s in reise.SETTINGS]})
    abschnitte.append({
        "id": "sicherheit",
        "label": "Sicherheit (fest im Code)",
        "description": "Diese Regeln sind keine Einstellungen – der Code erzwingt sie immer.",
        "collapsed": True,
        "fields": [{"key": "sicherheit._gesperrt", "type": "toggle", "label": "Feste Regeln aktiv", "default": True,
                    "disabled_if": {"field": "sicherheit._gesperrt", "truthy": False},
                    "help": " · ".join(SICHERHEIT)}],
    })
    return {"schema_version": 1, "game": SPIEL, "sections": abschnitte}


def werte(module: list[Modul]) -> dict:
    v: dict = {}
    for sec in schema(module)["sections"]:
        if sec["id"] == "sicherheit":
            continue
        for f in sec["fields"]:
            a, b = f["key"].split(".", 1)
            v.setdefault(a, {})[b] = f.get("default")
    return v


def ablauf(module: list[Modul], alt: dict | None = None) -> dict:
    knoten = [dict(k) for k in KERN_KNOTEN]
    kanten = [
        {"from": "start", "to": "einrichtung"},
        {"from": "einrichtung", "to": "geraet"},
        {"from": "geraet", "to": "dorf", "kind": "if", "label": "offen"},
        {"from": "geraet", "to": "heilung", "kind": "else", "label": "Problem"},
        {"from": "heilung", "to": "geraet"},
        {"from": "dorf", "to": "handy_pause", "kind": "if", "label": "anderes Gerät"},
        {"from": "handy_pause", "to": "geraet"},
    ]
    for nr, m in enumerate(module, 1):
        ids = [k["id"] for k in m.knoten]
        for k in m.knoten:
            knoten.append({**k, "mode": m.id})
        kanten.append({"from": "dorf", "to": ids[0], "kind": "if", "label": f"{nr}. {m.label} fällig"})
        for a, b in zip(ids, ids[1:]):
            kanten.append({"from": a, "to": b})
        kanten.append({"from": ids[-1], "to": "dorf"})
    kanten += [
        {"from": "dorf", "to": "heilung", "kind": "if", "label": "nicht im Dorf"},
        {"from": "dorf", "to": "warten", "kind": "else", "label": "nichts fällig"},
        {"from": "warten", "to": "geraet"},
    ]
    pos = {k.get("id"): k.get("pos") for k in ((alt or {}).get("nodes") or []) if k.get("pos")}
    for k in knoten:
        if k["id"] in pos:
            k["pos"] = pos[k["id"]]
    return {"start": "start", "nodes": knoten, "edges": kanten}


def just_play(module: list[Modul], alt: dict | None = None) -> dict:
    return {
        "schema_version": 1, "game": SPIEL, "name": "just_play", "label": "Just Play",
        "description": "Bauarbeiter beschäftigt halten und mit der gespeicherten Armee farmen. "
                       "Mauern, Nachtdorf und Rathaus bleiben aus. Gibt nie Edelsteine aus.",
        "highlights": ["upgrade.an", "upgrade.vorrang", "upgrade.mauern", "angriff.an", "angriff.min_gold",
                       "angriff.min_elixier", "angriff.max_pro_stunde"],
        "values": werte(module),
        "mode_loop": ablauf(module, (alt or {}).get("mode_loop")),
    }


def manifest(module: list[Modul], alt: dict | None) -> dict:
    alt = alt or {}
    start = {"command": "{bots_path}/{game}/.venv/Scripts/python.exe", "cwd": "{bots_path}/{game}",
             "env": {"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}}
    kennzahlen = [{"key": "gold", "label": "Gold"}, {"key": "elixier", "label": "Elixier"},
                  {"key": "dunkles_elixier", "label": "Dunkles Elixier"}]
    for m in module:
        kennzahlen += [dict(k) for k in m.kennzahlen]
    progress = [z for m in module for z in m.zaehler]
    paket = str(konfig.wert("app_package") or STANDARD_PAKET)
    return {
        "schema_version": 1, "id": SPIEL,
        **{k: alt.get(k, v) for k, v in ERSTMALS.items()},
        **({"icon": "icon.svg"} if alt.get("icon") in (None, "", "gamepad", "\U0001F3F0") else {}),
        "game_package": paket,
        "bot": {
            "version": VERSION, "protocol_version": 1, "heartbeat_interval_s": 10,
            "compatible_schemas": {"settings": [1], "state": [1], "preset": [1], "data": [1]},
            "launch": {**start, "args": ["-B", "-u", "{bots_path}/{game}/main.py", "--game", "{game}", "--account",
                                         "{account}", "--profile", "{profile}"]},
            "discover": {**start, "args": ["-B", "-u", "{bots_path}/{game}/main.py", "--game", "{game}",
                                           "--discover"]},
        },
        "features": {"just_play": True, "custom": True, "live_control": True, "history": True, "debug": True,
                     "flow": True},
        "settings_schema": "settings-schema.yaml",
        "data_sources": {"modes": "data/modes.md"},
        "presets": ["just_play"],
        "force_tasks": [
            {"id": "upgrade_jetzt", "label": "Jetzt verbessern", "description": "Bauarbeiter-Liste sofort prüfen"},
            {"id": "angriff_jetzt", "label": "Jetzt angreifen", "description": "Nächster Schritt: ein Angriff"},
            {"id": "handy_fertig", "label": "Handy fertig", "description": "Beendet eine Handy-Pause sofort"},
        ],
        "status_metrics": kennzahlen,
        "watchdog": {"heartbeat_timeout_s": 35, "stuck_after_s": 420, "no_progress_after_s": 3600,
                     "progress_keys": progress, "max_restarts_per_hour": 3},
        "emulator": {"adapter": "mumu", "package": paket},
    }


def modes_md(module: list[Modul]) -> str:
    z = ["---", "schema_version: 1", "id_column: id", "label_column: name", "---",
         "| id | name | art | beschreibung |", "| --- | --- | --- | --- |"]
    for m in module:
        z.append(f"| {m.id} | {m.label} | modus | {m.description.replace('|', '/')} |")
    return "\n".join(z) + "\n"


def account_md(k: dict) -> str:
    """Account file for the vault from an entry of config.local.json."""
    emu = dict(k.get("emulator") or {})
    inst = emu.get("instance")
    kopf = {"schema_version": 1, "id": k["id"], "name": str(k.get("name") or k["id"]), "game": SPIEL,
            "enabled": True,
            "emulator": {"instance": inst, "android_user": int(emu.get("android_user") or 0),
                         "adb": str(emu.get("adb") or (f"127.0.0.1:{16384 + 32 * int(inst)}" if inst is not None
                                                       else ""))},
            "tags": ["farm"], "discovery_status": "neu"}
    return (f"---\n{_yaml(kopf)}---\n\n# {kopf['name']}\n\n"
            "Die Felder `emulator` und `discovery_status` pflegt der Bot; `name`, `enabled`, `tags` und dieser Text "
            "gehören dir.\n")


VORLAGE_KONTO = {"id": "village-1", "name": "Dorf 1",
                 "emulator": {"instance": 0, "android_user": 0, "adb": "127.0.0.1:16384"}}


# ====================================================================== writing
def veroeffentlichen(root: Path | None = None, vorlage: bool = True) -> list[str]:
    root = Path(root) if root else vault()
    module = alle()
    d = root / SPIEL
    geaendert = []
    alt_preset = _lesen(root / "presets" / f"{SPIEL}_just_play.yaml")
    dateien = {
        d / "manifest.yaml": KOPF + _yaml(manifest(module, _lesen(d / "manifest.yaml"))),
        d / "settings-schema.yaml": KOPF + _yaml(schema(module)),
        root / "presets" / f"{SPIEL}_just_play.yaml": KOPF + _yaml(just_play(module, alt_preset)),
        d / "data" / "modes.md": modes_md(module),
    }
    for pfad, text in dateien.items():
        if schreiben(pfad, text):
            geaendert.append(str(pfad.relative_to(root)))
    if schreiben(d / "icon.svg", (HIER / "icon.svg").read_text(encoding="utf-8")):   # tile icon
        geaendert.append(f"{SPIEL}/icon.svg")
    for k in konfig.konten():
        acc = d / "accounts" / f"{k['id']}.md"
        if not acc.exists():
            schreiben(acc, account_md(k))
            geaendert.append(f"accounts/{k['id']}.md")
        einst = d / "settings" / f"{k['id']}.yaml"
        if not einst.exists():
            schreiben(einst, _yaml({"schema_version": 1, "values": werte(module)}))
            geaendert.append(f"settings/{k['id']}.yaml")
    for p in ("state", "logs"):
        (d / p).mkdir(parents=True, exist_ok=True)
    if vorlage:                                   # template for new installs
        for pfad, text in dateien.items():
            rel = pfad.relative_to(root)
            rel = Path(*rel.parts[1:]) if rel.parts[0] == SPIEL else rel
            schreiben(VORLAGE / rel, KOPF + _yaml(manifest(module, None)) if rel.name == "manifest.yaml" else text)
        schreiben(VORLAGE / "accounts" / f"{VORLAGE_KONTO['id']}.md", account_md(VORLAGE_KONTO))
    return geaendert


def pruefen(root: Path | None = None) -> list[str]:
    root = Path(root) if root else vault()
    probleme = []
    m = _lesen(root / SPIEL / "manifest.yaml") or {}
    if m.get("id") != SPIEL:
        probleme.append("manifest.yaml fehlt oder falsche id")
    p = _lesen(root / "presets" / f"{SPIEL}_just_play.yaml") or {}
    loop = p.get("mode_loop") or {}
    ids = {n["id"] for n in loop.get("nodes") or []}
    for e in loop.get("edges") or []:
        if e["from"] not in ids or e["to"] not in ids:
            probleme.append(f"Kante ins Leere: {e['from']} → {e['to']}")
    keys = {f["key"] for s in (_lesen(root / SPIEL / "settings-schema.yaml") or {}).get("sections", [])
            for f in s.get("fields", [])}
    for h in p.get("highlights") or []:
        if h not in keys:
            probleme.append(f"Highlight ohne Feld: {h}")
    if not konfig.konten() and not list((root / SPIEL / "accounts").glob("*.md")):
        probleme.append("Kein Account eingerichtet – den Installer starten oder accounts in config.local.json "
                        "eintragen")
    return probleme
