# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · Versioning: [SemVer](https://semver.org/).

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
