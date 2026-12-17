# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · Versioning: [SemVer](https://semver.org/).

## [1.1.0] - 2026-12-17

### Added
- Builder base: planned attacks. The bot finds the Builder Hall, reads the red no-deploy line and attacks from the nearest
  side. This is the new default under "Truppen absetzen". Two fan layouts (one side or two) suit troops such as baby dragons.
  The old layouts are still there, and the bot falls back to fixed positions when it finds no plan.
- New figure "Nachtdorf-Gold" in the dashboard. The log shows gold and trophies of every builder base attack.

### Changed
- Builder base attacks stop when the gold and the elixir storage are both full, not at full elixir alone.
- The elixir cart is not emptied into a full storage.

### Fixed
- Cards that are still waiting are recognised by their height and the dark strip instead of by colour.
- A hero that did not land is deployed again.

## [1.0.0] - 2026-12-10

### Added
- First public release.
- Upgrade module: build menu via OCR, priority group, reserve per resource, lab research, walls with a minimum stock.
- Attack module: loot goal (one, both or a sum), loot by need, deploy side, hero abilities and spells, early end when
  no more loot comes in, limits per hour and per day.
- Collect module: taps full gold mines, elixir collectors and drills, found by the colour of their bubble.
- Saved army template: the attack module can pick a template by name in the army window.
- Builder base module: attacks in two phases, elixir cart, walls, optional star laboratory. Off by default.
- Travel by boat between the villages, switchable.
- First-start setup: creates a MuMu instance if needed, sets Android to German, installs the game from the Play
  Store and asks only for the Google sign-in and in-game prompts, each with a screenshot in the dashboard.
- Keeps the game in German: detects an English game and switches it back or asks.
- Windows installer: finds MuMu, lists the instances, marks instances that have the game, offers a new
  instance and asks for the villages.
- Test mode `--dry-run` that reads the screen and never taps.
- Fixed in code: no gems, no shop, no magic items; the town hall only with the switch "Rathaus erlauben".
